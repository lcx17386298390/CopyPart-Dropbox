import os
import json
from flask import Flask, request, jsonify, render_template, send_from_directory, send_file
import shutil
from pathlib import Path
import cv2
import numpy as np
from PIL import Image
import io
import base64
import subprocess
import hashlib

app = Flask(__name__)

# 配置 - 修改为您实际的媒体文件目录
BASE_DIR = "/home/lcx/files/DSM/问题分析/261103海外误报/lcx_flase"
OUTPIUT_DIR = "/home/lcx/Project/flask_show/out"
# 转码缓存目录（浏览器播不了的编码统一转成 H.264 MP4 后缓存于此）
VIDEO_CACHE_DIR = Path(OUTPIUT_DIR) / 'video_cache'
SUPPORTED_IMAGE_FORMATS = {'.jpg', '.jpeg', '.png', '.gif', '.bmp', '.webp'}
SUPPORTED_VIDEO_FORMATS = {'.mp4', '.avi', '.mkv', '.mov', '.wmv', '.flv', '.webm', '.m4v', '.3gp'}

def get_supported_files():
    return SUPPORTED_IMAGE_FORMATS.union(SUPPORTED_VIDEO_FORMATS)

def is_image_file(filename):
    return Path(filename).suffix.lower() in SUPPORTED_IMAGE_FORMATS

def is_video_file(filename):
    return Path(filename).suffix.lower() in SUPPORTED_VIDEO_FORMATS

def get_directory_structure(path, relative_to=BASE_DIR):
    """获取目录树结构 - 支持多级目录"""
    result = []
    try:
        path = Path(path)
        if not path.exists():
            return result
            
        for item in path.iterdir():
            if item.is_dir():
                # 检查目录是否有子目录或媒体文件
                has_children = any(child.is_dir() or 
                                  (child.is_file() and (is_image_file(child.name) or is_video_file(child.name)))
                                  for child in item.iterdir())
                
                children = get_directory_structure(item, relative_to)
                result.append({
                    'name': item.name,
                    'path': str(item.relative_to(relative_to)),
                    'has_children': has_children,
                    'children': children
                })
    except Exception as e:
        print(f"Error reading directory {path}: {e}")
    return result

def get_all_directories(path):
    """获取所有目录的扁平列表 - 支持多级目录"""
    directories = []
    try:
        path = Path(path)
        if not path.exists():
            return directories
            
        # 添加根目录
        directories.append({'name': '根目录', 'path': ''})
        
        for root, dirs, files in os.walk(path):
            for dir_name in dirs:
                dir_path = os.path.join(root, dir_name)
                rel_path = str(Path(dir_path).relative_to(BASE_DIR))
                # 显示层级结构
                depth = len(rel_path.split(os.sep)) - 1
                indent = "  " * depth
                directories.append({
                    'name': f"{indent}📁 {dir_name}",
                    'path': rel_path,
                    'display_name': dir_name
                })
    except Exception as e:
        print(f"Error walking directory {path}: {e}")
    return directories

def get_files_in_directory(directory, page=1, page_size=16):
    """获取目录中的文件列表（分页） - 支持多级目录"""
    try:
        # 处理多级目录路径
        if directory:
            # 清理目录路径
            directory = directory.replace('\n', '').replace('\r', '')
            path = Path(BASE_DIR) / directory
        else:
            path = Path(BASE_DIR)
            
        print(f"正在访问目录: {path}")
        
        if not path.exists():
            print(f"目录不存在: {path}")
            return [], 0
            
        # 获取所有支持的媒体文件
        all_files = []
        for item in path.iterdir():
            if item.is_file() and (is_image_file(item.name) or is_video_file(item.name)):
                file_size = item.stat().st_size
                rel_path = str(item.relative_to(BASE_DIR))
                
                all_files.append({
                    'name': item.name,
                    'path': rel_path,
                    'size': file_size,
                    'extension': item.suffix.lower(),
                    'is_image': is_image_file(item.name),
                    'is_video': is_video_file(item.name),
                    'full_path': str(item)
                })
        
        # 排序：按名称排序
        all_files.sort(key=lambda x: x['name'])
        
        # 分页
        total_count = len(all_files)
        start_idx = (page - 1) * page_size
        end_idx = start_idx + page_size
        paginated_files = all_files[start_idx:end_idx]
        
        return paginated_files, total_count
        
    except Exception as e:
        print(f"读取目录 {directory} 错误: {e}")
        return [], 0

