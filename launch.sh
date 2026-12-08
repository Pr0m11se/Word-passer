#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
cd "$APP_DIR"

PORT="${WORDPASSER_PORT:-8787}"
URL="http://127.0.0.1:${PORT}/"

if ! command -v python3 >/dev/null 2>&1; then
  if command -v notify-send >/dev/null 2>&1; then
    notify-send -u critical "Word-passer" "没有找到 python3，无法启动本地服务。"
  fi
  exit 1
fi

health() {
  command -v curl >/dev/null 2>&1 \
    && curl -fsS --max-time 1 "${URL}api/health" >/dev/null 2>&1
}

open_app() {
  if [ "${WORDPASSER_NO_BROWSER:-0}" = "1" ]; then
    return 0
  fi
  if command -v xdg-open >/dev/null 2>&1; then
    xdg-open "$URL" >/dev/null 2>&1 || true
  fi
}

if health; then
  open_app
  exit 0
fi

if [ ! -f "$APP_DIR/server.py" ]; then
  exit 1
fi

mkdir -p "$APP_DIR/.cache"

if command -v setsid >/dev/null 2>&1; then
  nohup setsid python3 "$APP_DIR/server.py" --host 127.0.0.1 --port "$PORT" \
    >> "$APP_DIR/.cache/launcher.log" 2>&1 < /dev/null &
else
  nohup python3 "$APP_DIR/server.py" --host 127.0.0.1 --port "$PORT" \
    >> "$APP_DIR/.cache/launcher.log" 2>&1 < /dev/null &
fi
SERVER_PID=$!

for _ in {1..40}; do
  if health; then
    open_app
    exit 0
  fi
  if ! kill -0 "$SERVER_PID" 2>/dev/null; then
    break
  fi
  sleep 0.1
done

if command -v notify-send >/dev/null 2>&1; then
  notify-send -u critical "Word-passer" "本地服务启动失败，请检查 .cache/launcher.log。"
fi
exit 1
