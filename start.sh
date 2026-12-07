#!/usr/bin/env bash
set -euo pipefail

cd "$(dirname "$0")"

PORT="${1:-8787}"
HOST="${2:-127.0.0.1}"
URL="http://127.0.0.1:${PORT}/"

if ! command -v python3 >/dev/null 2>&1; then
  echo "没有找到 python3，请先安装 Python 3。" >&2
  exit 1
fi

if [ ! -f "./server.py" ]; then
  echo "没有找到 server.py，请在应用目录中运行。" >&2
  exit 1
fi

if command -v curl >/dev/null 2>&1 && curl -s --max-time 1 "$URL" >/dev/null 2>&1; then
  echo "端口 ${PORT} 已被占用。若那是旧的听写存档服务，请先在原终端按 Ctrl+C 停止，再用原端口重新运行 ./start.sh。" >&2
  echo "不要随意换端口：浏览器本地存档按端口区分。" >&2
  exit 1
fi

echo "听写存档：${URL}"
echo "释义服务：有道词典（本地代理缓存）"
if [ "$HOST" = "0.0.0.0" ]; then
  echo "局域网模式已开启：手机访问 http://电脑局域网IP:${PORT}/"
fi
echo "按 Ctrl+C 停止。"
python3 server.py --host "$HOST" --port "$PORT" >/dev/null 2>&1 &
SERVER_PID=$!

cleanup() {
  kill "$SERVER_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

sleep 0.5

if ! kill -0 "$SERVER_PID" 2>/dev/null; then
  echo "服务启动失败，请检查端口或 server.py。" >&2
  exit 1
fi

if command -v xdg-open >/dev/null 2>&1; then
  xdg-open "$URL" >/dev/null 2>&1 || true
else
  echo "浏览器没有自动打开，请手动访问上面的地址。"
fi

wait "$SERVER_PID"