def safe_relative_path(file_path, base_dir):
    """安全地获取相对路径"""
    try:
        return str(Path(file_path).relative_to(base_dir))
    except ValueError:
        # 如果不在基础目录内，返回None
        return None

def resolve_media_path(file_path):
    """解码URL编码并做安全检查，返回媒体文件的绝对Path（非法时返回None）"""
    import urllib.parse
    file_path = urllib.parse.unquote(file_path)
    file_path = file_path.replace('\n', '').replace('\r', '')

    abs_path = Path(BASE_DIR) / file_path
    base_path = Path(BASE_DIR).resolve()
    abs_path_resolved = abs_path.resolve()

    if not str(abs_path_resolved).startswith(str(base_path)):
        print(f"安全警告: 尝试访问基础目录外的文件: {abs_path_resolved}")
        return None
    return abs_path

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

@app.route('/')
def index():
    print("访问主页面")
    return render_template('index.html')

@app.route('/api/directories')
def api_directories():
    """获取目录树 - 支持多级目录"""
    try:
        directories = get_directory_structure(BASE_DIR)
        return jsonify({'success': True, 'data': directories})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/directories_list')
def api_directories_list():
    """获取所有目录的扁平列表（用于移动文件） - 支持多级目录"""
    try:
        directories = get_all_directories(OUTPIUT_DIR)
        return jsonify({'success': True, 'data': directories})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/files')
