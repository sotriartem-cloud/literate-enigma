from __future__ import annotations

import asyncio
from dataclasses import dataclass

import pytest
from aiohttp.test_utils import TestClient, TestServer
from docx import Document
import io

from konspekt_bot.buffer import MessageMergeBuffer
from konspekt_bot.config import normalize_bot_token
from konspekt_bot.entities import extract_formatted_text
from web_preview import create_web_app


@dataclass
class FakeEntity:
    type: str
    offset: int
    length: int


def test_entities_utf16_with_emoji_and_cyrillic() -> None:
    # '📚 ' занимает 3 UTF-16 code units (2 для эмодзи + 1 пробел)
    text = "📚 Термин — это важное понятие"
    entities = [
        FakeEntity(type="bold", offset=3, length=6),     # "Термин"
        FakeEntity(type="italic", offset=16, length=6),  # "важное"
    ]
    res = extract_formatted_text(text, entities)
    assert res == "📚 **Термин** — это *важное* понятие"


def test_entities_passthrough_when_no_style_entities() -> None:
    raw_md = "### Заголовок\n**Жирный** текст и [ссылка](https://example.com)"
    entities = [FakeEntity(type="url", offset=33, length=19)]
    assert extract_formatted_text(raw_md, entities) == raw_md


def test_normalize_bot_token_cleans_escaped_underscore_and_prefix() -> None:
    raw = '  BOT_TOKEN="123456789:ABCDEF\\_GHIJKLMN_1234567890"  '
    assert normalize_bot_token(raw) == "123456789:ABCDEF_GHIJKLMN_1234567890"


@pytest.mark.asyncio
async def test_message_merge_buffer_combines_split_messages() -> None:
    flushed: list[tuple[int, str]] = []

    async def on_flush(chat_id: int, combined: str) -> None:
        flushed.append((chat_id, combined))

    buf = MessageMergeBuffer(on_flush=on_flush, short_delay=0.05, long_delay=0.08)
    buf.push(chat_id=101, message_id=2, text="Вторая часть лекции.", raw_length=20)
    buf.push(chat_id=101, message_id=1, text="Первая часть лекции.", raw_length=4096)

    await asyncio.sleep(0.15)
    assert len(flushed) == 1
    chat_id, merged = flushed[0]
    assert chat_id == 101
    assert merged == "Первая часть лекции.\n\nВторая часть лекции."


@pytest.mark.asyncio
async def test_web_preview_endpoints() -> None:
    app = create_web_app()
    async with TestClient(TestServer(app)) as client:
        resp = await client.get("/health")
        assert resp.status == 200

        conv = await client.post(
            "/api/convert",
            json={"text": "Тестовая лекция\nПервый абзац конспекта по стандарту."},
        )
        assert conv.status == 200
        payload = await conv.json()
        assert payload["filename"] == "Конспект — Тестовая лекция.docx"

        dl = await client.get("/" + payload["download_url"])
        assert dl.status == 200
        docx_bytes = await dl.read()
        doc = Document(io.BytesIO(docx_bytes))
        assert doc.paragraphs[0].text == "Тестовая лекция"
        assert doc.paragraphs[1].text == "Первый абзац конспекта по стандарту."
