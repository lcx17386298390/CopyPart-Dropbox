# CopyPart-Dropbox

在 **copyparty 原生后端**之上，通过官方支持的前端注入参数，把文件浏览器界面改造成 Dropbox 风格。
不重写文件服务、不新增数据库/中间件/独立前端服务、不使用 Docker；文件的上传、下载、重命名、移动、复制、删除、搜索、预览、权限全部是 copyparty 原生实现。

```
CopyPart-Dropbox/
├── web/
│   ├── dropbox.css    # 视觉改造（浅色+深色，跟随原生主题切换）
│   └── dropbox.js     # DOM 增强（工具栏图标/标签、文件图标、侧栏导航、表头中文）
├── party.conf         # copyparty 配置（卷挂载、账号、前端注入都在这里）
├── start.sh           # 启动脚本
├── README.md          # 本文档
├── shares/            # 数据目录示例（用户数据，不入库；实际挂载见 party.conf）
└── my_collection/     # 旧版 flask 收藏数据（保留中，未删除）
```

---

## 一、快速上手

```bash
cd /home/lcx/Project/CopyPart-Dropbox
./start.sh                                # 前台运行，Ctrl-C 停止
nohup ./start.sh > /tmp/copyparty.log 2>&1 &   # 后台常驻
```

- 本机：http://127.0.0.1:3923/
- 内网：http://192.168.10.7:3923/ （本机 IP 用 `hostname -I` 查；不通时 `sudo ufw allow 3923/tcp`）

也可以用你自己习惯的 screen/tmux 跑：

```bash
screen -S copyparty
cd /home/lcx/Project/CopyPart-Dropbox && ./start.sh
# Ctrl-A D 退出 screen，服务继续在后台跑
```

**改了 dropbox.css / dropbox.js 不需要重启**，浏览器 Ctrl-Shift-R 强制刷新即可。
**改了 party.conf（路径/账号/权限/端口）需要重启进程**（Ctrl-C 后再启动，或 `pkill -f "copyparty -c party.conf"` 后重新启动）。

---

## 二、我能看到哪些文件？（目录映射）

网页上的路径和磁盘目录的对应关系全部由 `party.conf` 的 **卷（volume）** 决定：

```ini
[/r]                # ← 网页 URL 前缀：http://IP:3923/r/
  ../shares         # ← 对应的磁盘目录（相对路径相对本仓库根目录，也可写绝对路径）
  accs:
    rwmd: *         # ← 权限（含义见下节）
```

即 **`/r/` ↔ `/home/lcx/Project/CopyPart-Dropbox/shares/`**。目前服务器上只有这一个数据卷（里面是演示文件）+ 一个 `/ui` 前端资源卷（只读，不用管）。

想看/管理其他目录，就加一个卷段落，改完重启进程：

```ini
[/downloads]              # 网页上是 /downloads/
  /home/lcx/Downloads     # 磁盘上的真实目录
  accs:
    rwmd: lcx             # 只有账号 lcx 可写
    r: *                  # 其他人只读

[/]                       # 挂载整台服务器（像旧 flask 一样全盘可浏览）
  /
  accs:
    r: *                  # 建议整盘只读！
```

多个卷会同时出现在左侧目录树里。**不配置的目录在网页上完全不可见**，不用担心泄露。

---

## 三、用户名和密码在哪里设置？

账号在 `party.conf` 的 **`[accounts]`** 段定义，权限用 **`accs:`** 绑定到卷：

```ini
[accounts]                # ← 账号定义：用户名: 密码
  lcx: 你的密码
  guest: guest123

[/r]
  ../shares
  accs:
    rwmd: lcx             # lcx 有 读/写/移动/删除 权限
    r: guest              # guest 只读
    # r: *               # ← 若保留这行则"任何人免登录只读"；删掉它就必须登录
```

说明：

- 一个账号可以出现在多个卷里，权限各卷独立。
- 权限字母含义：`r` 读 / `w` 上传 / `m` 移动改名 / `d` 删除 / `g` 获取直链。`rwmd` 就是全权。
- **匿名访问**：`accs` 里的 `*` 表示不登录也有该权限；不写 `*` 就必须登录。
- 登录方式：网页右上角 **Login**，或直接访问 `http://IP:3923/?h`（控制面板）登录。登录状态存在 cookie 里，重启浏览器一般仍有效。
- 密码是明文写在 party.conf 里的（copyparty 启动时自动做哈希校验），所以 **party.conf 不要提交到公开仓库**（本项目是私有仓库，且示例里密码位是占位符）。
- 想给整台服务器所有卷统一加认证，也可以用命令行参数 `-a lcx:密码`，但写进 party.conf 更好管理。

改完账号/权限后**重启进程**生效，浏览器重新 Login。

---

## 四、copyparty 自动生成的文件（不用管）

| 位置 | 内容 | 说明 |
|---|---|---|
| `~/.config/copyparty/sessions.db` | 登录会话 | 自动维护 |
| `<数据卷>/.hist/up2k.db` | 搜索索引 + 上传历史 | 侧栏"图片/视频"智能入口、🔎 搜索、上传管理都靠它；自动更新 |

