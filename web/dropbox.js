/* dropbox.js — Dropbox 风格前端增强
 * 通过 copyparty 官方参数注入: --js-browser /ui/dropbox.js
 * 作用：工具栏图标/文字标签、文件类型图标标记、侧栏导航节、表头本地化、
 *       网格视图开关上移顶栏、搜索时保持侧栏
 * 原则：只读官方顶层对象（treectl 等），不改任何 API 调用与业务逻辑
 * 适用：copyparty 1.20.x
 */
(function () {
	'use strict';

	if (window.__dbx) return;
	window.__dbx = true;

	/* ================= 配置 ================= */

	// 顶部工具栏：emoji → SVG 图标 + 中文标签
	var OP_BTNS = {
		opa_srch: { ico: 'search', lbl: '搜索' },
		opa_del: { ico: 'hist', lbl: '上传管理' },
		opa_up: { ico: 'upload', lbl: '上传' },
		opa_bup: { ico: 'upload', lbl: '经典上传' },
		opa_mkd: { ico: 'folder2', lbl: '新建文件夹' },
		opa_md: { ico: 'file2', lbl: '新建文件' },
		opa_msg: { ico: 'term', lbl: '日志' },
		opa_auc: { ico: 'aud', lbl: '播放器' },
		opa_cfg: { ico: 'gear', lbl: '设置' },
		wtgrid: { ico: 'grid', lbl: '网格' },
		wtico: { ico: 'aud', lbl: '媒体', hide: true }
	};

	// 低频/管理员按钮默认隐藏（想恢复：从 OP_HIDE 删除对应 id）
	var OP_HIDE = ['opa_msg', 'opa_bup', 'wtico'];

	// 文件扩展名 → 图标类别
	var ICO_MAP = [
		['img', 'png jpg jpeg jpe gif bmp webp svg ico jxl heic heif avif tiff tif'],
		['vid', 'mp4 mkv mov avi webm wmv flv m4v 3gp ts mpg mpeg ogv'],
		['aud', 'mp3 flac wav ogg oga m4a opus aac ape wv wma mka mid'],
		['arc', 'zip 7z rar tar gz tgz bz2 tbz2 xz txz zst iso'],
		['pdf', 'pdf'],
		['doc', 'doc docx xls xlsx ppt pptx odt ods odp rtf'],
		['code', 'py js json html htm css xml yml yaml sh bat c cpp h hpp java rs go rb php lua toml ini conf diff sql ipynb'],
		['txt', 'txt md markdown log csv nfo diz cue readme']
	];

	// 侧栏智能入口（依赖搜索索引 -e2ts；索引未开启时自动隐藏）
	var SMART = [
		{ ico: 'img', name: '图片', q: '(name like *.png) or (name like *.jpg) or (name like *.jpeg) or (name like *.gif) or (name like *.webp) or (name like *.bmp) or (name like *.heic) or (name like *.avif)' },
		{ ico: 'vid', name: '视频', q: '(name like *.mp4) or (name like *.mkv) or (name like *.mov) or (name like *.avi) or (name like *.webm) or (name like *.wmv) or (name like *.flv) or (name like *.m4v)' },
		{ ico: 'aud', name: '音乐', q: '(name like *.mp3) or (name like *.flac) or (name like *.wav) or (name like *.ogg) or (name like *.m4a) or (name like *.opus) or (name like *.aac)' },
		{ ico: 'pdf', name: 'PDF', q: 'name like *.pdf' },
		{ ico: 'doc', name: '文档', q: '(name like *.doc) or (name like *.docx) or (name like *.xls) or (name like *.xlsx) or (name like *.ppt) or (name like *.pptx) or (name like *.txt) or (name like *.md)' }
	];

	var SIDEBAR_BRAND = '所有文件';

	// 表头本地化（th 的 name 属性 → 中文）
	var TH_ZH = {
		lead: ' ',
		href: '名称',
		sz: '大小',
		ext: '类型',
		ts: '修改日期',
		'tags/.files': '文件数'
	};

	// 从目录树中隐藏的资源卷（UI 资源卷不想展示在这里就写在这里）
	var HIDE_TREE = ['/ui/'];

	/* ================= 图标库 ================= */

	var PATHS = {
		dir: 'M3 5.5C3 4.7 3.7 4 4.5 4h4.6c.4 0 .8.2 1.1.4L11.6 6h7.9c.8 0 1.5.7 1.5 1.5v11c0 .8-.7 1.5-1.5 1.5h-15C3.7 20 3 19.3 3 18.5v-13z',
		img: 'M5 3h14a2 2 0 0 1 2 2v14a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2V5a2 2 0 0 1 2-2zm1 13h12l-3.8-5-2.7 3.4L9.6 12 6 16zm1.5-6.5a1.5 1.5 0 1 0 0-3 1.5 1.5 0 0 0 0 3z',
		vid: 'M4 4h16a2 2 0 0 1 2 2v12a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2zm5.5 4v8l7-4-7-4z',
		aud: 'M9 3h8a1 1 0 0 1 1 1v3.5h-2V5h-6v14a4 4 0 1 1-2-3.46V4a1 1 0 0 1 1-1zm-1 14.5a2 2 0 1 0 .01 4 2 2 0 0 0-.01-4z',
		arc: 'M3 4h18v4H3V4zm0 6h18v10H3V10zm6 2v2h6v-2H9z',
		pdf: 'M6 2h9l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm8 1.5V8h4.5L14 3.5zM8.2 13h1.6c1.5 0 2.5 1 2.5 2.5s-1 2.5-2.5 2.5h-.2V20H8.2v-7zm1.4 3.6c.7 0 1.2-.4 1.2-1.1s-.5-1.1-1.2-1.1v2.2zm4-3.6h1.7c1.7 0 2.9 1.1 2.9 3.5s-1.2 3.5-2.9 3.5h-1.7v-7zm1.4 5.5c.9 0 1.6-.6 1.6-2s-.7-2-1.6-2v4z',
		doc: 'M6 2h9l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm8 1.5V8h4.5L14 3.5zM8 12h8v1.6H8V12zm0 3h8v1.6H8V15zm0 3h5v1.6H8V18z',
		code: 'M9.6 7.4 8.2 6 3 12l5.2 6 1.4-1.4L5.8 12l3.8-4.6zm4.8 0L15.8 6 21 12l-5.2 6-1.4-1.4 3.8-4.6-3.8-4.6z',
		txt: 'M6 2h9l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm8 1.5V8h4.5L14 3.5zM8 12h8v1.6H8V12zm0 3h8v1.6H8V15zm0 3h5v1.6H8V18z',
		file: 'M6 2h9l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm8 1.5V8h4.5L14 3.5z',
		search: 'M10 2a8 8 0 1 1 0 16 8 8 0 0 1 0-16zm0 3a5 5 0 1 0 0 10 5 5 0 0 0 0-10zm7.7 12.4 3.9 3.9-1.4 1.4-3.9-3.9 1.4-1.4z',
		upload: 'M12 3l6 6-1.4 1.4L13 6.8V17h-2V6.8L7.4 10.4 6 9l6-6zm-8 14h16v2H4v-2z',
		hist: 'M13 3a8 8 0 1 1-7.5 10.7l1.9-.6A6 6 0 1 0 13 5v3H9l4-4.5V3zm-2 4h2v5.6l3.3 2-1 1.7L11 13.7V7z',
		folder2: 'M3 5.5C3 4.7 3.7 4 4.5 4h4.6c.4 0 .8.2 1.1.4L11.6 6h7.9c.8 0 1.5.7 1.5 1.5v11c0 .8-.7 1.5-1.5 1.5h-15C3.7 20 3 19.3 3 18.5v-13zM11 10h2v2h2v2h-2v2h-2v-2H9v-2h2v-2z',
		file2: 'M6 2h9l5 5v13a2 2 0 0 1-2 2H6a2 2 0 0 1-2-2V4a2 2 0 0 1 2-2zm8 1.5V8h4.5L14 3.5zM11 12h2v2h2v2h-2v2h-2v-2H9v-2h2v-2z',
		grid: 'M3 3h8v8H3V3zm10 0h8v8h-8V3zM3 13h8v8H3v-8zm10 0h8v8h-8v-8z',
		gear: 'M19.14 12.94c.04-.3.06-.61.06-.94 0-.32-.02-.64-.07-.94l2.03-1.58c.18-.14.23-.41.12-.61l-1.92-3.32c-.12-.22-.37-.29-.59-.22l-2.39.96c-.5-.38-1.03-.7-1.62-.94l-.36-2.54c-.04-.24-.24-.41-.48-.41h-3.84c-.24 0-.43.17-.47.41l-.36 2.54c-.59.24-1.13.57-1.62.94l-2.39-.96c-.22-.08-.47 0-.59.22L2.74 8.87c-.12.21-.08.47.12.61l2.03 1.58c-.05.3-.09.63-.09.94s.02.64.07.94l-2.03 1.58c-.18.14-.23.41-.12.61l1.92 3.32c.12.22.37.29.59.22l2.39-.96c.5.38 1.03.7 1.62.94l.36 2.54c.05.24.24.41.48.41h3.84c.24 0 .44-.17.47-.41l.36-2.54c.59-.24 1.13-.56 1.62-.94l2.39.96c.22.08.47 0 .59-.22l1.92-3.32c.12-.22.07-.47-.12-.61l-2.01-1.58zM12 15.6c-1.98 0-3.6-1.62-3.6-3.6s1.62-3.6 3.6-3.6 3.6 1.62 3.6 3.6-1.62 3.6-3.6 3.6z',
		term: 'M3 4h18a1 1 0 0 1 1 1v14a1 1 0 0 1-1 1H3a1 1 0 0 1-1-1V5a1 1 0 0 1 1-1zm3 4v2l2.5 2L6 14v2l4-3-4-3zm5 6h6v2h-6v-2z'
	};

	function svgHTML(key) {
		return '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="' +
			(PATHS[key] || PATHS.file) + '"/></svg>';
	}

	/* ================= 工具 ================= */

	function $(s) { return document.querySelector(s); }
	function $$(s) { return Array.prototype.slice.call(document.querySelectorAll(s)); }
	function ebi(id) { return document.getElementById(id); }

	function icoKey(name) {
		if (!name) return 'file';
		if (name.slice(-1) === '/') return 'dir';
		var ext = name.slice(name.lastIndexOf('.') + 1).toLowerCase();
		if (!ext || ext === name.toLowerCase()) return 'file';
		for (var a = 0; a < ICO_MAP.length; a++)
			if (ICO_MAP[a][1].indexOf(ext) >= 0) return ICO_MAP[a][0];
		return 'file';
	}

	function whenReady(fn) {
		var n = 0;
		(function tick() {
			if (window.J_BRW === 2 && window.treectl && document.getElementById('tree') &&
				document.getElementById('ops') && ebi('ops').childNodes.length) return fn();
			if (++n > 200) return;
			setTimeout(tick, 100);
		})();
	}

	function debounce(fn, ms) {
		var t;
		return function () {
			clearTimeout(t);
			t = setTimeout(fn, ms);
		};
	}

	/* ================= 1. 顶部工具栏 ================= */

	function opButtons() {
		var ops = ebi('ops');
		if (!ops) return;

		// 把网格/媒体切换按钮移入顶栏（事件按 id 绑定，移动节点不影响）
		['wtgrid', 'wtico'].forEach(function (id) {
			var b = ebi(id);
			if (b && b.parentNode !== ops) ops.appendChild(b);
		});

		for (var id in OP_BTNS) {
			var a = ebi(id);
			if (!a) continue;
			var cfg = OP_BTNS[id];
			if (a.__dbx) continue;
			a.__dbx = true;
			a.classList.add('db-op');
			// 保留 tt 提示属性，重建内容：svg + 文字
			var lbl = document.createElement('span');
			lbl.className = 'db-lbl';
			lbl.textContent = cfg.lbl;
			a.innerHTML = svgHTML(cfg.ico);
			a.appendChild(lbl);
			if (cfg.hide) a.classList.add('db-off');
		}
		OP_HIDE.forEach(function (id) {
			var a = ebi(id);
			if (a) a.classList.add('db-off');
		});
		var x = ebi('opa_x');
		if (x) {
			x.classList.add('db-x');
			if (x.textContent === '--') x.textContent = '✕';
		}
	}

	/* ================= 2. 文件类型图标标记 + 表头本地化 ================= */

	function markRows() {
		$$('#files tbody tr').forEach(function (tr) {
			var a = tr.querySelector('td:nth-child(2) a');
			if (!a) return;
			var k = icoKey(a.textContent);
			if (tr.getAttribute('data-ico') !== k) tr.setAttribute('data-ico', k);
			// lead 列的 "-txt-" 徽章简化为 "txt"
			var lead = tr.querySelector('td:first-child a');
			if (lead && lead.textContent === '-txt-') lead.textContent = 'txt';
		});
	}

	function localizeHead() {
		var th = document.querySelectorAll('#files thead th[name]');
		for (var a = 0; a < th.length; a++) {
			var name = th[a].getAttribute('name'),
				zh = TH_ZH[name];
			if (zh === undefined) continue;
			var sp = th[a].querySelector('span');
			if (sp && sp.textContent !== zh) sp.textContent = zh;
		}
	}

	function markGrid() {
		$$('#ggrid > a').forEach(function (a) {
			var k = icoKey(a.getAttribute('ttt') || a.textContent);
			if (a.getAttribute('data-ico') !== k) a.setAttribute('data-ico', k);
		});
	}

	var markAll = debounce(function () {
		markRows();
		markGrid();
		localizeHead();
		hideTreeVols();
	}, 80);

	function watchMarks() {
		var files = ebi('files');
		var ggrid = ebi('ggrid');
		if ('MutationObserver' in window) {
			var mo = new MutationObserver(markAll);
			if (files) mo.observe(files, { childList: true, subtree: true });
			if (ggrid) mo.observe(ggrid, { childList: true, subtree: true });
			var treeul = ebi('treeul');
			if (treeul) mo.observe(treeul, { childList: true, subtree: true });
		}
		markAll();
	}

	/* ================= 3. 从目录树隐藏 UI 资源卷 ================= */

	function hideTreeVols() {
		HIDE_TREE.forEach(function (vp) {
			$$('#treeul a[href="' + vp + '"]').forEach(function (a) {
				var li = a.closest('li');
				if (li) li.remove();
			});
		});
	}

	/* ================= 4. 侧栏导航节 ================= */

	function volumeRoot() {
		var path = ebi('path');
		if (!path) return '/';
		var links = path.querySelectorAll('a[href]');
		for (var a = 0; a < links.length; a++) {
			var h = links[a].getAttribute('href');
			if (h && h !== '#') return h;
		}
		return '/';
	}

	function buildSidebar() {
		var tree = ebi('tree');
		if (!tree || ebi('dbnav')) return;

		var nav = document.createElement('div');
		nav.id = 'dbnav';

		var root = volumeRoot();
		var h = '<a class="db-brand" href="' + root + '">' +
			'<span class="db-nico">' + svgHTML('dir') + '</span><span>' + SIDEBAR_BRAND + '</span></a>';

		// 智能入口需要搜索索引（全局 have_tags_idx 由服务端下发）
		if (window.have_tags_idx) {
			h += '<div class="db-sec">快速访问</div>';
			SMART.forEach(function (it) {
				h += '<a class="db-ni" data-ico="' + it.ico + '" href="' + root + '#q=' +
					encodeURIComponent(it.q) + '">' +
					'<span class="db-nico">' + svgHTML(it.ico) + '</span><span>' + it.name + '</span></a>';
			});
		}

		h += '<div class="db-sec">目录</div>';
		nav.innerHTML = h;
		tree.insertBefore(nav, tree.firstChild);
		tree.classList.add('db-tree');
	}

	/* ================= 5. 搜索结果页保持侧栏 ================= */

	function watchSearch() {
		if (!('MutationObserver' in window) || !window.treectl) return;
		var mo = new MutationObserver(function () {
			if (ebi('unsearch') && window.treectl.hidden) {
				try { window.treectl.show(); } catch (e) { }
			}
			// 有面板打开时才显示“关闭面板”按钮
			var ops = ebi('ops');
			if (ops) ops.classList.toggle('db-hasact', !!document.querySelector('.opview.act'));
		});
		mo.observe(document.body, { childList: true, subtree: true, attributes: true });
	}

	/* ================= 6. 列表视图：图片/视频点击 → 官方 lightbox ================= */

	// copyparty 原生行为：列表视图点图片/视频文件名会跳转到裸 URL（浏览器自带
	// 播放页，无关闭按钮、ESC 无效、无法切换）。这里拦截并改走官方 lightbox
	// （baguettebox），获得 关闭X / ESC / ↑↓切换 / 键盘控制 / 计数。
	// 扩展名与 baguettebox 的 re_i / re_v 一致，其余格式保持原生行为。
	var RE_VID_LB = /\.(webm|mkv|mp4|m4v|mov)(\?|$)/i;
	var RE_IMG_LB = /\.(a?png|avif|bmp|gif|jfif|jpe?g|jxl|svg|tiff?|webp)(\?|$)/i;

	function mediaLightbox(a) {
		// imshow 内部会合成点击目标链接，标记防止本拦截器再次触发造成递归
		a.__dbxSynth = true;
		// 网格卡片带 ref 属性用于 onChange 写 hash（#gf-xxx）；列表链接没有，
		// 补上让 URL 行为与网格视图一致（否则出现 #gnull）
		if (!a.getAttribute('ref')) a.setAttribute('ref', a.id);
		try {
			window.thegrid.imshow(
				a.getAttribute('href').split('?')[0].split('/').pop()
			);
		}
		catch (ex) {
			a.__dbxSynth = false;
			window.location = a.href; // 兜底：保持原生行为
		}
	}

	function mediaClicks() {
		document.addEventListener('click', function (e) {
			if (e.defaultPrevented || e.button) return;
			if (e.ctrlKey || e.shiftKey || e.metaKey || e.altKey) return;
			var t = e.target;
			if (!t || !t.closest) return;
			var a = t.closest('#files a[id^="f-"]');
			if (!a) return;
			if (a.__dbxSynth) { a.__dbxSynth = false; return; }
			var href = a.getAttribute('href') || '';
			if (!RE_VID_LB.test(href) && !RE_IMG_LB.test(href)) return;
			if (!window.thegrid || !window.thegrid.imshow) return;
			e.preventDefault();
			mediaLightbox(a);
		}, true);
	}

	/* ================= 7. lightbox 按键 ================= */

	// 对齐"视频改用 lightbox 之前"的行为（那时点视频打开的是浏览器原生播放页）：
	//   ↑ / ↓   上一个 / 下一个
	//   ← / →   视频：按一次 = 一帧（按视频的真实帧率，不假设 25fps），
	//           按住 = 随按键重复连续走；全程不改播放状态（暂停就暂停，播放就播放）
	//           图片：保持原生（上一张 / 下一张）
	// 原生 lightbox 把 ←/→ 绑成"切换上一个/下一个媒体"，这里在捕获阶段拦掉。
	var lbq = { list: [], busy: false };

	function lbVisVideo() {
		var ov = document.getElementById('bbox-overlay');
		if (!ov || !ov.classList.contains('visible')) return null;
		if (window.modal && window.modal.busy) return null;
		return ov.querySelector('.full-image.vis video');
	}

	// 跟踪视频呈现的每一帧：cur = 当前呈现帧的时间戳；
	// 播放时统计相邻帧间隔，得到真实帧率（一帧步进的起跳量）
	function lbTrack(v) {
		var s = v.__dbxLb;
		if (s) return s;
		s = v.__dbxLb = { cur: null, prev: null, skip: false, wait: null, diffs: {}, dur: 0, rvfc: false };

		if (typeof v.requestVideoFrameCallback === 'function') {
			s.rvfc = true;
			var cb = function (now, meta) {
				var mt = meta.mediaTime,
					d = s.prev === null ? 0 : mt - s.prev;

				if (!v.paused && !s.skip && d > 0.001 && d < 0.25) {
					var k = Math.round(d * 10000);
					s.diffs[k] = (s.diffs[k] || 0) + 1;
				}
				s.skip = false;
				s.prev = mt;
				s.cur = mt;
				v.requestVideoFrameCallback(cb);

				if (s.wait) {
					var w = s.wait;
					s.wait = null;
					w(mt);
				}
			};
			v.requestVideoFrameCallback(cb);
		}
		return s;
	}

	// 帧间隔：优先用步进时实测到的；否则取播放统计中最常见的最小间隔（≥3 次）。
	// 丢帧只会让间隔变成 2 倍 / 3 倍，所以取"最小的常见值"而不是众数。
	function lbDur(s) {
		if (s.dur) return s.dur;
		var best = 0;
		for (var k in s.diffs)
			if (s.diffs[k] >= 3 && (!best || +k < best))
				best = +k;
		return best / 10000;
	}

	// 跳到时间 t 并等浏览器呈现出落点帧；回调给出该帧的时间戳（超时为 null）
	function lbSeek(v, s, t, cb) {
		var fin = false,
			tm = setTimeout(function () {
				if (fin) return;
				fin = true;
				s.wait = null;
				s.cur = t;
				cb(null);
			}, 350);

		s.skip = true;
		s.wait = function (mt) {
			if (fin) return;
			fin = true;
			clearTimeout(tm);
			cb(mt);
		};
		if (t === v.currentTime) {
			s.wait(s.cur); // 位置没变不会呈现新帧，按"同一帧"返回
			return;
		}
		try {
			v.currentTime = t;
		}
		catch (ex) {
			s.wait(s.cur);
		}
	}

	// 前进 / 后退一帧（相对当前呈现的那一帧），不动播放状态
	function lbStep(v, dir, done) {
		var s = lbTrack(v),
			from = s.cur !== null ? s.cur : v.currentTime,
			d = lbDur(s),
			// 帧间隔已实测过：一步到位（前进落在下一帧内，后退落在上一帧内）。
			// 还只是播放时统计的估计值：先跳半步试探——统计值在丢帧时会偏大，
			// 半步不会跨帧；落点没变再翻倍。
			off = s.dur ? (dir > 0 ? 1.5 * d : 0.5 * d) : (d ? 0.5 * d : (dir > 0 ? 1 / 240 : 1 / 480)),
			n = 0;

		s.cur = from;
		if (!s.rvfc) { // 浏览器不支持帧回调：按已知帧间隔直接跳
			lbSeek(v, s, from + dir * (d || 1 / 30), function () { done(); });
			return;
		}

		// 落点仍是同一帧 → 起跳量翻倍再试。
		// "上一轮没动、这一轮动了" ⟹ 这一轮的落点必然是紧邻的那一帧（不会跳过）。
		(function attempt() {
			if (++n > 12) return done();

			var end = v.duration,
				t = from + dir * off,
				clamped = false;

			if (t < 0) { t = 0; clamped = true; }
			if (isNum(end) && t > end) { t = end; clamped = true; }

			lbSeek(v, s, t, function (mt) {
				if (mt === null) return done(); // 超时：落点帧未知，按已跳到位处理

				var moved = dir > 0 ? mt > from + 1e-4 : mt < from - 1e-4;
				if (moved) {
					// 落点可能跨了多帧时不拿来学习
					if (!clamped && Math.abs(mt - from) < 1) s.dur = Math.abs(mt - from);
					return done();
				}
				if (clamped) return done(); // 已经是首帧 / 末帧

				off *= 2;
				if (off > 2) return done();
				attempt();
			});
		})();
	}

	function lbPump(v) {
		if (lbq.busy) return;
		var dir = lbq.list.shift();
		if (dir === undefined) return;

		lbq.busy = true;
		lbStep(v, dir, function () {
			lbq.busy = false;
			if (lbVisVideo() === v) lbPump(v);
			else lbq.list.length = 0;
		});
	}

	// 每次按键（含按住时系统的重复 keydown）= 一帧；排队执行，一次没走完不会丢
	function lbNudge(dir) {
		var v = lbVisVideo();
		if (!v) return;
		lbTrack(v);
		if (lbq.list.length < 2) lbq.list.push(dir);
		lbPump(v);
	}

	// 视频一出现在 lightbox 里就开始跟踪帧，这样第一次按键也能直接按真实帧率走
	function lbWatch() {
		if (!('MutationObserver' in window)) return;
		var poll = debounce(function () {
			var v = lbVisVideo();
			if (v) lbTrack(v);
		}, 60);
		new MutationObserver(poll).observe(document.body, { childList: true, subtree: true });
	}

	function lbKeys() {
		document.addEventListener('keydown', function (e) {
			if (e.defaultPrevented) return;
			if (e.ctrlKey || e.shiftKey || e.metaKey || e.altKey) return;
			var k = (e.key || '') + '';
			var ov = document.getElementById('bbox-overlay');
			if (!ov || !ov.classList.contains('visible')) return;
			if (window.modal && window.modal.busy) return;

			// ↑/↓：上一个 / 下一个（复用官方按钮）
			if (k === 'ArrowUp' || k === 'ArrowDown') {
				var btn = document.getElementById(k === 'ArrowUp' ? 'bbox-prev' : 'bbox-next');
				if (btn) {
					e.preventDefault();
					btn.click();
				}
				return;
			}

			// ←/→：视频 = 一帧；图片 → 原生切换
			if (k === 'ArrowLeft' || k === 'ArrowRight') {
				if (!lbVisVideo()) return;
				e.preventDefault();
				e.stopPropagation(); // 原生绑的是"切换媒体"
				lbNudge(k === 'ArrowLeft' ? -1 : 1);
			}
		}, true);
	}

	/* ================= 8. 上游兼容垫片 ================= */

	// copyparty 的 cliptxt(txt, ok) 在 fileman.cpy 里被单参调用；
	// 剪贴板 API 被拒时 fallback 会执行 ok() → "ok is not a function" 报错。
	// 这里补一个空回调，行为不变，仅消除报错。
	var _cliptxt = window.cliptxt;
	if (typeof _cliptxt === 'function') {
		window.cliptxt = function (txt, ok) {
			return _cliptxt(txt, typeof ok === 'function' ? ok : function () { });
		};
	}

	/* ================= 启动 ================= */

	whenReady(function () {
		opButtons();
		buildSidebar();
		watchMarks();
		watchSearch();
		mediaClicks();
		lbKeys();
		lbWatch();
		setTimeout(markAll, 600);
	});
})();
