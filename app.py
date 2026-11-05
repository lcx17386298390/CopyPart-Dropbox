import os
import io
import json
import base64
import hashlib
import shutil
import zipfile
import tarfile
import gzip
import subprocess
import datetime
from pathlib import Path

import cv2
from PIL import Image
from flask import Flask, request, jsonify, render_template, send_file

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 4 * 1024 * 1024 * 1024  # 上传单次上限 4GB

# 转码缓存目录（浏览器播不了的编码统一转成 H.264 MP4 后缓存于此）
VIDEO_CACHE_DIR = Path(__file__).resolve().parent / '.video_cache'
# 我的收藏：分组子目录存放文件副本，小记保存在 _notes.json
COLLECTION_DIR = Path(__file__).resolve().parent / 'my_collection'
COLLECTION_NOTES_FILE = COLLECTION_DIR / '_notes.json'
SUPPORTED_IMAGE_FORMATS = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp'}
SUPPORTED_VIDEO_FORMATS = {'.mp4', '.avi', '.mkv', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.3gp'}
SUPPORTED_ARCHIVE_FORMATS = {'.zip', '.7z', '.rar', '.tar', '.gz', '.tgz', '.bz2', '.tbz2', '.xz', '.txz'}
# 递归遍历时跳过的系统目录（没有媒体文件且遍历极慢）
PRUNE_DIRS = {'/proc', '/sys', '/dev', '/run'}
# 递归列出的文件数上限，防止点到大目录时卡死
MAX_WALK_FILES = 5000


def is_image_file(filename):
    return Path(filename).suffix.lower() in SUPPORTED_IMAGE_FORMATS


def is_video_file(filename):
    return Path(filename).suffix.lower() in SUPPORTED_VIDEO_FORMATS


def resolve_request_path(raw_path):
    """把请求参数转换为绝对 Path（Flask 已自动做 URL 解码），非法返回 None"""
    p = (raw_path or '').replace('\n', '').replace('\r', '').strip()
    if not p.startswith('/'):
        return None
    return Path(p)


def dir_has_subdirectory(path):
    """判断目录下是否还有子目录（遇到第一个就返回，尽量快）"""
    try:
        for child in path.iterdir():
            try:
                if child.is_dir():
                    return True
            except OSError:
                continue
    except (PermissionError, OSError):
        pass
    return False


def unique_path(path):
    """目标已存在时自动追加序号，返回不存在的 Path"""
    if not path.exists():
        return path
    counter = 1
    while True:
        candidate = path.parent / f"{path.stem}_{counter}{path.suffix}"
        if not candidate.exists():
            return candidate
        counter += 1


def collect_media_files(dir_path, recursive):
    """收集目录下的所有文件（不限媒体格式，带图片/视频标记）；
    recursive 时包含子目录，rel_dir 为相对当前目录的子路径"""
    files = []
    truncated = False

    def add(path, rel_dir):
        nonlocal truncated
        if len(files) >= MAX_WALK_FILES:
            truncated = True
            return
        try:
            stat = path.stat()
        except OSError:
            return
        files.append({
            'name': path.name,
            'path': str(path),
            'rel_dir': rel_dir,
            'size': stat.st_size,
            'mtime': stat.st_mtime_ns,
            'extension': path.suffix.lower(),
            'is_image': is_image_file(path.name),
            'is_video': is_video_file(path.name),
        })

    if recursive:
        for root, dirs, names in os.walk(str(dir_path), onerror=lambda e: None):
            if root in PRUNE_DIRS:
                dirs[:] = []
                continue
            dirs.sort(key=str.casefold)
            rel_dir = '' if root == str(dir_path) else os.path.relpath(root, dir_path)
            for fname in sorted(names, key=str.casefold):
                add(Path(root) / fname, rel_dir)
                if truncated:
                    return files, truncated
    else:
        try:
            entries = list(dir_path.iterdir())
        except (PermissionError, OSError):
            entries = []
        for entry in sorted(entries, key=lambda x: x.name.casefold()):
            try:
                if entry.is_file():
                    add(entry, '')
            except OSError:
                continue
    return files, truncated


def probe_video_codec(abs_path):
    """用ffprobe查询视频轨编码和像素格式，失败时返回None"""
    try:
        result = subprocess.run(
            ['ffprobe', '-v', 'error', '-select_streams', 'v:0',
             '-show_entries', 'stream=codec_name,pix_fmt',
             '-of', 'csv=p=0', str(abs_path)],
            capture_output=True, text=True, timeout=30
        )
        if result.returncode != 0:
            return None
        parts = [p.strip() for p in result.stdout.strip().split(',')]
        codec = parts[0] if parts else ''
        pix_fmt = parts[1] if len(parts) > 1 else ''
        return codec, pix_fmt
    except Exception as e:
        print(f"ffprobe 查询失败 {abs_path}: {e}")
        return None


def is_within_dir(parent, child):
    return str(child).startswith(str(parent) + os.sep)


def load_collection_notes():
    try:
        return json.loads(COLLECTION_NOTES_FILE.read_text(encoding='utf-8'))
    except Exception:
        return {}


def save_collection_notes(notes):
    COLLECTION_DIR.mkdir(parents=True, exist_ok=True)
    COLLECTION_NOTES_FILE.write_text(
        json.dumps(notes, ensure_ascii=False, indent=2), encoding='utf-8')


COLLECTION_INDEX_FILE = COLLECTION_DIR / '_index.json'


def load_collection_index():
    try:
        return json.loads(COLLECTION_INDEX_FILE.read_text(encoding='utf-8'))
    except Exception:
        return {}


def save_collection_index(index):
    COLLECTION_DIR.mkdir(parents=True, exist_ok=True)
    COLLECTION_INDEX_FILE.write_text(
        json.dumps(index, ensure_ascii=False, indent=2), encoding='utf-8')


def find_collection_entry(source_path):
    """查找源文件对应的收藏项，返回 (rel_path, group) 或 None。
    优先精确索引（源绝对路径 -> 收藏副本）；对索引产生之前的旧收藏，
    回退为按文件名在各分组中匹配，命中后写入索引。"""
    if not COLLECTION_DIR.is_dir():
        return None
    src = str(source_path)
    index = load_collection_index()
    rel = index.get(src)
    if rel:
        if (COLLECTION_DIR / rel).is_file():
            return rel, rel.split('/', 1)[0]
        # 索引指向的副本已不存在，清掉脏数据
        index.pop(src, None)
        save_collection_index(index)

    name = Path(source_path).name
    try:
        group_dirs = [d for d in COLLECTION_DIR.iterdir() if d.is_dir()]
    except OSError:
        return None
    for gdir in group_dirs:
        candidate = gdir / name
        if candidate.is_file():
            rel = f"{gdir.name}/{name}"
            index[src] = rel
            save_collection_index(index)
            return rel, gdir.name
    return None


def sanitize_dir_name(name):
    return "".join(c for c in (name or '').strip() if c not in r'<>:"/\|?*').strip()


def safe_extract_zip(src, dest):
    """解压zip，校验所有成员路径不逃逸目标目录"""
    dest_resolved = dest.resolve()
    with zipfile.ZipFile(src) as zf:
        for member in zf.namelist():
            target = (dest / member).resolve()
            if not is_within_dir(dest_resolved, target):
                raise ValueError(f'压缩包内存在非法路径: {member}')
        zf.extractall(dest)


def safe_extract_tar(src, dest):
    """解压tar系列，校验成员路径和软链接目标不逃逸"""
    dest_resolved = dest.resolve()
    with tarfile.open(src, 'r:*') as tf:
        for member in tf.getmembers():
            target = (dest / member.name).resolve()
            if not is_within_dir(dest_resolved, target):
                raise ValueError(f'压缩包内存在非法路径: {member.name}')
            if member.issym() or member.islnk():
                link_target = (target.parent / member.linkname).resolve()
                if not is_within_dir(dest_resolved, link_target):
                    raise ValueError(f'压缩包内存在非法链接: {member.name} -> {member.linkname}')
        tf.extractall(dest)


def archive_base_name(path):
    """去掉压缩包后缀得到基础名（处理 .tar.gz 这类双后缀）"""
    name = path.name
    low = name.lower()
    for double in ('.tar.gz', '.tar.bz2', '.tar.xz', '.tgz', '.tbz2', '.txz'):
        if low.endswith(double):
            return name[:-len(double)]
    return path.stem


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/api/subdirs')
def api_subdirs():
    """获取目录的直接子目录列表（目录树懒加载用）"""
    try:
        parent = request.args.get('path', '/')
        p = Path(parent) if parent.startswith('/') else Path('/')
        if not p.is_dir():
            return jsonify({'success': False, 'error': '目录不存在'})

        children = []
        try:
            entries = list(p.iterdir())
        except (PermissionError, OSError):
            entries = []
        for child in entries:
            try:
                if child.is_dir():
                    children.append({
                        'name': child.name,
                        'path': str(child),
                        'has_children': dir_has_subdirectory(child),
                    })
            except OSError:
                continue
        children.sort(key=lambda c: c['name'].casefold())
        return jsonify({'success': True, 'data': children})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/files')
def api_files():
    """获取目录中的媒体文件列表（分页，可选包含子目录）"""
    try:
        directory = request.args.get('path', '')
        recursive = request.args.get('recursive', '0') == '1'
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('page_size', 16))

        path = resolve_request_path(directory)
        if path is None:
            return jsonify({'success': False, 'error': '路径无效'})
        if not path.is_dir():
            return jsonify({'success': False, 'error': '目录不存在'})

        all_files, truncated = collect_media_files(path, recursive)

        total_count = len(all_files)
        start_idx = (page - 1) * page_size
        paginated_files = all_files[start_idx:start_idx + page_size]

        # 标注收藏状态（卡片上显示 ⭐ 分组徽标用）
        for f in paginated_files:
            entry = find_collection_entry(Path(f['path']))
            f['fav_group'] = entry[1] if entry else None

        pagination = {
            'page': page,
            'page_size': page_size,
            'total_count': total_count,
            'total_pages': (total_count + page_size - 1) // page_size
        }

        return jsonify({
            'success': True,
            'data': paginated_files,
            'pagination': pagination,
            'current_directory': str(path),
            'truncated': truncated,
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/file')
def api_file():
    """获取文件内容（用于图片预览等）"""
    try:
        path = resolve_request_path(request.args.get('path', ''))
        if path is None:
            return jsonify({'success': False, 'error': '路径无效'})
        if not path.exists() or not path.is_file():
            return jsonify({'success': False, 'error': 'File not found'})
        response = send_file(str(path))
        response.headers['Cache-Control'] = 'no-cache'  # 图片等文件同名替换后也能立即刷新
        return response
    except Exception as e:
        print(f"文件访问错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/video_stream')
def api_video_stream():
    """视频播放专用接口：把浏览器不支持的编码转码为 H.264 MP4 后返回

    浏览器 <video> 只能解 H.264/VP8/VP9/AV1，而源文件可能是
    MPEG-4 Part 2、AVI 容器或带 PCM A-law 音频，直接送原始文件无法播放。
    转码结果按「源文件路径+修改时间」缓存到 VIDEO_CACHE_DIR，
    二次播放直接走缓存；已符合 H.264+yuv420p 的视频只重编码音频，视频流复制。
    缓存文件通过 send_file 返回，自带 Range 支持，进度条可以拖动。
    """
    path = resolve_request_path(request.args.get('path', ''))
    if path is None:
        return jsonify({'success': False, 'error': '路径无效'})
    if not path.exists() or not path.is_file():
        return jsonify({'success': False, 'error': 'File not found'})

    try:
        stat = path.stat()
        # 缓存键 = 路径 + 大小 + 修改时间：文件被同名替换（即使保留时间戳）也能失效重建
        cache_key = hashlib.sha256(
            f"{path}:{stat.st_size}:{stat.st_mtime_ns}".encode('utf-8')
        ).hexdigest()[:32]
        cache_file = VIDEO_CACHE_DIR / f"{path.stem[:50]}_{cache_key}.mp4"

        if not cache_file.exists():
            VIDEO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            # 临时文件带上pid，避免并发请求互相同名文件
            tmp_file = cache_file.with_name(f"{cache_file.stem}.tmp{os.getpid()}.mp4")

            codec_info = probe_video_codec(path)
            if codec_info and codec_info[0] == 'h264' and codec_info[1] == 'yuv420p':
                video_args = ['-c:v', 'copy']
            else:
                video_args = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
                              '-pix_fmt', 'yuv420p']

            cmd = [
                'ffmpeg', '-y', '-v', 'error', '-i', str(path),
                '-map', '0:v:0', '-map', '0:a:0?',
                *video_args,
                '-c:a', 'aac', '-b:a', '64k',
                '-avoid_negative_ts', 'make_zero',
                '-movflags', '+faststart',
                '-f', 'mp4', str(tmp_file),
            ]

            print(f"开始转码: {path} -> {cache_file.name}")
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)

            if result.returncode != 0 or not tmp_file.exists():
                err = result.stderr.strip()[-300:] if result.stderr else '未知错误'
                print(f"转码失败 {path}: {err}")
                if tmp_file.exists():
                    tmp_file.unlink()
                return jsonify({'success': False, 'error': f'转码失败: {err}'})

            tmp_file.replace(cache_file)
            print(f"转码完成: {path}")

        response = send_file(str(cache_file), mimetype='video/mp4')
        # no-cache = 每次都带 ETag 条件校验：文件没变回 304（几乎无流量），
        # 变了立即返回新内容，不会再出现同名文件替换后仍播旧视频的问题
        response.headers['Cache-Control'] = 'no-cache'
        return response

    except subprocess.TimeoutExpired:
        print(f"转码超时: {path}")
        return jsonify({'success': False, 'error': '转码超时（文件过大）'})
    except Exception as e:
        print(f"视频转码错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/video_preview')
def api_video_preview():
    """生成视频预览图（取第一帧）"""
    try:
        path = resolve_request_path(request.args.get('path', ''))
        if path is None:
            return jsonify({'success': False, 'error': '路径无效'})
        if not path.exists() or not path.is_file():
            return jsonify({'success': False, 'error': 'File not found'})

        # 使用OpenCV读取视频并获取第一帧
        cap = cv2.VideoCapture(str(path))
        success, frame = cap.read()
        cap.release()

        if not success:
            return jsonify({'success': False, 'error': '无法读取视频帧'})

        # 将OpenCV BGR格式转换为RGB
        frame_rgb = cv2.cvtColor(frame, cv2.COLOR_BGR2RGB)

        # 调整预览图大小以节省带宽
        height, width = frame_rgb.shape[:2]
        max_size = 300
        if width > height:
            new_width = max_size
            new_height = int(height * max_size / width)
        else:
            new_height = max_size
            new_width = int(width * max_size / height)

        frame_resized = cv2.resize(frame_rgb, (new_width, new_height))

        # 转换为PIL图像然后转换为base64
        pil_img = Image.fromarray(frame_resized)
        img_buffer = io.BytesIO()
        pil_img.save(img_buffer, format='JPEG', quality=80)
        img_buffer.seek(0)

        img_base64 = base64.b64encode(img_buffer.getvalue()).decode('utf-8')

        return jsonify({
            'success': True,
            'preview': f'data:image/jpeg;base64,{img_base64}',
            'width': new_width,
            'height': new_height
        })
    except Exception as e:
        print(f"生成视频预览错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/upload', methods=['POST'])
def api_upload():
    """上传文件到指定目录"""
    try:
        target = resolve_request_path(request.form.get('target', ''))
        if target is None or not target.is_dir():
            return jsonify({'success': False, 'error': '目标目录不存在'})

        uploaded = []
        failed = []
        for f in request.files.getlist('files'):
            try:
                filename = os.path.basename(f.filename or '')
                if not filename:
                    failed.append(f.filename or '(空文件名)')
                    continue
                dest = unique_path(target / filename)
                f.save(str(dest))
                uploaded.append(dest.name)
            except Exception as e:
                print(f"上传文件失败 {f.filename}: {e}")
                failed.append(f.filename or '(未知)')

        message = f'成功上传 {len(uploaded)} 个文件到 {target}'
        if failed:
            message += f'，{len(failed)} 个失败'
        return jsonify({'success': True, 'uploaded': uploaded,
                        'failed': failed, 'message': message})
    except Exception as e:
        print(f"上传错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/extract', methods=['POST'])
def api_extract():
    """解压压缩包到其所在目录下的同名子文件夹（类似 Windows 的"全部解压"）"""
    try:
        data = request.get_json()
        path = resolve_request_path(data.get('path', ''))
        if path is None or not path.is_file():
            return jsonify({'success': False, 'error': '文件不存在'})
        if path.suffix.lower() not in SUPPORTED_ARCHIVE_FORMATS:
            return jsonify({'success': False, 'error': '不支持的压缩格式'})

        dest = unique_path(path.parent / archive_base_name(path))
        dest.mkdir(parents=True)
        ext = path.suffix.lower()

        if ext == '.zip':
            safe_extract_zip(path, dest)
        elif ext in ('.7z', '.rar'):
            tool = shutil.which('7z') or shutil.which('7za') or shutil.which('7zr')
            if not tool:
                dest.rmdir()
                return jsonify({'success': False, 'error': '服务器未安装 7z，无法解压该格式'})
            result = subprocess.run(
                [tool, 'x', '-y', f'-o{dest}', str(path)],
                capture_output=True, text=True, timeout=600
            )
            if result.returncode != 0:
                err = (result.stderr or result.stdout or '').strip()[-300:]
                shutil.rmtree(dest, ignore_errors=True)
                return jsonify({'success': False, 'error': f'解压失败: {err}'})
        else:
            # tar 系列；单独的 .gz 文件不是 tar 包时退化为 gunzip
            try:
                safe_extract_tar(path, dest)
            except tarfile.ReadError:
                if ext == '.gz':
                    out_file = dest / path.stem
                    with gzip.open(path, 'rb') as fin, open(out_file, 'wb') as fout:
                        shutil.copyfileobj(fin, fout)
                else:
                    raise

        return jsonify({'success': True, 'message': f'已解压到 {dest.name}/', 'dest': str(dest)})
    except ValueError as e:
        return jsonify({'success': False, 'error': str(e)})
    except Exception as e:
        print(f"解压错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


# ================= 移动 / 复制 =================
@app.route('/api/transfer', methods=['POST'])
def api_transfer():
    """移动或复制文件/文件夹到目标目录（重名自动加序号）"""
    try:
        data = request.get_json()
        mode = data.get('mode', 'move')
        target = resolve_request_path(data.get('target', ''))
        paths = data.get('paths', [])

        if mode not in ('move', 'copy'):
            return jsonify({'success': False, 'error': 'mode 必须是 move 或 copy'})
        if target is None or not target.is_dir():
            return jsonify({'success': False, 'error': '目标目录不存在'})
        if not paths:
            return jsonify({'success': False, 'error': '没有选择要操作的项'})

        done, failed = [], []
        target_resolved = target.resolve()
        for p in paths:
            try:
                src = resolve_request_path(p)
                if src is None or not src.exists():
                    failed.append(f"{p}: 不存在")
                    continue
                if mode == 'move' and src.is_dir() and is_within_dir(src.resolve(), target_resolved):
                    failed.append(f"{p}: 不能移动到自身内部")
                    continue
                dest = unique_path(target / src.name)
                if mode == 'move':
                    shutil.move(str(src), str(dest))
                elif src.is_dir():
                    shutil.copytree(str(src), str(dest))
                else:
                    shutil.copy2(str(src), str(dest))
                done.append(str(dest))
            except Exception as e:
                failed.append(f"{p}: {e}")

        action = '移动' if mode == 'move' else '复制'
        message = f'{action}完成 {len(done)} 项'
        if failed:
            message += f'，{len(failed)} 项失败'
        return jsonify({'success': True, 'done': done, 'failed': failed, 'message': message})
    except Exception as e:
        print(f"移动/复制错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


# ================= 我的收藏 =================
@app.route('/api/collection/groups')
def api_collection_groups():
    """收藏分组列表（my_collection 下的子目录），带文件数"""
    try:
        COLLECTION_DIR.mkdir(parents=True, exist_ok=True)
        groups = []
        for child in COLLECTION_DIR.iterdir():
            try:
                if child.is_dir():
                    count = sum(1 for f in child.iterdir() if f.is_file())
                    groups.append({'name': child.name, 'count': count})
            except OSError:
                continue
        groups.sort(key=lambda g: g['name'].casefold())
        return jsonify({'success': True, 'data': groups})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/collection/create_group', methods=['POST'])
def api_collection_create_group():
    try:
        data = request.get_json()
        name = sanitize_dir_name(data.get('name', ''))
        if not name:
            return jsonify({'success': False, 'error': '分组名不能为空'})
        group_dir = COLLECTION_DIR / name
        if group_dir.exists():
            return jsonify({'success': False, 'error': '分组已存在'})
        group_dir.mkdir(parents=True)
        return jsonify({'success': True, 'message': '分组创建成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/collection/delete_group', methods=['POST'])
def api_collection_delete_group():
    try:
        data = request.get_json()
        name = sanitize_dir_name(data.get('name', ''))
        if not name:
            return jsonify({'success': False, 'error': '分组名不能为空'})
        group_dir = COLLECTION_DIR / name
        if not group_dir.is_dir():
            return jsonify({'success': False, 'error': '分组不存在'})
        shutil.rmtree(group_dir)
        # 清理该分组下所有小记和收藏索引
        prefix = name + '/'
        notes = {k: v for k, v in load_collection_notes().items() if not k.startswith(prefix)}
        save_collection_notes(notes)
        index = {k: v for k, v in load_collection_index().items() if not v.startswith(prefix)}
        save_collection_index(index)
        return jsonify({'success': True, 'message': '分组已删除'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/collection/files')
def api_collection_files():
    """某分组下的收藏文件列表（带小记）"""
    try:
        group = sanitize_dir_name(request.args.get('group', ''))
        if not group:
            return jsonify({'success': False, 'error': '请指定分组'})
        group_dir = COLLECTION_DIR / group
        if not group_dir.is_dir():
            return jsonify({'success': False, 'error': '分组不存在'})

        notes = load_collection_notes()
        files = []
        try:
            entries = list(group_dir.iterdir())
        except OSError:
            entries = []
        for f in sorted(entries, key=lambda x: x.name.casefold()):
            try:
                if not f.is_file():
                    continue
                rel = f"{group}/{f.name}"
                stat = f.stat()
                files.append({
                    'name': f.name,
                    'path': str(f),
                    'rel_path': rel,
                    'note': notes.get(rel, ''),
                    'size': stat.st_size,
                    'mtime': stat.st_mtime_ns,
                    'extension': f.suffix.lower(),
                    'is_image': is_image_file(f.name),
                    'is_video': is_video_file(f.name),
                })
            except OSError:
                continue
        return jsonify({'success': True, 'data': files, 'group': group})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/collection/status')
def api_collection_status():
    """查询源文件的收藏状态：是否已收藏、所在分组、小记"""
    try:
        src = resolve_request_path(request.args.get('path', ''))
        if src is None or not src.is_file():
            return jsonify({'success': False, 'error': '文件不存在'})
        entry = find_collection_entry(src)
        if not entry:
            return jsonify({'success': True, 'favorited': False})
        rel, group = entry
        note = load_collection_notes().get(rel, '')
        return jsonify({'success': True, 'favorited': True, 'group': group,
                        'rel_path': rel, 'note': note})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/collection/add', methods=['POST'])
def api_collection_add():
    """收藏/更新收藏：
    - 未收藏过：复制一份到分组目录并记录小记
    - 已收藏且分组不变：仅更新小记（不重复复制）
    - 已收藏且换了分组：把收藏副本移动到新分组（小记跟随）"""
    try:
        data = request.get_json()
        src = resolve_request_path(data.get('path', ''))
        group = sanitize_dir_name(data.get('group', ''))
        note = (data.get('note', '') or '').strip()

        if src is None or not src.is_file():
            return jsonify({'success': False, 'error': '文件不存在'})
        if not group:
            return jsonify({'success': False, 'error': '分组名不能为空'})

        group_dir = COLLECTION_DIR / group
        group_dir.mkdir(parents=True, exist_ok=True)
        notes = load_collection_notes()
        index = load_collection_index()
        entry = find_collection_entry(src)

        if entry:
            old_rel, old_group = entry
            old_file = COLLECTION_DIR / old_rel
            if old_group == group:
                notes[old_rel] = note
                save_collection_notes(notes)
                return jsonify({'success': True,
                                'message': f'已在分组 {group}，小记已更新',
                                'rel_path': old_rel})
            # 换分组：移动副本和小记
            dest = unique_path(group_dir / src.name)
            shutil.move(str(old_file), str(dest))
            new_rel = f"{group}/{dest.name}"
            notes.pop(old_rel, None)
            notes[new_rel] = note
            save_collection_notes(notes)
            index[str(src)] = new_rel
            save_collection_index(index)
            return jsonify({'success': True,
                            'message': f'收藏已从 {old_group} 移动到 {group}',
                            'rel_path': new_rel})

        dest = unique_path(group_dir / src.name)
        shutil.copy2(str(src), str(dest))
        rel = f"{group}/{dest.name}"
        notes[rel] = note
        save_collection_notes(notes)
        index[str(src)] = rel
        save_collection_index(index)
        return jsonify({'success': True, 'message': f'已收藏到 {group}', 'rel_path': rel})
    except Exception as e:
        print(f"收藏错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/collection/note', methods=['POST'])
def api_collection_note():
    """修改收藏文件的小记"""
    try:
        data = request.get_json()
        rel = (data.get('rel_path', '') or '').replace('\\', '/')
        note_file = COLLECTION_DIR / rel
        if not is_within_dir(COLLECTION_DIR.resolve(), note_file.resolve()):
            return jsonify({'success': False, 'error': '非法路径'})

        notes = load_collection_notes()
        notes[rel] = (data.get('note', '') or '').strip()
        save_collection_notes(notes)
        return jsonify({'success': True, 'message': '小记已保存'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/collection/remove_file', methods=['POST'])
def api_collection_remove_file():
    """从收藏中移除文件（删除副本和小记，不影响原文件）"""
    try:
        data = request.get_json()
        rel = (data.get('rel_path', '') or '').replace('\\', '/')
        note_file = COLLECTION_DIR / rel
        if not is_within_dir(COLLECTION_DIR.resolve(), note_file.resolve()):
            return jsonify({'success': False, 'error': '非法路径'})
        if note_file.is_file():
            note_file.unlink()

        notes = load_collection_notes()
        notes.pop(rel, None)
        save_collection_notes(notes)
        index = load_collection_index()
        index = {k: v for k, v in index.items() if v != rel}
        save_collection_index(index)
        return jsonify({'success': True, 'message': '已移出收藏'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/create_directory', methods=['POST'])
def api_create_directory():
    """在指定目录下创建新文件夹"""
    try:
        data = request.get_json()
        parent = resolve_request_path(data.get('parent_path', '/'))
        directory_name = data.get('directory_name', '')

        if parent is None or not parent.is_dir():
            return jsonify({'success': False, 'error': '父目录不存在'})
        if not directory_name:
            return jsonify({'success': False, 'error': '目录名不能为空'})

        # 清理目录名中的非法字符
        directory_name = "".join(c for c in directory_name if c not in r'<>:"/\|?*')
        if not directory_name:
            return jsonify({'success': False, 'error': '目录名不能为空'})

        new_directory = parent / directory_name
        if new_directory.exists():
            return jsonify({'success': False, 'error': '目录已存在'})

        new_directory.mkdir(parents=True)

        return jsonify({
            'success': True,
            'message': '目录创建成功',
            'path': str(new_directory)
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/delete_directory', methods=['POST'])
def api_delete_directory():
    """删除空目录"""
    try:
        data = request.get_json()
        target = resolve_request_path(data.get('directory_path', ''))

        if target is None or str(target) == '/':
            return jsonify({'success': False, 'error': '不允许删除该目录'})
        if not target.exists() or not target.is_dir():
            return jsonify({'success': False, 'error': '目录不存在'})

        # 只允许删除空目录
        has_entries = any(target.iterdir())
        if has_entries:
            return jsonify({'success': False, 'error': '目录非空，请先清空目录内容'})

        target.rmdir()

        return jsonify({'success': True, 'message': '目录删除成功'})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/download_files', methods=['POST'])
def api_download_files():
    """多文件打包ZIP下载"""
    try:
        data = request.get_json()
        file_paths = data.get('file_paths', [])

        if not file_paths:
            return jsonify({'success': False, 'error': '没有选择文件'})

        memory_file = io.BytesIO()
        with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
            for file_path in file_paths:
                try:
                    p = resolve_request_path(file_path)
                    if p is None or not p.exists() or not p.is_file():
                        continue

                    # 使用原始文件名，重名时加序号
                    arcname = p.name
                    if arcname in zf.namelist():
                        name_parts = os.path.splitext(arcname)
                        counter = 1
                        while arcname in zf.namelist():
                            arcname = f"{name_parts[0]}_{counter}{name_parts[1]}"
                            counter += 1

                    zf.write(str(p), arcname=arcname)
                except Exception as e:
                    print(f"添加文件到ZIP时出错 {file_path}: {e}")
                    continue

        memory_file.seek(0)

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_filename = f"media_files_{timestamp}.zip"

        return send_file(
            memory_file,
            mimetype='application/zip',
            as_attachment=True,
            download_name=zip_filename
        )

    except Exception as e:
        print(f"下载文件错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


@app.route('/api/download', methods=['GET'])
def api_download():
    """通过URL参数下载文件（单文件直接下载，多文件打包ZIP）"""
    try:
        file_paths = request.args.getlist('file')

        if not file_paths:
            return jsonify({'success': False, 'error': '没有选择文件'})

        if len(file_paths) == 1:
            p = resolve_request_path(file_paths[0])
            if p is None or not p.exists() or not p.is_file():
                return jsonify({'success': False, 'error': '文件不存在'})
            return send_file(str(p), as_attachment=True, download_name=p.name)

        memory_file = io.BytesIO()
        with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
            for file_path in file_paths:
                try:
                    p = resolve_request_path(file_path)
                    if p is None or not p.exists() or not p.is_file():
                        continue

                    arcname = p.name
                    if arcname in zf.namelist():
                        name_parts = os.path.splitext(arcname)
                        counter = 1
                        while arcname in zf.namelist():
                            arcname = f"{name_parts[0]}_{counter}{name_parts[1]}"
                            counter += 1

                    zf.write(str(p), arcname=arcname)
                except Exception as e:
                    print(f"添加文件到ZIP时出错 {file_path}: {e}")
                    continue

        memory_file.seek(0)

        timestamp = datetime.datetime.now().strftime("%Y%m%d_%H%M%S")
        zip_filename = f"media_files_{timestamp}.zip"

        return send_file(
            memory_file,
            mimetype='application/zip',
            as_attachment=True,
            download_name=zip_filename
        )

    except Exception as e:
        print(f"下载文件错误: {e}")
        return jsonify({'success': False, 'error': str(e)})


if __name__ == '__main__':
    VIDEO_CACHE_DIR.mkdir(parents=True, exist_ok=True)

    print("媒体文件管理系统已启动")
    print(f"访问地址: http://localhost:5090")
    print(f"可浏览整个文件系统，转码缓存目录: {VIDEO_CACHE_DIR}")

    app.run(debug=True, host='0.0.0.0', port=5090)