不想让 `.hist` 出现在数据目录里，在 `[global]` 加 `hist: ~/.config/copyparty/hist` 即可挪走。
索引一般自动增量更新；想强制重建：`pkill -f copyparty` 后在 `party.conf` 的 `[global]` 临时加一行 `re-i` 启动一次，完成后再删掉该行重启。

---

## 五、日常使用

- **上传**：顶栏"上传"按钮选文件，或直接把文件拖到页面里；支持断点续传、秒传去重、进度面板。
- **下载**：点击文件名直接预览/播放；右键 → download；勾选多个后可打包 zip 下载；点目录行的 `zip` 徽章打包整个文件夹。
- **重命名/移动/复制**：右键菜单 rename / cut / copy / paste；也可勾选后用右下角工具条。跨目录：cut 后进目标目录 paste。
- **多选**：Ctrl 单选、Shift 范围选、右键 select all / invert selection。
- **排序**：点击表头（名称/大小/类型/修改日期）。
- **网格视图**：顶栏"网格"按钮（图片目录会自动出缩略图）；**列表为默认视图**。
- **搜索**：顶栏 🔎；侧栏的 图片/视频/音乐/PDF/文档 是预置好条件的快速搜索。
- **预览**：图片点击放大、txt/md 点击渲染、PDF 浏览器原生预览。
- **视频播放**：列表或网格里点击视频/图片（mp4/mkv/webm/m4v/mov/png/jpg 等）会用内置 lightbox 打开——右上 **X** 关闭（常显）、`ESC` 关闭、**`↑`/`↓` 切换上一个/下一个**；看视频时 **`←`/`→` 按一次 = 前进 / 后退一帧**（按视频真实帧率，不固定假设 25fps；按住不放 = 连续走），不改变播放状态（暂停就暂停、播放就播放）；看图片时 `←`/`→` 切换上一张/下一张。播放快捷键：`空格/P` 播放暂停、`U/O` 跳转 ∓10 秒、`0-9` 跳转百分比、`M` 静音、`V` 循环。其他格式（avi/wmv 等）保持浏览器原生打开方式。
- **深色模式**：右上 ⚙️ 设置 → theme 下拉切换，界面自动适配。
- **上传管理（🧯）**：撤销/中止最近的上传。
- **键盘快捷键**：`G` 切换列表/网格，`B` 切换侧栏，`F2` 重命名，`Ctrl-X/C/V` 剪切/复制/粘贴，`Ctrl-K` 删除（完整列表见 ⚙️ 设置里的 hotkeys）。

### 默认隐藏的按钮

`📟 日志`、`🎈 经典上传`、`♫ 媒体面板`默认隐藏。恢复方法：编辑 `web/dropbox.js`，把对应 id 从 `OP_HIDE` 数组删掉，刷新页面。

---

## 六、原始界面恢复方法

- 临时体验原生界面：直接访问 `http://IP:3923/r/?b=u`（原生无 JS 模板）。
- 永久恢复：注释掉 `party.conf` 里这两行并重启进程：
  ```ini
  # css-browser: /ui/dropbox.css
  # js-browser: /ui/dropbox.js
  ```
  本方案未修改任何 copyparty 源码/内置文件，去掉两行参数即 100% 无痕还原。

---

## 七、升级 copyparty 如何保留自定义界面

1. 升级只需 `python -m pip install -U copyparty`，重启进程后自定义前端自动保留（注入走官方参数）。
2. 大版本升级后建议过一遍核心功能：上传/下载/重命名/删除/移动/复制/搜索/预览/网格/右键菜单/深色模式。
3. 若新版前端 DOM 大改导致样式错乱，按第六节两行注释立即回退；后续只需小修 `dropbox.css` 对应选择器。
4. 所有自定义都集中在 `web/` 两个文件里，升级不会碰到它们。

---

## 八、实现原理（维护用）

- **注入通道**：`--css-browser` / `--js-browser` 是官方参数，页面以带 CSP nonce 的 `<link>`/`<script>` 加载，无需改源码。
- **主题**：原生配色全部由 CSS 变量驱动；`dropbox.css` 在 `html.y`（浅色）/`html.z`（深色）作用域整体覆盖变量并重排组件，原生控件（toast/模态/上传队列）自动跟随。
- **图标**：内联 SVG + CSS mask，无外部依赖，深浅色自动适配。
- **JS 增强**：只读官方顶层对象（`treectl`/`fileman`/`msel`），全部 try/catch 保护——某项增强失效也不影响原生功能。
- **已知上游小问题**：copyparty 的 `cliptxt()` 在无系统剪贴板权限时可能报 `ok is not a function`（复制文件到剪贴板的旁路功能）。`dropbox.js` 末尾有兼容垫片消除该报错，不影响功能。

---

## 九、旧版 flask_show 的处置

- `flask_show.py`、`app.py`、`templates/`、`.video_cache/`（1.8G 转码缓存）、`.tools/`、`__pycache__/` 已删除（代码历史保留在 git 提交记录里）。
- `my_collection/`（61MB 收藏视频副本 + `_notes.json` 误报分析笔记）**保留中**——里面有独特的工作笔记；确认不再需要时手动删除即可。
- 旧目录名 `/home/lcx/Project/flask_show` 留了一个指向本项目的软链接，防止旧配置/习惯引用失效，不需要时可删除。
