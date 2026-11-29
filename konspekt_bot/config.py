from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()

_TOKEN_RE = re.compile(r"^\d{6,15}:[A-Za-z0-9_-]{20,}$")


@dataclass
class FormatSettings:
    """Параметры оформления Word-документа под стандартный конспект / ГОСТ."""

    font_name: str = "Times New Roman"
    font_size_pt: int = 14
    line_spacing: float = 1.5
    first_line_indent_cm: float = 1.25
    justify: bool = True
    page_numbers: bool = False
    auto_title: bool = True
    margin_left_mm: int = 30
    margin_right_mm: int = 15
    margin_top_mm: int = 20
    margin_bottom_mm: int = 20


class UserSettingsStore:
    """Хранилище индивидуальных настроек пользователей (в памяти + опционально JSON)."""

    def __init__(self, storage_path: Path | None = None) -> None:
        self._storage_path = storage_path
        self._data: dict[int, FormatSettings] = {}
        if self._storage_path and self._storage_path.exists():
            self._load()

    def get(self, user_id: int) -> FormatSettings:
        if user_id not in self._data:
            self._data[user_id] = FormatSettings()
        return self._data[user_id]

    def update(self, user_id: int, **kwargs: object) -> FormatSettings:
        settings = self.get(user_id)
        for key, value in kwargs.items():
            if hasattr(settings, key):
                setattr(settings, key, value)
        self._save()
        return settings

    def reset(self, user_id: int) -> FormatSettings:
        self._data[user_id] = FormatSettings()
        self._save()
        return self._data[user_id]

    def _load(self) -> None:
        if not self._storage_path:
            return
        try:
            raw = json.loads(self._storage_path.read_text(encoding="utf-8"))
            for uid_str, values in raw.items():
                allowed = {
                    k: v
                    for k, v in values.items()
                    if k in FormatSettings.__dataclass_fields__
                }
                self._data[int(uid_str)] = FormatSettings(**allowed)
        except Exception:
            self._data = {}

    def _save(self) -> None:
        if not self._storage_path:
            return
        try:
            payload = {str(uid): asdict(cfg) for uid, cfg in self._data.items()}
            self._storage_path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass


def normalize_bot_token(raw: str) -> str:
    """Очищает скопированный токен от пробелов, кавычек и случайного экранирования '\\_'."""
    cleaned = raw.strip().strip("\"'`")
    if cleaned.upper().startswith("BOT_TOKEN="):
        cleaned = cleaned.split("=", 1)[1].strip().strip("\"'`")
    cleaned = cleaned.replace("\\_", "_")
    return cleaned


def get_bot_token(env_path: Path = Path(".env")) -> str:
    token = normalize_bot_token(os.getenv("BOT_TOKEN", ""))
    if token and token != "ВАШ_ТОКЕН_ОТ_BOTFATHER" and _TOKEN_RE.match(token):
        return token

    # Если запуск интерактивный (например, через двойной клик по START_WINDOWS.bat),
    # сами попросим вставить токен и сохраним его в локальный .env
    if sys.stdin is not None and sys.stdin.isatty():
        print("\n============================================================")
        print("  ПЕРВЫЙ ЗАПУСК ТЕЛЕГРАМ-БОТА «КОНСПЕКТ WORD»")
        print("============================================================")
        print("Откройте @BotFather в Telegram, скопируйте токен бота")
        print("(строка вида 1234567890:AAH...) и вставьте его ниже.\n")
        while True:
            entered = normalize_bot_token(input("Вставьте токен бота и нажмите Enter: "))
            if _TOKEN_RE.match(entered):
                env_path.write_text(f"BOT_TOKEN={entered}\n", encoding="utf-8")
                os.environ["BOT_TOKEN"] = entered
                print("Токен сохранён в файл .env!\n")
                return entered
            print("Похоже, токен скопирован не полностью. Пример формата: 123456789:AAH...\n")

    raise RuntimeError(
        "Не задан корректный BOT_TOKEN!\n"
        "1. Откройте @BotFather в Telegram и скопируйте токен бота.\n"
        "2. Укажите переменную окружения BOT_TOKEN (или запустите START_WINDOWS.bat)."
    )
