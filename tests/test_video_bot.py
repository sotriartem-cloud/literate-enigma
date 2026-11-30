from __future__ import annotations

import asyncio
import datetime as dt
from pathlib import Path
from typing import Any

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import (
    DeleteMessage,
    EditMessageText,
    SendChatAction,
    SendMessage,
    SendVideo,
    TelegramMethod,
)
from aiogram.types import Chat, Message, Update, User
from PIL import Image

from video_bot.config import VideoSettingsStore, VideoUserSettings
from video_bot.handlers import create_video_router
from video_bot.llm_client import resolve_provider
from video_bot.montage import execute_auto_montage, parse_montage_prompt_rules
from video_bot.renderer import create_code_video
from video_bot.templates import build_offline_video_spec, detect_visual_archetype
from video_bot.tts import probe_media_duration


@pytest.fixture(autouse=True)
def _offline_test_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DISABLE_FREE_CLOUD_AI", "1")


def test_claude_knowledge_archetypes_and_routing() -> None:
    assert detect_visual_archetype("Объясни теорему Пифагора") == "math"
    assert detect_visual_archetype("Как устроена нейросеть и механизм внимания Claude") == "ai_net"
    assert detect_visual_archetype("Напиши алгоритм сортировки на Python") == "code"
    assert detect_visual_archetype("График роста биткоина и инвестиций") == "chart"
    assert detect_visual_archetype("Гравитация и орбиты планет солнечной системы") == "orbit"

    spec = build_offline_video_spec("Как работает нейросеть", style_key="claude_dark")
    assert "window.ClaudeKit" in spec.html_code
    assert "drawNeuralNet" in spec.html_code

    prov, _, model = resolve_provider("sk-or-v1-test123456")
    assert prov == "openrouter"
    assert "claude" in model


def test_parse_montage_prompt_rules() -> None:
    plan = parse_montage_prompt_rules(
        'Сделай динамичный монтаж под Reels 9:16, ускорь в 1.4 раза, чб нуар, вспышки и заголовок: «Ночная Москва»'
    )
    assert plan.aspect == "9:16"
    assert plan.speed == pytest.approx(1.4)
    assert plan.color_grade == "bw"
    assert plan.transition == "fadewhite"
    assert plan.title_banner == "Ночная Москва"


@pytest.mark.asyncio
async def test_create_code_video_mp4_end_to_end(tmp_path: Path) -> None:
    cfg = VideoUserSettings(
        style="cyber_neon",
        voice="none",
        aspect="9:16",
        quality="720p",
        fps=15,
        duration_sec=5,
        subtitles=True,
        ambient_music=True,
    )
    res = await create_code_video(
        prompt="Как работает теорема Пифагора. Квадрат гипотенузы равен сумме квадратов катетов.",
        settings=cfg,
        output_dir=tmp_path / "code_vid",
    )
    assert res.mp4_path.exists()
    assert res.mp4_path.stat().st_size > 15_000
    assert "renderFrame" in res.html_code
    dur = probe_media_duration(res.mp4_path)
    assert 4.0 <= dur <= 6.5


@pytest.mark.asyncio
async def test_execute_auto_montage_end_to_end(tmp_path: Path) -> None:
    # Сначала создаём 2 коротких видеоролика и 1 фото разных пропорций
    clip1_res = await create_code_video(
        prompt="Первый клип",
        settings=VideoUserSettings(
            style="claude_dark",
            voice="none",
            aspect="16:9",
            fps=15,
            duration_sec=4,
            ambient_music=False,
        ),
        output_dir=tmp_path / "c1",
    )
    clip2_res = await create_code_video(
        prompt="Второй клип",
        settings=VideoUserSettings(
            style="reels_pop",
            voice="none",
            aspect="9:16",
            fps=15,
            duration_sec=4,
            ambient_music=True,
        ),
        output_dir=tmp_path / "c2",
    )
    photo_path = tmp_path / "photo.jpg"
    Image.new("RGB", (800, 600), (40, 120, 210)).save(photo_path, "JPEG")

    montage_res = await execute_auto_montage(
        input_files=[clip1_res.mp4_path, clip2_res.mp4_path, photo_path],
        prompt='Склей под Reels 9:16 с плавными переходами, киношный цвет и титр: «Мой влог»',
        settings=VideoUserSettings(voice="none", ambient_music=True),
        work_dir=tmp_path / "montage_work",
    )
    assert montage_res.mp4_path.exists()
    assert montage_res.mp4_path.stat().st_size > 20_000
    assert montage_res.width == 720
    assert montage_res.height == 1280
    assert probe_media_duration(montage_res.mp4_path) >= 5.0


class VideoMockSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []
        self._msg_seq = 100

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,
    ) -> Any:
        self.calls.append(method)
        if isinstance(method, (SendMessage, SendVideo)):
            self._msg_seq += 1
            return {
                "message_id": self._msg_seq,
                "date": int(dt.datetime.now(dt.timezone.utc).timestamp()),
                "chat": {"id": int(method.chat_id), "type": "private"},
            }
        if isinstance(method, (EditMessageText, DeleteMessage, SendChatAction)):
            return True
        return True

    async def stream_content(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        yield b""

    async def close(self) -> None:
        pass


@pytest.mark.asyncio
async def test_telegram_video_bot_prompt_to_mp4(tmp_path: Path) -> None:
    session = VideoMockSession()
    bot = Bot(token="123456789:TEST_VIDEO_BOT_TOKEN_ABCDEFGHIJKLMN", session=session)
    dp = Dispatcher()
    store = VideoSettingsStore(tmp_path / "vstore.json")
    store.update(77, voice="none", fps=12, duration_sec=4)
    dp.include_router(create_video_router(bot, settings_store=store))

    user = User(id=77, is_bot=False, first_name="Артём")
    chat = Chat(id=77, type="private")

    upd = Update(
        update_id=1,
        message=Message(
            message_id=1,
            date=dt.datetime.now(dt.timezone.utc),
            chat=chat,
            from_user=user,
            text="Сделай видео про нейросети будущего",
        ),
    )
    await dp.feed_update(bot, upd)

    # Ждём завершения фоновой задачи рендера
    for _ in range(40):
        if any(isinstance(c, SendVideo) for c in session.calls):
            break
        await asyncio.sleep(0.25)

    vid_calls = [c for c in session.calls if isinstance(c, SendVideo)]
    assert len(vid_calls) == 1
    assert vid_calls[0].width == 720
    assert vid_calls[0].height == 1280
