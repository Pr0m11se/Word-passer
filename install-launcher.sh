#!/usr/bin/env bash
set -euo pipefail

APP_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
APP_ID="word-passer"
TARGET_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
TARGET="$TARGET_DIR/$APP_ID.desktop"

mkdir -p "$TARGET_DIR"
chmod +x "$APP_DIR/launch.sh"

cat > "$TARGET" <<EOF
[Desktop Entry]
Version=1.0
Type=Application
Name=Word-passer 听写存档
GenericName=英语单词听写
Comment=本地英语单词听写与练习存档
Exec=$APP_DIR/launch.sh
Icon=$APP_DIR/icon.svg
Terminal=false
Categories=Education;Languages;
Keywords=word;passer;dictation;english;vocabulary;听写;单词;英语;背单词;
StartupNotify=true
EOF

chmod 644 "$TARGET"
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database "$TARGET_DIR" >/dev/null 2>&1 || true
fi
printf '已安装启动项：%s\n' "$TARGET"
printf '在 Win+Space / Mod+Space 菜单里搜索 “Word-passer” 或 “听写存档”。\n'
