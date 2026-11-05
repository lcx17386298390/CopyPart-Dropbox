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
    """收集目录下的媒体文件；recursive 时包含子目录，rel_dir 为相对当前目录的子路径"""
    files = []
    truncated = False

    def add(path, rel_dir):
        nonlocal truncated
        if len(files) >= MAX_WALK_FILES:
            truncated = True
            return
        try:
            size = path.stat().st_size
        except OSError:
            return
        files.append({
            'name': path.name,
            'path': str(path),
            'rel_dir': rel_dir,
            'size': size,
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
                if is_image_file(fname) or is_video_file(fname):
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
                if entry.is_file() and (is_image_file(entry.name) or is_video_file(entry.name)):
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
        return send_file(str(path))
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
        cache_key = hashlib.sha256(
            f"{path}:{path.stat().st_mtime_ns}".encode('utf-8')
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
        response.headers['Cache-Control'] = 'public, max-age=86400'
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
