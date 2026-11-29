from __future__ import annotations

import asyncio
import io
import logging
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from konspekt_bot.buffer import MessageMergeBuffer
from konspekt_bot.config import FormatSettings, UserSettingsStore
from konspekt_bot.docx_builder import build_konspekt_docx, suggest_filename
from konspekt_bot.entities import extract_formatted_text

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 МБ для .txt / .md файлов


def create_router(
    bot: Bot,
    settings_store: UserSettingsStore | None = None,
) -> Router:
    router = Router(name="konspekt")
    store = settings_store or UserSettingsStore(Path("user_settings.json"))

    async def send_docx_for_text(chat_id: int, text: str) -> None:
        try:
            await bot.send_chat_action(chat_id=chat_id, action=ChatAction.UPLOAD_DOCUMENT)
        except Exception:
            pass

        cfg = store.get(chat_id)
        try:
            docx_bytes = await asyncio.to_thread(build_konspekt_docx, text, cfg)
            filename = suggest_filename(text)
            doc_file = BufferedInputFile(docx_bytes, filename=filename)
            await bot.send_document(chat_id=chat_id, document=doc_file)
        except Exception:
            logger.exception("Ошибка при формировании .docx для чата %s", chat_id)
            await bot.send_message(
                chat_id=chat_id,
                text="Не удалось сформировать Word-файл. Попробуйте отправить текст ещё раз.",
            )

    merge_buffer = MessageMergeBuffer(on_flush=send_docx_for_text)

    @router.message(CommandStart())
    async def handle_start(message: Message) -> None:
        await message.answer(
            "Привет! Отправь мне любой текст — и я сразу пришлю готовый файл "
            "<b>Word (.docx)</b>, оформленный под конспект по стандарту:\n\n"
            "• Шрифт: <b>Times New Roman, 14 пт</b>\n"
            "• Межстрочный интервал: <b>1,5</b>\n"
            "• Красная строка: <b>1,25 см</b>, выравнивание <b>по ширине</b>\n"
            "• Поля А4 по ГОСТу: <b>30 / 15 / 20 / 20 мм</b>\n\n"
            "Можно кидать обычный текст, длинные лекции (части склеятся в один файл), "
            "ответы из нейросетей с разметкой или <code>.txt</code> / <code>.md</code> файл.\n"
            "Настройки оформления (при желании): /settings",
            parse_mode="HTML",
        )

    @router.message(Command("help"))
    async def handle_help(message: Message) -> None:
        await message.answer(
            "<b>Как пользоваться ботом:</b>\n\n"
            "1. Просто отправьте или перешлите текст в чат — бот сразу ответит готовым файлом <code>.docx</code>.\n"
            "2. Если текст большой и Telegram разбил его на несколько сообщений подряд — бот сам объединит их в один документ.\n"
            "3. Поддерживаются заголовки (<code>#</code>, <code>##</code>), списки, <b>жирный</b>, <i>курсив</i> и таблицы.\n"
            "4. Также можно прислать текстовый файл <code>.txt</code> или <code>.md</code>.\n\n"
            "Команда /settings — изменить интервал, отступ или включить нумерацию страниц.",
            parse_mode="HTML",
        )

    @router.message(Command("settings"))
    async def handle_settings(message: Message) -> None:
        cfg = store.get(message.chat.id)
        await message.answer(
            _format_settings_caption(cfg),
            reply_markup=_build_settings_keyboard(cfg),
            parse_mode="HTML",
        )

    @router.callback_query(F.data.startswith("cfg:"))
    async def handle_settings_callback(callback: CallbackQuery) -> None:
        if not callback.message or not callback.data:
            await callback.answer()
            return

        chat_id = callback.message.chat.id
        cfg = store.get(chat_id)
        action = callback.data.split(":", 1)[1]

        if action == "size":
            new_size = 12 if cfg.font_size_pt == 14 else 14
            cfg = store.update(chat_id, font_size_pt=new_size)
        elif action == "spacing":
            cycle = {1.5: 1.15, 1.15: 1.0, 1.0: 1.5}
            new_spacing = cycle.get(round(cfg.line_spacing, 2), 1.5)
            cfg = store.update(chat_id, line_spacing=new_spacing)
        elif action == "indent":
            new_indent = 0.0 if cfg.first_line_indent_cm > 0 else 1.25
            cfg = store.update(chat_id, first_line_indent_cm=new_indent)
        elif action == "align":
            cfg = store.update(chat_id, justify=not cfg.justify)
        elif action == "pages":
            cfg = store.update(chat_id, page_numbers=not cfg.page_numbers)
        elif action == "autotitle":
            cfg = store.update(chat_id, auto_title=not cfg.auto_title)
        elif action == "reset":
            cfg = store.reset(chat_id)

        try:
            await callback.message.edit_text(
                _format_settings_caption(cfg),
                reply_markup=_build_settings_keyboard(cfg),
                parse_mode="HTML",
            )
        except Exception:
            pass
        await callback.answer("Настройки обновлены")

    @router.message(F.document)
    async def handle_document(message: Message) -> None:
        doc = message.document
        if not doc:
            return

        file_name = (doc.file_name or "").lower()
        if not file_name.endswith((".txt", ".md", ".markdown")):
            await message.answer(
                "Я принимаю обычный текст в сообщении или файлы <code>.txt</code> / <code>.md</code>.",
                parse_mode="HTML",
            )
            return

        if doc.file_size and doc.file_size > MAX_UPLOAD_BYTES:
            await message.answer("Файл слишком большой (максимум 5 МБ).")
            return

        buf = io.BytesIO()
        await bot.download(doc, destination=buf)
        raw_bytes = buf.getvalue()
        text = _decode_text_bytes(raw_bytes)

        if not text.strip():
            await message.answer("Присланный текстовый файл пуст.")
            return

        await send_docx_for_text(message.chat.id, text)

    @router.message(F.text & ~F.text.startswith("/"))
    async def handle_text(message: Message) -> None:
        raw_text = message.text or ""
        if not raw_text.strip():
            return

        formatted = extract_formatted_text(raw_text, message.entities)
        merge_buffer.push(
            chat_id=message.chat.id,
            message_id=message.message_id,
            text=formatted,
            raw_length=len(raw_text),
        )

    @router.message(F.caption & ~F.caption.startswith("/"))
    async def handle_caption(message: Message) -> None:
        raw_caption = message.caption or ""
        if not raw_caption.strip():
            return

        formatted = extract_formatted_text(raw_caption, message.caption_entities)
        merge_buffer.push(
            chat_id=message.chat.id,
            message_id=message.message_id,
            text=formatted,
            raw_length=len(raw_caption),
        )

    return router


