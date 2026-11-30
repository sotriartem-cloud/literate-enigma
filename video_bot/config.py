from __future__ import annotations

import json
import os
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

from dotenv import dotenv_values

_TOKEN_RE = re.compile(r"^\d{6,15}:[A-Za-z0-9_-]{20,}$")

STYLE_PRESETS: dict[str, dict[str, str]] = {
    "claude_dark": {
        "label": "🌌 Claude Dark",
        "bg1": "#0f172a",
        "bg2": "#1e1b4b",
        "accent": "#d97757",
        "accent2": "#38bdf8",
        "text": "#f8fafc",
        "muted": "#94a3b8",
        "card": "rgba(30, 41, 59, 0.78)",
        "desc": "Тёмный минимализм в стиле Claude Artifacts с плавной геометрией и тёплыми акцентами",
    },
    "cyber_neon": {
        "label": "⚡ Киберпанк Неон",
        "bg1": "#070312",
        "bg2": "#1a0b2e",
        "accent": "#00f5d4",
        "accent2": "#ff2a85",
        "text": "#ffffff",
        "muted": "#c4b5fd",
        "card": "rgba(24, 12, 48, 0.80)",
        "desc": "Неоновая сетка, светящиеся акценты и высокая динамика",
    },
    "manim_science": {
        "label": "📐 Наука / Manim",
        "bg1": "#081018",
        "bg2": "#0d1f2d",
        "accent": "#58c4dd",
        "accent2": "#ffff00",
        "text": "#ece6e2",
        "muted": "#9fb3c8",
        "card": "rgba(15, 32, 48, 0.82)",
        "desc": "Образовательный стиль 3Blue1Brown: формулы, векторы, схемы и графики",
    },
    "apple_light": {
        "label": "🍎 Apple Светлый",
        "bg1": "#f8fafc",
        "bg2": "#e2e8f0",
        "accent": "#2563eb",
        "accent2": "#7c3aed",
        "text": "#0f172a",
        "muted": "#475569",
        "card": "rgba(255, 255, 255, 0.88)",
        "desc": "Чистый светлый дизайн со стеклянными карточками и мягкими тенями",
    },
    "reels_pop": {
        "label": "🔥 Reels / TikTok",
        "bg1": "#180624",
        "bg2": "#3b0764",
        "accent": "#facc15",
        "accent2": "#fb7185",
        "text": "#ffffff",
        "muted": "#e9d5ff",
        "card": "rgba(46, 16, 101, 0.78)",
        "desc": "Яркая кинетическая типографика и динамичные карточки для удержания внимания",
    },
    "business_pro": {
        "label": "📊 Бизнес / Дашборд",
        "bg1": "#0b1320",
        "bg2": "#16243a",
        "accent": "#10b981",
        "accent2": "#3b82f6",
        "text": "#f1f5f9",
        "muted": "#94a3b8",
        "card": "rgba(22, 36, 58, 0.84)",
        "desc": "Строгая инфографика, анимированные шкалы, метрики и цифры",
    },
}

VOICE_PRESETS: dict[str, dict[str, str]] = {
    "dmitry": {
        "label": "🎙 Дмитрий (мужской)",
        "voice": "ru-RU-DmitryNeural",
    },
    "svetlana": {
        "label": "🎙 Светлана (женский)",
        "voice": "ru-RU-SvetlanaNeural",
    },
    "dariya": {
        "label": "🎙 Дарья (живой Reels)",
        "voice": "ru-RU-DariyaNeural",
    },
    "andrew": {
        "label": "🌍 Andrew (мульти RU/EN)",
        "voice": "en-US-AndrewMultilingualNeural",
    },
    "ava": {
        "label": "🌍 Ava (мульти RU/EN)",
        "voice": "en-US-AvaMultilingualNeural",
    },
    "none": {
        "label": "🔇 Без голоса",
        "voice": "",
    },
}

ASPECT_PRESETS: dict[str, tuple[str, int, int, int, int]] = {
    # key -> (label, w_720, h_720, w_1080, h_1080)
    "9:16": ("📱 9:16 (Reels / Shorts)", 720, 1280, 1080, 1920),
    "16:9": ("🖥 16:9 (YouTube / ПК)", 1280, 720, 1920, 1080),
    "1:1": ("🔲 1:1 (Пост в ТГ)", 720, 720, 1080, 1080),
}


@dataclass
class VideoUserSettings:
    style: str = "claude_dark"
    voice: str = "dmitry"
    speech_rate: str = "+5%"  # "-10%", "+0%", "+5%", "+15%"
    aspect: str = "9:16"
    quality: str = "720p"  # "720p" (быстро) или "1080p" (Full HD)
    fps: int = 30
    duration_sec: int = 16
    subtitles: bool = True
    ambient_music: bool = True

    def resolution(self) -> tuple[int, int]:
        _, w720, h720, w1080, h1080 = ASPECT_PRESETS.get(
            self.aspect, ASPECT_PRESETS["9:16"]
        )
        return (w1080, h1080) if self.quality == "1080p" else (w720, h720)


