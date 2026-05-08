#!/bin/bash
# 视频二维码分享平台 - 启动脚本

# 自动安装依赖
pip install -q -r requirements.txt

# 设置公网地址（部署时改成你的服务器域名）
# export BASE_URL="https://your-domain.com"

echo "正在启动..."
python app.py