def api_files():
    """获取文件列表（支持图片和视频） - 支持多级目录"""
    try:
        directory = request.args.get('directory', '')
        page = int(request.args.get('page', 1))
        page_size = int(request.args.get('page_size', 16))
        
        files, total_count = get_files_in_directory(directory, page, page_size)
        
        pagination = {
            'page': page,
            'page_size': page_size,
            'total_count': total_count,
            'total_pages': (total_count + page_size - 1) // page_size
        }
        
        return jsonify({
            'success': True, 
            'data': files, 
            'pagination': pagination,
            'current_directory': directory
        })
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/file/<path:file_path>')
def api_file(file_path):
    """获取文件内容（用于预览和播放） - 支持多级目录"""
    try:
        if not file_path:
            return jsonify({'success': False, 'error': 'No path provided'})
        
        # 解码URL编码的路径
        import urllib.parse
        file_path = urllib.parse.unquote(file_path)
        
        # 清理路径中的非法字符和换行符
        file_path = file_path.replace('\n', '').replace('\r', '')
        
        # 构建完整路径
        abs_path = Path(BASE_DIR) / file_path
        
        # 安全检查：确保文件路径在基础目录内
        base_path = Path(BASE_DIR).resolve()
        abs_path_resolved = abs_path.resolve()
        
        if not str(abs_path_resolved).startswith(str(base_path)):
            print(f"安全警告: 尝试访问基础目录外的文件: {abs_path_resolved}")
            return jsonify({'success': False, 'error': 'Access denied'})
        
        if not abs_path.exists():
            print(f"文件不存在: {abs_path}")
            # 列出目录内容帮助调试
            parent_dir = abs_path.parent
            if parent_dir.exists():
                print(f"目录内容: {list(parent_dir.iterdir())}")
            return jsonify({'success': False, 'error': 'File not found'})
        
        return send_file(str(abs_path))

    except Exception as e:
        print(f"文件访问错误: {e}")
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/video_stream/<path:file_path>')
def api_video_stream(file_path):
    """视频播放专用接口：把浏览器不支持的编码转码为 H.264 MP4 后返回

    浏览器 <video> 只能解 H.264/VP8/VP9/AV1，而本目录的源文件多为
    MPEG-4 Part 2、AVI 容器或带 PCM A-law 音频，直接送原始文件无法播放。
    转码结果按「源文件路径+修改时间」缓存到 VIDEO_CACHE_DIR，
    二次播放直接走缓存；已符合 H.264+yuv420p 的视频只重编码音频，视频流复制。
    缓存文件通过 send_file 返回，自带 Range 支持，进度条可以拖动。
    """
    abs_path = resolve_media_path(file_path)
    if abs_path is None:
        return jsonify({'success': False, 'error': 'Access denied'})
    if not abs_path.exists():
        return jsonify({'success': False, 'error': 'File not found'})

    try:
        cache_key = hashlib.sha256(
            f"{abs_path}:{abs_path.stat().st_mtime_ns}".encode('utf-8')
        ).hexdigest()[:32]
        cache_file = VIDEO_CACHE_DIR / f"{abs_path.stem[:50]}_{cache_key}.mp4"

        if not cache_file.exists():
            VIDEO_CACHE_DIR.mkdir(parents=True, exist_ok=True)
            # 临时文件带上pid，避免并发请求互相同名文件
            tmp_file = cache_file.with_name(f"{cache_file.stem}.tmp{os.getpid()}.mp4")

            codec_info = probe_video_codec(abs_path)
            if codec_info and codec_info[0] == 'h264' and codec_info[1] == 'yuv420p':
                video_args = ['-c:v', 'copy']
            else:
                video_args = ['-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
                              '-pix_fmt', 'yuv420p']

            cmd = [
                'ffmpeg', '-y', '-v', 'error', '-i', str(abs_path),
                '-map', '0:v:0', '-map', '0:a:0?',
                *video_args,
                '-c:a', 'aac', '-b:a', '64k',
                '-avoid_negative_ts', 'make_zero',
                '-movflags', '+faststart',
                '-f', 'mp4', str(tmp_file),
            ]

            print(f"开始转码: {abs_path} -> {cache_file.name}")
            result = subprocess.run(cmd, capture_output=True, text=True, timeout=600)

            if result.returncode != 0 or not tmp_file.exists():
                err = result.stderr.strip()[-300:] if result.stderr else '未知错误'
                print(f"转码失败 {abs_path}: {err}")
                if tmp_file.exists():
                    tmp_file.unlink()
                return jsonify({'success': False, 'error': f'转码失败: {err}'})

            tmp_file.replace(cache_file)
            print(f"转码完成: {abs_path}")

        response = send_file(str(cache_file), mimetype='video/mp4')
        response.headers['Cache-Control'] = 'public, max-age=86400'
        return response

    except subprocess.TimeoutExpired:
        print(f"转码超时: {abs_path}")
        return jsonify({'success': False, 'error': '转码超时（文件过大）'})
    except Exception as e:
        print(f"视频转码错误: {e}")
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/move_files', methods=['POST'])
def api_move_files():
    """移动文件到新目录 - 支持多级目录"""
    try:
        data = request.get_json()
        source_files = data.get('source_files', [])
        target_directory = data.get('target_directory', '')
        print(f"请求移动文件: {source_files} 到目录: {target_directory}")
        if not source_files:
            return jsonify({'success': False, 'error': 'No files selected'})
        
        target_path = Path(BASE_DIR) / target_directory if target_directory else Path(BASE_DIR)
        target_path.mkdir(parents=True, exist_ok=True)
        
        moved_files = []
        failed_files = []
        
        for source_file in source_files:
            try:
                source_path = Path(BASE_DIR) / source_file
                if not source_path.exists():
                    failed_files.append(source_file)
                    continue
                
                target_file = target_path / source_path.name
                
                # 如果目标文件已存在，添加序号
                counter = 1
                original_target = target_file
                while target_file.exists():
                    stem = original_target.stem
                    suffix = original_target.suffix
                    target_file = original_target.parent / f"{stem}_{counter}{suffix}"
                    counter += 1
                
                shutil.move(str(source_path), str(target_file))
                rel_path = str(target_file.relative_to(BASE_DIR))
                moved_files.append(rel_path)
            except Exception as e:
                print(f"Error moving {source_file}: {e}")
                failed_files.append(source_file)
        
        message = f'成功移动 {len(moved_files)} 个文件'
        if failed_files:
            message += f', {len(failed_files)} 个文件移动失败'
        
        return jsonify({
            'success': True, 
            'moved_files': moved_files,
            'failed_files': failed_files,
            'message': message
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/create_directory', methods=['POST'])
def api_create_directory():
    """创建新目录 - 支持多级目录"""
    try:
        data = request.get_json()
        parent_directory = data.get('parent_directory', '')
        directory_name = data.get('directory_name', '')
        
        if not directory_name:
            return jsonify({'success': False, 'error': '目录名不能为空'})
        
        # 清理目录名中的非法字符
        directory_name = "".join(c for c in directory_name if c not in r'<>:"/\|?*')
        
        parent_path = Path(BASE_DIR) / parent_directory if parent_directory else Path(BASE_DIR)
        new_directory = parent_path / directory_name
        
        if new_directory.exists():
            return jsonify({'success': False, 'error': '目录已存在'})
        
        new_directory.mkdir(parents=True)
        
        return jsonify({
            'success': True, 
            'message': '目录创建成功',
            'path': str(new_directory.relative_to(BASE_DIR))
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/delete_directory', methods=['POST'])
def api_delete_directory():
    """删除目录 - 支持多级目录"""
    try:
        data = request.get_json()
        directory_path = data.get('directory_path', '')
        
        if not directory_path:
            return jsonify({'success': False, 'error': '目录路径不能为空'})
        
        target_path = Path(BASE_DIR) / directory_path
        
        # 安全检查
        abs_path = target_path.resolve()
        base_path = Path(BASE_DIR).resolve()
        
        if not str(abs_path).startswith(str(base_path)) or abs_path == base_path:
            return jsonify({'success': False, 'error': '不允许删除该目录'})
        
        if not target_path.exists() or not target_path.is_dir():
            return jsonify({'success': False, 'error': '目录不存在'})
        
        # 检查目录是否为空（可选）
        has_files = any(target_path.iterdir())
        if has_files:
            return jsonify({'success': False, 'error': '目录非空，请先删除目录内文件'})
        
        shutil.rmtree(target_path)
        
        return jsonify({
            'success': True, 
            'message': '目录删除成功'
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/breadcrumb/<path:directory_path>')
def api_breadcrumb(directory_path):
    """获取面包屑导航 - 支持多级目录"""
    try:
        breadcrumbs = [{'name': '根目录', 'path': ''}]
        
        if directory_path:
            parts = directory_path.split(os.sep)
            current_path = ''
            for part in parts:
                if part:  # 跳过空部分
                    current_path = os.path.join(current_path, part) if current_path else part
                    breadcrumbs.append({
                        'name': part,
                        'path': current_path
                    })
        
        return jsonify({'success': True, 'data': breadcrumbs})
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/video_preview/<path:file_path>')
def api_video_preview(file_path):
    """生成视频预览图 - 支持多级目录"""
    try:
        if not file_path:
            return jsonify({'success': False, 'error': 'No path provided'})
        
        # 解码URL编码的路径
        import urllib.parse
        file_path = urllib.parse.unquote(file_path)
        
        # 清理路径中的非法字符和换行符
        file_path = file_path.replace('\n', '').replace('\r', '')
        
        # 构建完整路径
        abs_path = Path(BASE_DIR) / file_path
        
        # 安全检查：确保文件路径在基础目录内
        base_path = Path(BASE_DIR).resolve()
        abs_path_resolved = abs_path.resolve()
        
        if not str(abs_path_resolved).startswith(str(base_path)):
            return jsonify({'success': False, 'error': 'Access denied'})
        
        if not abs_path.exists():
            return jsonify({'success': False, 'error': 'File not found'})
        
        # 使用OpenCV读取视频并获取第一帧
        cap = cv2.VideoCapture(str(abs_path))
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
        
        # 返回base64编码的图片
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

# 如果没有安装OpenCV，提供一个备用的视频信息接口
@app.route('/api/video_info/<path:file_path>')
def api_video_info(file_path):
    """获取视频基本信息"""
    try:
        # 路径处理同上
        import urllib.parse
        file_path = urllib.parse.unquote(file_path)
        file_path = file_path.replace('\n', '').replace('\r', '')
        abs_path = Path(BASE_DIR) / file_path
        
        # 安全检查
        base_path = Path(BASE_DIR).resolve()
        abs_path_resolved = abs_path.resolve()
        if not str(abs_path_resolved).startswith(str(base_path)):
            return jsonify({'success': False, 'error': 'Access denied'})
        
        if not abs_path.exists():
            return jsonify({'success': False, 'error': 'File not found'})
        
        # 获取文件大小和修改时间等基本信息
        stat = abs_path.stat()
        return jsonify({
            'success': True,
            'size': stat.st_size,
            'modified': stat.st_mtime,
            'duration': 0  # 如果需要时长信息，可以在这里添加
        })
        
    except Exception as e:
        return jsonify({'success': False, 'error': str(e)})

@app.route('/api/download_files', methods=['POST'])
def api_download_files():
    """下载文件 - 支持单文件和多文件打包下载"""
    try:
        data = request.get_json()
        file_paths = data.get('file_paths', [])
        
        if not file_paths:
            return jsonify({'success': False, 'error': '没有选择文件'})
        
        # 如果是单个文件，直接返回文件
        if len(file_paths) == 1:
            file_path = file_paths[0]
            # 清理路径
            file_path = file_path.replace('\n', '').replace('\r', '')
            
            # 构建完整路径
            abs_path = Path(BASE_DIR) / file_path
            
            # 安全检查
            base_path = Path(BASE_DIR).resolve()
            abs_path_resolved = abs_path.resolve()
            
            if not str(abs_path_resolved).startswith(str(base_path)):
                return jsonify({'success': False, 'error': '访问被拒绝'})
            
            if not abs_path.exists():
                return jsonify({'success': False, 'error': '文件不存在'})
            
            # 直接发送文件
            return send_file(str(abs_path), as_attachment=True, download_name=abs_path.name)
        
        # 如果是多个文件，创建ZIP压缩包
        else:
            import zipfile
            import tempfile
            import io
            
            # 创建内存中的ZIP文件
            memory_file = io.BytesIO()
            with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
                for file_path in file_paths:
                    try:
                        # 清理路径
                        clean_path = file_path.replace('\n', '').replace('\r', '')
                        
                        # 构建完整路径
                        abs_path = Path(BASE_DIR) / clean_path
                        
                        # 安全检查
                        base_path = Path(BASE_DIR).resolve()
                        abs_path_resolved = abs_path.resolve()
                        
                        if not str(abs_path_resolved).startswith(str(base_path)):
                            continue
                        
                        if not abs_path.exists():
                            continue
                        
                        # 将文件添加到ZIP
                        # 使用原始文件名，但确保路径唯一性
                        arcname = os.path.basename(clean_path)
                        # 如果文件名重复，添加前缀
                        if arcname in zf.namelist():
                            name_parts = os.path.splitext(arcname)
                            counter = 1
                            while arcname in zf.namelist():
                                arcname = f"{name_parts[0]}_{counter}{name_parts[1]}"
                                counter += 1
                        
                        zf.write(str(abs_path), arcname=arcname)
                    except Exception as e:
                        print(f"添加文件到ZIP时出错 {file_path}: {e}")
                        continue
            
            memory_file.seek(0)
            
            # 创建下载文件名
            import datetime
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


# 添加批量下载接口（URL参数方式）
@app.route('/api/download', methods=['GET'])
def api_download():
    """通过URL参数下载文件"""
    try:
        file_paths = request.args.getlist('file')
        
        if not file_paths:
            return jsonify({'success': False, 'error': '没有选择文件'})
        
        # 如果是单个文件，直接返回文件
        if len(file_paths) == 1:
            file_path = file_paths[0]
            # 解码URL编码
            import urllib.parse
            file_path = urllib.parse.unquote(file_path)
            file_path = file_path.replace('\n', '').replace('\r', '')
            
            # 构建完整路径
            abs_path = Path(BASE_DIR) / file_path
            
            # 安全检查
            base_path = Path(BASE_DIR).resolve()
            abs_path_resolved = abs_path.resolve()
            
            if not str(abs_path_resolved).startswith(str(base_path)):
                return jsonify({'success': False, 'error': '访问被拒绝'})
            
            if not abs_path.exists():
                return jsonify({'success': False, 'error': '文件不存在'})
            
            return send_file(str(abs_path), as_attachment=True, download_name=abs_path.name)
        
        # 多个文件，创建ZIP（同上）
        else:
            import zipfile
            import tempfile
            import io
            
            memory_file = io.BytesIO()
            with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
                for file_path in file_paths:
                    try:
                        import urllib.parse
                        clean_path = urllib.parse.unquote(file_path)
                        clean_path = clean_path.replace('\n', '').replace('\r', '')
                        
                        abs_path = Path(BASE_DIR) / clean_path
                        base_path = Path(BASE_DIR).resolve()
                        abs_path_resolved = abs_path.resolve()
                        
                        if not str(abs_path_resolved).startswith(str(base_path)):
                            continue
                        
                        if not abs_path.exists():
                            continue
                        
                        arcname = os.path.basename(clean_path)
                        if arcname in zf.namelist():
                            name_parts = os.path.splitext(arcname)
                            counter = 1
                            while arcname in zf.namelist():
                                arcname = f"{name_parts[0]}_{counter}{name_parts[1]}"
                                counter += 1
                        
                        zf.write(str(abs_path), arcname=arcname)
                    except Exception as e:
                        print(f"添加文件到ZIP时出错 {file_path}: {e}")
                        continue
            
            memory_file.seek(0)
            
            import datetime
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
    # 确保基础目录存在
    Path(BASE_DIR).mkdir(parents=True, exist_ok=True)
    
    print(f"媒体文件管理系统已启动")
    print(f"访问地址: http://localhost:5000")
    print(f"媒体文件目录: {BASE_DIR}")
    print(f"媒体输出文件目录: {OUTPIUT_DIR}")
    print(f"支持多级目录浏览和管理")
    
    app.run(debug=True, host='0.0.0.0', port=5090)