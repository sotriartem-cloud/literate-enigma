#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Не найден python3. Установите Python 3 с https://www.python.org/downloads/"
  read -r -p "Нажмите Enter для выхода..."
  exit 1
fi

python3 start_video_bot.py