class VideoSettingsStore:
    def __init__(self, storage_path: Path | None = None) -> None:
        self._path = storage_path
        self._users: dict[int, VideoUserSettings] = {}
        self._api_keys: dict[int, str] = {}
        self._models: dict[int, str] = {}
        if self._path and self._path.exists():
            self._load()

    def get(self, user_id: int) -> VideoUserSettings:
        if user_id not in self._users:
            self._users[user_id] = VideoUserSettings()
        return self._users[user_id]

    def update(self, user_id: int, **kwargs: object) -> VideoUserSettings:
        cfg = self.get(user_id)
        for k, v in kwargs.items():
            if hasattr(cfg, k):
                setattr(cfg, k, v)
        self._save()
        return cfg

    def reset(self, user_id: int) -> VideoUserSettings:
        self._users[user_id] = VideoUserSettings()
        self._save()
        return self._users[user_id]

    def set_api_key(self, user_id: int, key: str, model: str = "") -> None:
        self._api_keys[user_id] = key.strip()
        if model.strip():
            self._models[user_id] = model.strip()
        self._save()

    def get_api_key(self, user_id: int) -> str:
        return self._api_keys.get(user_id) or os.getenv("AI_API_KEY", "").strip()

    def get_model(self, user_id: int) -> str:
        return self._models.get(user_id) or os.getenv("AI_MODEL", "").strip()

    def _load(self) -> None:
        if not self._path:
            return
        try:
            raw = json.loads(self._path.read_text(encoding="utf-8"))
            for uid_s, d in raw.get("users", {}).items():
                valid = {
                    k: v
                    for k, v in d.items()
                    if k in VideoUserSettings.__dataclass_fields__
                }
                self._users[int(uid_s)] = VideoUserSettings(**valid)
            self._api_keys = {int(k): str(v) for k, v in raw.get("keys", {}).items()}
            self._models = {int(k): str(v) for k, v in raw.get("models", {}).items()}
        except Exception:
            pass

    def _save(self) -> None:
        if not self._path:
            return
        try:
            payload = {
                "users": {str(u): asdict(c) for u, c in self._users.items()},
                "keys": {str(u): k for u, k in self._api_keys.items()},
                "models": {str(u): m for u, m in self._models.items()},
            }
            self._path.write_text(
                json.dumps(payload, ensure_ascii=False, indent=2),
                encoding="utf-8",
            )
        except Exception:
            pass


def normalize_token(raw: str) -> str:
    cleaned = raw.strip().strip("\"'`")
    if "=" in cleaned and cleaned.split("=", 1)[0].strip().isupper():
        cleaned = cleaned.split("=", 1)[1].strip().strip("\"'`")
    return cleaned.replace("\\_", "_")


def load_video_env(env_file: Path = Path(".env_video")) -> tuple[str, str]:
    values = dotenv_values(env_file) if env_file.exists() else {}
    bot_token = normalize_token(
        os.getenv("VIDEO_BOT_TOKEN")
        or str(values.get("VIDEO_BOT_TOKEN") or "")
    )
    ai_key = (
        os.getenv("AI_API_KEY")
        or str(values.get("AI_API_KEY") or "")
    ).strip().strip("\"'`")
    if ai_key:
        os.environ["AI_API_KEY"] = ai_key
    if values.get("AI_MODEL") and not os.getenv("AI_MODEL"):
        os.environ["AI_MODEL"] = str(values["AI_MODEL"]).strip()
    return bot_token, ai_key


def ensure_video_bot_credentials(env_file: Path = Path(".env_video")) -> str:
    bot_token, ai_key = load_video_env(env_file)
    if bot_token and _TOKEN_RE.match(bot_token):
        return bot_token

    if sys.stdin is not None and sys.stdin.isatty():
        print("\n============================================================")
        print("  ПЕРВАЯ НАСТРОЙКА БОТА «AI ВИДЕО-СТУДИЯ & АВТОМОНТАЖ»")
        print("============================================================")
        print("1. Создайте нового бота в @BotFather (или возьмите токен готового)")
        print("   и вставьте токен ниже.\n")
        while True:
            entered = normalize_token(input("Вставьте токен Telegram-бота и нажмите Enter: "))
            if _TOKEN_RE.match(entered):
                bot_token = entered
                break
            print("Неверный формат токена. Пример: 1234567890:AAH...\n")

        print("\n------------------------------------------------------------")
        print("2. [Необязательно] API-ключ нейросети для генерации сложного")
        print("   уникального кода анимаций (OpenRouter / Google Gemini /")
        print("   Claude / DeepSeek / Groq / OpenAI).")
        print("   • Бесплатный ключ Gemini за 20 сек: https://aistudio.google.com/apikey")
        print("   • Ключ OpenRouter (есть бесплатные модели и Claude): https://openrouter.ai/keys")
        print("   👉 Можете просто нажать Enter сейчас — встроенный видео-движок,")
        print("      озвучка и автомонтаж работают СРАЗУ даже без ключа!")
        print("      (Ключ всегда можно добавить позже прямо в боте командой /key)\n")
        entered_key = input("API-ключ ИИ (или просто Enter, чтобы пропустить): ").strip().strip("\"'`")
        if entered_key:
            ai_key = entered_key
            os.environ["AI_API_KEY"] = ai_key

        lines = [f"VIDEO_BOT_TOKEN={bot_token}"]
        if ai_key:
            lines.append(f"AI_API_KEY={ai_key}")
        env_file.write_text("\n".join(lines) + "\n", encoding="utf-8")
        os.environ["VIDEO_BOT_TOKEN"] = bot_token
        print("\nНастройки сохранены в .env_video!\n")
        return bot_token

    raise RuntimeError(
        "Не задан VIDEO_BOT_TOKEN! Запустите START_VIDEO_BOT_WINDOWS.bat или укажите VIDEO_BOT_TOKEN."
    )
