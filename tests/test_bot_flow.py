from __future__ import annotations

import asyncio
import datetime as dt
import io
from pathlib import Path
from typing import Any

import pytest
from aiogram import Bot, Dispatcher
from aiogram.client.session.base import BaseSession
from aiogram.methods import SendChatAction, SendDocument, SendMessage, TelegramMethod
from aiogram.types import Chat, Message, Update, User
from docx import Document

from konspekt_bot.config import UserSettingsStore
from konspekt_bot.handlers import create_router


class RecordingSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list[TelegramMethod[Any]] = []

    async def make_request(
        self,
        bot: Bot,
        method: TelegramMethod[Any],
        timeout: int | None = None,
    ) -> Any:
        self.calls.append(method)
        if isinstance(method, (SendMessage, SendDocument)):
            return {
                "message_id": 999,
                "date": int(dt.datetime.now(dt.timezone.utc).timestamp()),
                "chat": {"id": int(method.chat_id), "type": "private"},
            }
        if isinstance(method, SendChatAction):
            return True
        return True

    async def stream_content(self, *args: Any, **kwargs: Any) -> Any:  # pragma: no cover
        yield b""

    async def close(self) -> None:
        pass


@pytest.mark.asyncio
async def test_telegram_bot_text_to_docx_flow(tmp_path: Path) -> None:
    session = RecordingSession()
    bot = Bot(token="123456789:TEST_TOKEN_ABCDEFGHIJKLMNOPQRSTUVWX", session=session)
    dp = Dispatcher()
    store = UserSettingsStore(tmp_path / "settings.json")
    dp.include_router(create_router(bot, settings_store=store))

    user = User(id=42, is_bot=False, first_name="Артём")
    chat = Chat(id=42, type="private")

    # 1. Проверяем /start
    start_update = Update(
        update_id=1,
        message=Message(
            message_id=10,
            date=dt.datetime.now(dt.timezone.utc),
            chat=chat,
            from_user=user,
            text="/start",
        ),
    )
    await dp.feed_update(bot, start_update)
    msg_calls = [c for c in session.calls if isinstance(c, SendMessage)]
    assert len(msg_calls) == 1
    assert "Times New Roman, 14 пт" in (msg_calls[0].text or "")

    # 2. Отправляем текст конспекта -> получаем готовый .docx файл
    text_update = Update(
        update_id=2,
        message=Message(
            message_id=11,
            date=dt.datetime.now(dt.timezone.utc),
            chat=chat,
            from_user=user,
            text="Строение атома\nАтом состоит из положительно заряженного ядра и электронов.",
        ),
    )
    await dp.feed_update(bot, text_update)
    await asyncio.sleep(0.5)  # ждём срабатывания буфера склейки (0.35 c)

    doc_calls = [c for c in session.calls if isinstance(c, SendDocument)]
    assert len(doc_calls) == 1
    sent_doc = doc_calls[0].document
    assert sent_doc.filename == "Конспект — Строение атома.docx"

    doc = Document(io.BytesIO(sent_doc.data))
    assert doc.paragraphs[0].text == "Строение атома"
    assert (
        doc.paragraphs[1].text
        == "Атом состоит из положительно заряженного ядра и электронов."
    )
    assert doc.paragraphs[1].runs[0].font.name == "Times New Roman"
    assert round(doc.paragraphs[1].runs[0].font.size.pt) == 14
