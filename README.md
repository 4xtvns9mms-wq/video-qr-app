# 视频二维码分享平台

## 功能

- 📹 **上传视频** — 支持 MP4 / MOV / AVI / WebM，最大 500MB
- 📱 **生成二维码** — 一键生成，用微信扫码即看
- 🎬 **微信内播放** — 扫码后在微信内置浏览器直接播放，无需下载
- 👤 **微信扫码登录** — 可选，支持微信扫码身份识别
- 📋 **视频管理** — 查看历史视频，一键复制链接

## 快速启动

```bash
cd video-qr-app
pip install -r requirements.txt
python app.py
```

然后打开 http://localhost:8000

## 部署公网

部署到服务器后，设置环境变量：

```bash
export BASE_URL="https://你的域名.com"
python app.py
```

二维码会生成指向该地址的链接，客户扫码即可访问。

## 微信扫码登录（可选）

如果需要微信身份识别，需要申请微信开放平台账号：

1. 前往 [微信开放平台](https://open.weixin.qq.com)
2. 申请网站应用，获取 AppID 和 AppSecret
3. 在服务器上配置环境变量：
   - `WECHAT_APP_ID`
   - `WECHAT_APP_SECRET`

## 技术栈

- **后端**: FastAPI + Python
- **前端**: 原生 HTML/CSS/JS（无需构建）
- **二维码**: qrcode[pil]
- **视频流**: HTTP Range 支持，大视频不卡

## 目录结构

```
video-qr-app/
├── app.py          # 主程序
├── requirements.txt
├── start.sh        # 启动脚本
├── uploads/        # 视频存放目录（自动创建）
└── README.md
```
