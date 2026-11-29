#!/usr/bin/env bash
set -e
cd "$(dirname "$0")"

if ! command -v python3 >/dev/null 2>&1; then
  echo "Не найден python3. Установите Python 3 с https://www.python.org/downloads/"
  read -r -p "Нажмите Enter для выхода..."
  exit 1
fi

if [ ! -x ".venv/bin/python" ]; then
  echo "Подготовка окружения (выполняется 1 раз)..."
  python3 -m venv .venv
fi

echo "Проверка библиотек..."
.venv/bin/pip install --quiet -r requirements.txt

.venv/bin/python bot.py