def _decode_text_bytes(raw: bytes) -> str:
    for enc in ("utf-8-sig", "utf-8", "cp1251", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


def _format_settings_caption(cfg: FormatSettings) -> str:
    align_label = "По ширине" if cfg.justify else "По левому краю"
    indent_label = f"{cfg.first_line_indent_cm:g} см" if cfg.first_line_indent_cm > 0 else "Нет"
    pages_label = "Вкл" if cfg.page_numbers else "Выкл"
    title_label = "Вкл" if cfg.auto_title else "Выкл"
    return (
        "<b>Настройки оформления Word (.docx):</b>\n\n"
        f"• Шрифт: <b>{cfg.font_name}, {cfg.font_size_pt} пт</b>\n"
        f"• Межстрочный интервал: <b>{cfg.line_spacing:g}</b>\n"
        f"• Красная строка: <b>{indent_label}</b>\n"
        f"• Выравнивание: <b>{align_label}</b>\n"
        f"• Автозаголовок по 1-й строке: <b>{title_label}</b>\n"
        f"• Нумерация страниц: <b>{pages_label}</b>\n"
        f"• Поля А4: <b>{cfg.margin_left_mm}/{cfg.margin_right_mm}/"
        f"{cfg.margin_top_mm}/{cfg.margin_bottom_mm} мм</b>"
    )


def _build_settings_keyboard(cfg: FormatSettings) -> InlineKeyboardMarkup:
    align_btn = "Выравнивание: по ширине" if cfg.justify else "Выравнивание: слева"
    indent_btn = (
        f"Отступ: {cfg.first_line_indent_cm:g} см"
        if cfg.first_line_indent_cm > 0
        else "Отступ: нет"
    )
    pages_btn = "Номера страниц: вкл" if cfg.page_numbers else "Номера страниц: выкл"
    title_btn = "Автозаголовок: вкл" if cfg.auto_title else "Автозаголовок: выкл"

    return InlineKeyboardMarkup(
        inline_keyboard=[
            [
                InlineKeyboardButton(
                    text=f"Кегль: {cfg.font_size_pt} пт",
                    callback_data="cfg:size",
                ),
                InlineKeyboardButton(
                    text=f"Интервал: {cfg.line_spacing:g}",
                    callback_data="cfg:spacing",
                ),
            ],
            [
                InlineKeyboardButton(text=indent_btn, callback_data="cfg:indent"),
                InlineKeyboardButton(text=align_btn, callback_data="cfg:align"),
            ],
            [
                InlineKeyboardButton(text=title_btn, callback_data="cfg:autotitle"),
                InlineKeyboardButton(text=pages_btn, callback_data="cfg:pages"),
            ],
            [
                InlineKeyboardButton(
                    text="Сбросить по стандарту (ГОСТ)",
                    callback_data="cfg:reset",
                )
            ],
        ]
    )
