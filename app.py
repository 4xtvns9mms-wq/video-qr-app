"""
视频二维码分享平台
上传视频 → 生成二维码 → 微信扫码即看
"""
import os
import uuid
import qrcode
import io
import base64
import subprocess
import threading
import time
from datetime import datetime
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, UploadFile, File, Form, HTTPException
from fastapi.responses import HTMLResponse, RedirectResponse, StreamingResponse, FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.requests import Request
from starlette.middleware.sessions import SessionMiddleware
import uvicorn

# ─── 配置 ───────────────────────────────────────────────
def _get_lan_ip():
    """自动获取本机局域网IP"""
    import socket
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("192.168.1.1", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "192.168.1.16"

LAN_IP = _get_lan_ip()
BASE_URL = os.getenv("BASE_URL", f"http://{LAN_IP}:8000")
HOST = os.getenv("HOST", "0.0.0.0")
PORT = int(os.getenv("PORT", "8000"))
UPLOAD_DIR = Path("uploads")
UPLOAD_DIR.mkdir(exist_ok=True)
SECRET_KEY = os.getenv("SECRET_KEY", "change-me-in-production-xyz789")

ALLOWED_TYPES = {"video/mp4", "video/quicktime", "video/x-msvideo", "video/webm", "video/mpeg"}
MAX_SIZE_MB = 500

app = FastAPI(title="视频二维码分享平台")
app.add_middleware(SessionMiddleware, secret_key=SECRET_KEY)

# 内存索引（生产环境建议换 Redis / SQLite）
_videos: dict[str, dict] = {}

# ─── 工具函数 ────────────────────────────────────────────

def allowed_video(content_type: str) -> bool:
    return content_type in ALLOWED_TYPES


def save_video(file: UploadFile) -> tuple[str, str]:
    """保存视频文件，自动转码为 H.264，返回 (video_id, original_name)"""
    ext = os.path.splitext(file.filename or ".mp4")[1] or ".mp4"
    vid = uuid.uuid4().hex[:10]
    video_id = f"{datetime.now().strftime('%m%d')}-{vid}"
    path = UPLOAD_DIR / f"{video_id}{ext}"
    tmp_path = UPLOAD_DIR / f"{video_id}_raw{ext}"
    size = 0
    with tmp_path.open("wb") as f:
        while chunk := file.file.read(1024 * 1024):  # 1MB chunks
            size += len(chunk)
            if size > MAX_SIZE_MB * 1024 * 1024:
                tmp_path.unlink(missing_ok=True)
                raise HTTPException(413, f"文件超过 {MAX_SIZE_MB}MB 限制")
            f.write(chunk)

    # 转码为 H.264（微信只支持 H.264，不支持 HEVC）
    def do_convert():
        out_path = str(path)
        try:
            subprocess.run(
                ["avconvert", "-s", str(tmp_path), "-p", "Preset1920x1080",
                 "-o", out_path, "--replace"],
                check=True, timeout=300,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )
        except Exception:
            # 转码失败则保留原文件
            try: tmp_path.rename(path)
            except: pass
        finally:
            tmp_path.unlink(missing_ok=True)

    # 先等转码完成再返回（保证用户立即可以播放）
    t = threading.Thread(target=do_convert)
    t.start()
    t.join(timeout=300)   # 最多等5分钟
    return video_id, file.filename or "video"


def generate_qr(data_url: str) -> str:
    """生成 QR code，返回 base64 PNG"""
    qr = qrcode.QRCode(version=1, box_size=10, border=2)
    qr.add_data(data_url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def make_video_url(video_id: str, path: str) -> str:
    return f"{BASE_URL}/watch/{video_id}"


# ─── 路由 ────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index():
    return """
<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>视频二维码分享</title>
<style>
  * { box-sizing: border-box; margin: 0; padding: 0; }
  body {
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
    background: #0f0f1a;
    color: #e0e0e0;
    min-height: 100vh;
    display: flex;
    flex-direction: column;
  }
  header {
    padding: 28px 32px 20px;
    border-bottom: 1px solid #1e1e30;
  }
  header h1 {
    font-size: 22px;
    font-weight: 600;
    color: #fff;
    letter-spacing: .5px;
  }
  header p { font-size: 13px; color: #666; margin-top: 4px; }
  main {
    flex: 1;
    max-width: 640px;
    margin: 0 auto;
    padding: 40px 24px 60px;
    width: 100%;
  }

  /* 上传区 */
  .upload-zone {
    border: 2px dashed #2a2a45;
    border-radius: 16px;
    padding: 48px 24px;
    text-align: center;
    cursor: pointer;
    transition: border-color .2s, background .2s;
    position: relative;
    margin-bottom: 24px;
  }
  .upload-zone:hover, .upload-zone.drag-over {
    border-color: #6366f1;
    background: rgba(99,102,241,.06);
  }
  .upload-zone input { display: none; }
  .upload-icon { font-size: 48px; margin-bottom: 12px; }
  .upload-zone p { font-size: 15px; color: #888; }
  .upload-zone span { color: #6366f1; }

  /* 表单 */
  .form-group { margin-bottom: 16px; }
  .form-group label {
    display: block;
    font-size: 13px;
    color: #666;
    margin-bottom: 6px;
  }
  .form-group input[type="text"] {
    width: 100%;
    padding: 10px 14px;
    border-radius: 10px;
    border: 1px solid #2a2a45;
    background: #16162a;
    color: #e0e0e0;
    font-size: 14px;
    outline: none;
    transition: border-color .2s;
  }
  .form-group input[type="text"]:focus { border-color: #6366f1; }

  /* 按钮 */
  .btn-primary {
    width: 100%;
    padding: 13px;
    background: #6366f1;
    color: #fff;
    border: none;
    border-radius: 12px;
    font-size: 15px;
    font-weight: 500;
    cursor: pointer;
    transition: background .2s, transform .1s;
  }
  .btn-primary:hover { background: #5558e3; }
  .btn-primary:active { transform: scale(.98); }
  .btn-primary:disabled { background: #333; color: #666; cursor: not-allowed; }

  /* 结果卡 */
  .result-card {
    display: none;
    background: #16162a;
    border: 1px solid #2a2a45;
    border-radius: 16px;
    padding: 28px;
    margin-top: 24px;
  }
  .result-card.show { display: block; }
  .result-title {
    font-size: 15px;
    font-weight: 600;
    color: #fff;
    margin-bottom: 20px;
    display: flex;
    align-items: center;
    gap: 8px;
  }
  .result-title .dot {
    width: 8px; height: 8px;
    background: #22c55e;
    border-radius: 50%;
    animation: pulse 2s infinite;
  }
  @keyframes pulse {
    0%, 100% { opacity: 1; }
    50% { opacity: .4; }
  }

  /* 二维码 */
  .qr-section { text-align: center; }
  .qr-section img {
    width: 200px;
    height: 200px;
    border-radius: 12px;
    border: 1px solid #2a2a45;
  }
  .qr-url {
    margin-top: 12px;
    font-size: 13px;
    color: #666;
    word-break: break-all;
  }
  .copy-btn {
    margin-top: 8px;
    background: #1e1e35;
    border: 1px solid #2a2a45;
    color: #999;
    padding: 6px 16px;
    border-radius: 8px;
    font-size: 12px;
    cursor: pointer;
    transition: all .2s;
  }
  .copy-btn:hover { background: #2a2a45; color: #e0e0e0; }

  /* 视频预览 */
  .preview-section { margin-top: 20px; }
  .preview-section h3 { font-size: 13px; color: #666; margin-bottom: 10px; }
  video {
    width: 100%;
    border-radius: 10px;
    background: #000;
  }

  /* 已有视频列表 */
  .video-list { margin-top: 40px; }
  .video-list h2 { font-size: 16px; color: #fff; margin-bottom: 14px; }
  .video-item {
    background: #16162a;
    border: 1px solid #1e1e30;
    border-radius: 12px;
    padding: 14px 16px;
    margin-bottom: 10px;
    display: flex;
    align-items: center;
    gap: 12px;
  }
  .video-item .thumb {
    width: 64px; height: 40px;
    background: #2a2a45;
    border-radius: 6px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 20px;
    flex-shrink: 0;
  }
  .video-item .info { flex: 1; min-width: 0; }
  .video-item .name {
    font-size: 13px;
    color: #e0e0e0;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
  .video-item .meta { font-size: 11px; color: #555; margin-top: 2px; }
  .video-item .qr-btn {
    background: #1e1e35;
    border: 1px solid #2a2a45;
    color: #6366f1;
    padding: 5px 12px;
    border-radius: 8px;
    font-size: 12px;
    cursor: pointer;
    flex-shrink: 0;
    white-space: nowrap;
  }
  .video-item .qr-btn:hover { background: #2a2a45; }

  .toast {
    position: fixed;
    bottom: 32px;
    left: 50%;
    transform: translateX(-50%) translateY(80px);
    background: #22c55e;
    color: #fff;
    padding: 10px 24px;
    border-radius: 100px;
    font-size: 13px;
    transition: transform .3s ease;
    z-index: 999;
  }
  .toast.show { transform: translateX(-50%) translateY(0); }

  .progress-bar-wrap {
    height: 4px;
    background: #2a2a45;
    border-radius: 2px;
    margin: 16px 0 0;
    overflow: hidden;
    display: none;
  }
  .progress-bar-wrap.show { display: block; }
  .progress-bar {
    height: 100%;
    background: #6366f1;
    width: 0%;
    transition: width .3s;
    border-radius: 2px;
  }
  .file-info {
    font-size: 12px;
    color: #666;
    margin-top: 6px;
    display: none;
  }
  .file-info.show { display: block; }
</style>
</head>
<body>
<header>
  <h1>🎬 视频二维码分享</h1>
  <p>上传视频，生成二维码，客户微信扫码即看</p>
</header>

<main>
  <!-- 上传区 -->
  <div class="upload-zone" id="dropZone" onclick="document.getElementById('fileInput').click()">
    <input type="file" id="fileInput" accept="video/*">
    <div class="upload-icon">📹</div>
    <p>拖拽或<span>点击选择</span>视频文件</p>
    <p style="font-size:12px;margin-top:6px;color:#444">支持 MP4 / MOV / AVI / WebM，最大 500MB</p>
    <div class="progress-bar-wrap" id="progressWrap">
      <div class="progress-bar" id="progressBar"></div>
    </div>
    <div class="file-info" id="fileInfo"></div>
  </div>

  <!-- 视频名称 -->
  <div class="form-group">
    <label>视频名称（选填，默认用文件名）</label>
    <input type="text" id="videoName" placeholder="例如：产品介绍视频">
  </div>

  <button class="btn-primary" id="uploadBtn" onclick="uploadVideo()" disabled>
    上传并生成二维码
  </button>

  <!-- 结果 -->
  <div class="result-card" id="resultCard">
    <div class="result-title"><span class="dot"></span>上传成功</div>
    <div class="qr-section">
      <img id="qrCode" src="" alt="二维码">
      <div class="qr-url" id="videoUrl"></div>
      <button class="copy-btn" onclick="copyUrl()">📋 复制链接</button>
    </div>
    <div class="preview-section">
      <h3>预览</h3>
      <video id="previewVideo" controls playsinline></video>
    </div>
  </div>

  <!-- 视频列表 -->
  <div class="video-list" id="videoList">
    <h2>已上传视频</h2>
    <div id="videoItems"></div>
  </div>
</main>

<div class="toast" id="toast">已复制到剪贴板</div>

<script>
let selectedFile = null;
const dropZone = document.getElementById('dropZone');
const fileInput = document.getElementById('fileInput');
const uploadBtn = document.getElementById('uploadBtn');
const videoNameInput = document.getElementById('videoName');
const resultCard = document.getElementById('resultCard');
const progressWrap = document.getElementById('progressWrap');
const progressBar = document.getElementById('progressBar');
const fileInfo = document.getElementById('fileInfo');

// 文件选择
fileInput.addEventListener('change', e => {
  if (e.target.files[0]) setFile(e.target.files[0]);
});

// 拖拽
dropZone.addEventListener('dragover', e => { e.preventDefault(); dropZone.classList.add('drag-over'); });
dropZone.addEventListener('dragleave', () => dropZone.classList.remove('drag-over'));
dropZone.addEventListener('drop', e => {
  e.preventDefault();
  dropZone.classList.remove('drag-over');
  if (e.dataTransfer.files[0]) setFile(e.dataTransfer.files[0]);
});

function setFile(file) {
  if (!file.type.startsWith('video/')) {
    showToast('请选择视频文件');
    return;
  }
  if (file.size > 500 * 1024 * 1024) {
    showToast('文件不能超过 500MB');
    return;
  }
  selectedFile = file;
  const name = file.name.replace(/\\.[^/.]+$/, '');
  if (!videoNameInput.value) videoNameInput.value = name;
  uploadBtn.disabled = false;
  fileInfo.textContent = `已选：${file.name} (${formatSize(file.size)})`;
  fileInfo.classList.add('show');
}

function formatSize(bytes) {
  if (bytes < 1024 * 1024) return (bytes/1024).toFixed(1) + ' KB';
  if (bytes < 1024 * 1024 * 1024) return (bytes/1024/1024).toFixed(1) + ' MB';
  return (bytes/1024/1024/1024).toFixed(1) + ' GB';
}

function showToast(msg) {
  const t = document.getElementById('toast');
  t.textContent = msg;
  t.classList.add('show');
  setTimeout(() => t.classList.remove('show'), 2000);
}

function uploadVideo() {
  if (!selectedFile) return;
  const formData = new FormData();
  formData.append('file', selectedFile);
  formData.append('name', videoNameInput.value || selectedFile.name);

  const xhr = new XMLHttpRequest();
  xhr.open('POST', '/api/upload');

  xhr.upload.onprogress = e => {
    if (e.lengthComputable) {
      const pct = Math.round((e.loaded / e.total) * 100);
      progressBar.style.width = pct + '%';
      progressWrap.classList.add('show');
    }
  };

  xhr.onload = () => {
    progressWrap.classList.remove('show');
    if (xhr.status === 200) {
      const data = JSON.parse(xhr.responseText);
      showResult(data);
    } else {
      showToast('上传失败: ' + xhr.statusText);
    }
  };

  xhr.onerror = () => { progressWrap.classList.remove('show'); showToast('网络错误'); };
  xhr.send(formData);
}

function showResult(data) {
  document.getElementById('qrCode').src = 'data:image/png;base64,' + data.qr_base64;
  document.getElementById('videoUrl').textContent = data.watch_url;
  document.getElementById('previewVideo').src = data.video_url;
  resultCard.classList.add('show');
  resultCard.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
  loadVideoList();
}

function copyUrl() {
  const url = document.getElementById('videoUrl').textContent;
  navigator.clipboard.writeText(url).then(() => showToast('已复制到剪贴板'));
}

// 加载已有视频
function loadVideoList() {
  fetch('/api/videos').then(r => r.json()).then(videos => {
    const el = document.getElementById('videoItems');
    if (!videos.length) { el.innerHTML = '<p style="font-size:13px;color:#444;text-align:center;padding:20px">暂无视频</p>'; return; }
    el.innerHTML = videos.map(v => `
      <div class="video-item">
        <div class="thumb">🎬</div>
        <div class="info">
          <div class="name">${escapeHtml(v.name)}</div>
          <div class="meta">${v.created} · ${v.size_human}</div>
        </div>
        <button class="qr-btn" onclick="showVideoQr('${v.id}')">二维码</button>
      </div>
    `).join('');
  });
}

function showVideoQr(id) {
  fetch('/api/video/' + id + '/qr').then(r => r.json()).then(data => {
    showResult(data);
  });
}

function escapeHtml(s) {
  return s.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');
}

loadVideoList();
</script>
</body>
</html>
"""


# ─── API ──────────────────────────────────────────────────

@app.post("/api/upload")
async def api_upload(file: UploadFile = File(...), name: str = Form("")):
    if not allowed_video(file.content_type):
        raise HTTPException(415, "不支持的视频格式，请上传 MP4 / MOV / AVI / WebM")

    video_id, orig_name = save_video(file)
    display_name = name.strip() or orig_name

    # 找到文件扩展名
    exts = {".mp4":".mp4",".mov":".mov",".avi":".avi",".webm":".webm",".mpeg":".mpeg"}
    ext = ".mp4"
    for e in exts:
        if (UPLOAD_DIR / f"{video_id}{e}").exists():
            ext = e; break

    video_path = UPLOAD_DIR / f"{video_id}{ext}"
    size_bytes = video_path.stat().st_size

    url = make_video_url(video_id, str(video_path))
    qr_b64 = generate_qr(url)

    _videos[video_id] = {
        "id": video_id,
        "name": display_name,
        "path": str(video_path),
        "url": url,
        "size_bytes": size_bytes,
        "created": datetime.now().strftime("%Y-%m-%d %H:%M"),
    }

    return {
        "video_id": video_id,
        "name": display_name,
        "watch_url": url,
        "qr_base64": qr_b64,
        "video_url": f"/video/{video_id}",
    }


@app.get("/api/videos")
async def api_videos():
    return [
        {
            "id": v["id"],
            "name": v["name"],
            "created": v["created"],
            "size_human": _format_size(v["size_bytes"]),
        }
        for v in sorted(_videos.values(), key=lambda x: x["created"], reverse=True)
    ]


@app.get("/api/video/{video_id}/qr")
async def api_video_qr(video_id: str):
    if video_id not in _videos:
        raise HTTPException(404, "视频不存在")
    v = _videos[video_id]
    return {
        "video_id": video_id,
        "name": v["name"],
        "watch_url": v["url"],
        "qr_base64": generate_qr(v["url"]),
        "video_url": f"/video/{video_id}",
    }


def _format_size(b: int) -> str:
    if b < 1024 * 1024: return f"{b/1024:.0f} KB"
    if b < 1024 * 1024 * 1024: return f"{b/1024/1024:.1f} MB"
    return f"{b/1024/1024/1024:.1f} GB"


# ─── 播放页（微信扫码打开的页面）─────────────────────────

@app.get("/watch/{video_id}", response_class=HTMLResponse)
async def watch_page(video_id: str):
    if video_id not in _videos:
        raise HTTPException(404, "视频不存在或已失效")
    v = _videos[video_id]

    return f"""
<!DOCTYPE html>
<html lang="zh">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no">
<title>{v['name']}</title>
<style>
  * {{ box-sizing: border-box; margin: 0; padding: 0; }}
  body {{
    font-family: -apple-system, BlinkMacSystemFont, "PingFang SC", "Microsoft YaHei", sans-serif;
    background: #000;
    color: #fff;
    min-height: 100vh;
    display: flex;
    flex-direction: column;
  }}
  .header {{
    padding: 16px 20px;
    background: rgba(0,0,0,0.8);
    backdrop-filter: blur(12px);
    border-bottom: 1px solid rgba(255,255,255,.08);
    position: sticky;
    top: 0;
    z-index: 10;
  }}
  .header h1 {{
    font-size: 15px;
    font-weight: 500;
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }}
  .player-wrap {{
    flex: 1;
    display: flex;
    align-items: center;
    justify-content: center;
    background: #000;
    padding: 16px;
  }}
  video {{
    width: 100%;
    max-height: 80vh;
    border-radius: 12px;
    background: #000;
  }}
  .footer {{
    padding: 14px 20px;
    background: rgba(0,0,0,0.8);
    backdrop-filter: blur(12px);
    border-top: 1px solid rgba(255,255,255,.08);
    text-align: center;
    font-size: 12px;
    color: #666;
  }}
  .footer a {{ color: #6366f1; text-decoration: none; }}
  @media (max-width: 480px) {{
    video {{ border-radius: 0; }}
    .player-wrap {{ padding: 0; }}
  }}
</style>
</head>
<body>
<div class="header">
  <h1>{v['name']}</h1>
</div>
<div class="player-wrap">
  <video
    id="player"
    src="/video/{video_id}"
    controls
    playsinline
    webkit-playsinline="true"
    x5-video-player-type="h5"
    x5-video-player-fullscreen="true"
  ></video>
</div>
<div class="footer">
  使用微信扫码打开 · 视频二维码分享平台
</div>
<script>
  // 自动播放（微信环境）
  document.getElementById('player').play().catch(() => {{}});
  // 禁止双击放大
  document.addEventListener('touchstart', e => {{
    if (e.touches.length > 1) e.preventDefault();
  }}, {{ passive: false }});
</script>
</body>
</html>
"""


# ─── 静态资源 ────────────────────────────────────────────

@app.get("/video/{video_id}")
async def serve_video(video_id: str):
    if video_id not in _videos:
        raise HTTPException(404, "视频不存在")
    path = Path(_videos[video_id]["path"])
    if not path.exists():
        raise HTTPException(404, "视频文件丢失")
    # FileResponse 原生支持 Range 请求（206），微信播放器必须
    return FileResponse(path, media_type="video/mp4")


# ─── 启动 ────────────────────────────────────────────────
if __name__ == "__main__":
    print(f"\n🚀 视频二维码分享平台")
    print(f"   本地访问: http://localhost:{PORT}")
    print(f"   外部访问: 需配置 BASE_URL 环境变量\n")
    uvicorn.run(app, host=HOST, port=PORT, reload=False)
