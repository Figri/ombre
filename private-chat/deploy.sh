#!/bin/bash
# ============================================================
# 私人聊天应用 - 一键部署脚本
# 在阿里云服务器上执行：bash deploy.sh
# ============================================================

set -e

APP_DIR="$HOME/private-chat"
PORT=18002

echo "=========================================="
echo "  私人聊天应用部署"
echo "=========================================="

# 1. 进入目录
if [ ! -d "$APP_DIR" ]; then
    mkdir -p "$APP_DIR"
fi
cd "$APP_DIR"

# 2. 安装依赖
echo "[1/5] 安装 Python 依赖..."
pip3 install flask requests 2>/dev/null || pip install flask requests

# 3. 检查 .env 文件
echo "[2/5] 检查配置文件..."
if [ ! -f .env ]; then
    echo ""
    echo "⚠️  未找到 .env 文件！"
    echo "请先创建 .env 文件，填入以下内容："
    echo ""
    echo "  OMBRE_BRAIN_URL=http://127.0.0.1:18001"
    echo "  OMBRE_DASHBOARD_PASSWORD=你的Dashboard密码"
    echo "  DEEPSEEK_API_KEY=你的DeepSeek密钥"
    echo "  OMBRE_MCP_TOKEN=你的MCP令牌（可选）"
    echo ""
    echo "创建命令："
    echo "  cat > $APP_DIR/.env << 'EOF'"
    echo "  OMBRE_BRAIN_URL=http://127.0.0.1:18001"
    echo "  OMBRE_DASHBOARD_PASSWORD=你的密码"
    echo "  DEEPSEEK_API_KEY=你的密钥"
    echo "  OMBRE_MCP_TOKEN="
    echo "  EOF"
    echo ""
    echo "创建好 .env 后重新运行此脚本。"
    exit 1
fi

# 4. 加载环境变量
echo "[3/5] 加载配置..."
export $(grep -v '^#' .env | xargs)

# 5. 停止旧进程
echo "[4/5] 停止旧进程..."
pkill -f "python3 app.py" 2>/dev/null || true
sleep 1

# 6. 启动应用
echo "[5/5] 启动应用..."
nohup python3 app.py > chat.log 2>&1 &
sleep 2

# 检查是否启动成功
if curl -s http://127.0.0.1:$PORT/ > /dev/null 2>&1; then
    echo ""
    echo "=========================================="
    echo "  ✅ 部署成功！"
    echo "=========================================="
    echo ""
    echo "  本地访问: http://127.0.0.1:$PORT"
    echo ""
    echo "  手机访问: 需要开 Cloudflare 隧道"
    echo "  隧道命令:"
    echo "    docker run -d --network host --name chat-tunnel \\"
    echo "      cloudflare/cloudflared:latest tunnel --no-autoupdate \\"
    echo "      run --url http://127.0.0.1:$PORT"
    echo ""
    echo "  查看隧道地址:"
    echo "    docker logs chat-tunnel 2>&1 | grep -o 'https://[a-z-]*\.trycloudflare\.com' | head -1"
    echo ""
    echo "  查看日志: tail -f $APP_DIR/chat.log"
    echo "  停止应用: pkill -f 'python3 app.py'"
    echo "=========================================="
else
    echo ""
    echo "❌ 启动失败，请查看日志："
    echo "  cat $APP_DIR/chat.log"
    exit 1
fi
