from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import uuid
from collections import OrderedDict
from dataclasses import dataclass, field
from pathlib import Path

from aiogram import Bot, F, Router
from aiogram.enums import ChatAction
from aiogram.filters import Command, CommandStart
from aiogram.types import (
    BufferedInputFile,
    CallbackQuery,
    FSInputFile,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    KeyboardButton,
    Message,
    ReplyKeyboardMarkup,
)

from video_bot.config import (
    ASPECT_PRESETS,
    STYLE_PRESETS,
    VOICE_PRESETS,
    VideoSettingsStore,
    VideoUserSettings,
)
from video_bot.llm_client import ask_claude_expert, resolve_provider
from video_bot.montage import execute_auto_montage
from video_bot.renderer import create_code_video
from video_bot.templates import GeneratedVideoSpec

logger = logging.getLogger(__name__)

MAX_TG_DOWNLOAD_BYTES = 20 * 1024 * 1024  # Лимит Telegram Bot API на скачивание ботом

BTN_STYLE_VOICE = "🎬 Стиль и Озвучка"
BTN_FORMAT = "📐 Формат и Качество"
BTN_BASKET = "✂️ Корзина монтажа"
BTN_ASK_CLAUDE = "🧠 Спросить как Claude"
BTN_API_HELP = "🔑 ИИ-ключ / Помощь"


@dataclass
class MontageBasket:
    temp_dir: Path
    files: list[Path] = field(default_factory=list)
    lock: asyncio.Lock = field(default_factory=asyncio.Lock)
    status_msg_id: int | None = None
    pending_caption: str = ""

    def cleanup(self) -> None:
        shutil.rmtree(self.temp_dir, ignore_errors=True)


def main_reply_keyboard() -> ReplyKeyboardMarkup:
    return ReplyKeyboardMarkup(
        keyboard=[
            [
                KeyboardButton(text=BTN_STYLE_VOICE),
                KeyboardButton(text=BTN_FORMAT),
            ],
            [
                KeyboardButton(text=BTN_ASK_CLAUDE),
                KeyboardButton(text=BTN_BASKET),
            ],
            [
                KeyboardButton(text=BTN_API_HELP),
            ],
        ],
        resize_keyboard=True,
    )


def create_video_router(
    bot: Bot,
    settings_store: VideoSettingsStore | None = None,
) -> Router:
    router = Router(name="video_studio")
    store = settings_store or VideoSettingsStore(Path("video_user_settings.json"))

    baskets: dict[int, MontageBasket] = {}
    busy_chats: set[int] = set()
    ask_mode_chats: set[int] = set()
    # Кэш последних HTML-кодов, контекста сцен и ответов эксперта
    html_artifacts: OrderedDict[str, tuple[str, str]] = OrderedDict()
    ask_answers: OrderedDict[str, str] = OrderedDict()
    last_prompts: dict[int, str] = {}
    last_specs: dict[int, GeneratedVideoSpec] = {}

    def _remember_artifact(title: str, html_code: str) -> str:
        aid = uuid.uuid4().hex[:10]
        html_artifacts[aid] = (title, html_code)
        while len(html_artifacts) > 50:
            html_artifacts.popitem(last=False)
        return aid

    def _get_or_create_basket(chat_id: int) -> MontageBasket:
        if chat_id not in baskets or not baskets[chat_id].temp_dir.exists():
            td = Path(tempfile.mkdtemp(prefix=f"montage_{chat_id}_"))
            baskets[chat_id] = MontageBasket(temp_dir=td)
        return baskets[chat_id]

    def _clear_basket(chat_id: int) -> None:
        b = baskets.pop(chat_id, None)
        if b:
            b.cleanup()

    async def _run_code_video_job(chat_id: int, prompt: str) -> None:
        if chat_id in busy_chats:
            await bot.send_message(
                chat_id,
                "⏳ Дождитесь завершения текущего рендера видео — осталось совсем чуть-чуть!",
            )
            return

        busy_chats.add(chat_id)
        last_prompts[chat_id] = prompt
        status_msg = await bot.send_message(chat_id, "⏳ Подготавливаю генерацию видео...")
        work_dir = Path(tempfile.mkdtemp(prefix=f"codevid_{chat_id}_"))

        async def _progress(step_text: str) -> None:
            try:
                await status_msg.edit_text(step_text)
            except Exception:
                pass

        try:
            cfg = store.get(chat_id)
            api_key = store.get_api_key(chat_id)
            model = store.get_model(chat_id)

            result = await create_code_video(
                prompt=prompt,
                settings=cfg,
                output_dir=work_dir,
                api_key=api_key,
                model_override=model,
                previous_spec=last_specs.get(chat_id),
                on_progress=_progress,
            )
            if result.spec:
                last_specs[chat_id] = result.spec

            await _progress("📤 Отправляю готовый .mp4 файл в Telegram...")
            try:
                await bot.send_chat_action(chat_id=chat_id, action=ChatAction.UPLOAD_VIDEO)
            except Exception:
                pass

            aid = _remember_artifact(result.title, result.html_code)
            style_label = STYLE_PRESETS.get(cfg.style, STYLE_PRESETS["claude_dark"])["label"]
            voice_label = VOICE_PRESETS.get(cfg.voice, VOICE_PRESETS["dmitry"])["label"]
            engine_badge = "AI Код" if result.used_ai else "Встроенный движок"

            caption = (
                f"🎬 <b>{result.title}</b>\n"
                f"• Стиль: {style_label} | {voice_label}\n"
                f"• Параметры: <code>{result.width}×{result.height}</code> · "
                f"<code>{cfg.fps} FPS</code> · <code>{result.duration_sec:.1f} сек</code> ({engine_badge})"
            )
            kb = InlineKeyboardMarkup(
                inline_keyboard=[
                    [
                        InlineKeyboardButton(
                            text="💻 Скачать HTML-код сцены",
                            callback_data=f"vid_html:{aid}",
                        ),
                        InlineKeyboardButton(
                            text="🔄 Ещё вариант",
                            callback_data="vid_retry",
                        ),
                    ]
                ]
            )

            await bot.send_video(
                chat_id=chat_id,
                video=FSInputFile(result.mp4_path, filename=f"{_safe_name(result.title)}.mp4"),
                caption=caption,
                parse_mode="HTML",
                width=result.width,
                height=result.height,
                duration=int(round(result.duration_sec)),
                supports_streaming=True,
                reply_markup=kb,
            )
            try:
                await status_msg.delete()
            except Exception:
                pass
        except Exception as err:
            logger.exception("Ошибка при рендере код-видео для %s", chat_id)
            await status_msg.edit_text(
                f"❌ Не удалось сгенерировать видео: {err}\nПопробуйте упростить запрос или повторить попытку."
            )
        finally:
            busy_chats.discard(chat_id)
            shutil.rmtree(work_dir, ignore_errors=True)

    async def _run_montage_job(chat_id: int, prompt: str) -> None:
        basket = baskets.get(chat_id)
        if not basket or not basket.files:
            await bot.send_message(
                chat_id,
                "Корзина монтажа пуста! Сначала отправьте мне 1 или несколько видео/фото.",
            )
            return

        if chat_id in busy_chats:
            await bot.send_message(chat_id, "⏳ Подождите завершения текущей обработки видео!")
            return

        busy_chats.add(chat_id)
        status_msg = await bot.send_message(chat_id, "✂️ Запускаю автомонтаж ваших роликов...")
        out_dir = Path(tempfile.mkdtemp(prefix=f"montage_out_{chat_id}_"))

        async def _progress(step_text: str) -> None:
            try:
                await status_msg.edit_text(step_text)
            except Exception:
                pass

        try:
            cfg = store.get(chat_id)
            api_key = store.get_api_key(chat_id)
            model = store.get_model(chat_id)

            res = await execute_auto_montage(
                input_files=list(basket.files),
                prompt=prompt,
                settings=cfg,
                work_dir=out_dir,
                api_key=api_key,
                model_override=model,
                on_progress=_progress,
            )

            await _progress("📤 Отправляю смонтированный .mp4 в чат...")
            try:
                await bot.send_chat_action(chat_id=chat_id, action=ChatAction.UPLOAD_VIDEO)
            except Exception:
                pass

            await bot.send_video(
                chat_id=chat_id,
                video=FSInputFile(res.mp4_path, filename="AutoMontage.mp4"),
                caption=(
                    f"✅ <b>Автомонтаж готов!</b>\n"
                    f"• Собрано файлов: <b>{len(basket.files)}</b>\n"
                    f"• Настройки: {res.plan_summary}\n"
                    f"• Итог: <code>{res.width}×{res.height}</code> · <code>{res.duration_sec:.1f} сек</code>"
                ),
                parse_mode="HTML",
                width=res.width,
                height=res.height,
                duration=int(round(res.duration_sec)),
                supports_streaming=True,
            )
            _clear_basket(chat_id)
            try:
                await status_msg.delete()
            except Exception:
                pass
        except Exception as err:
            logger.exception("Ошибка при автомонтаже для %s", chat_id)
            await status_msg.edit_text(
                f"❌ Ошибка при монтаже: {err}\nФайлы остались в корзине — попробуйте другой промпт или /clear."
            )
        finally:
            busy_chats.discard(chat_id)
            shutil.rmtree(out_dir, ignore_errors=True)

    @router.message(CommandStart())
    async def cmd_start(message: Message) -> None:
        cfg = store.get(message.chat.id)
        style_lbl = STYLE_PRESETS[cfg.style]["label"]
        voice_lbl = VOICE_PRESETS[cfg.voice]["label"]
        await message.answer(
            "🎬 <b>Добро пожаловать в AI Видео-Студию!</b>\n\n"
            "Бот умеет 2 мощные вещи максимально просто:\n\n"
            "1️⃣ <b>Код-видео по промпту (как в Claude → MP4):</b>\n"
            "Просто напишите любую тему или идею текстом — бот сам напишет код анимации, "
            "озвучит нейросетевым голосом, добавит субтитры и пришлёт готовый <code>.mp4</code>!\n\n"
            "2️⃣ <b>Автомонтаж ваших видео по промпту:</b>\n"
            "Киньте в чат 1 или несколько видео/фото, а следующим сообщением напишите, как смонтировать "
            "<i>(например: «склей динамично под Reels, ускорь в 1.3 раза, киношный цвет и титр Отпуск»)</i>.\n\n"
            f"Текущие настройки: <b>{style_lbl}</b> · <b>{voice_lbl}</b> · <b>{cfg.aspect}</b>",
            parse_mode="HTML",
            reply_markup=main_reply_keyboard(),
        )

    @router.message(Command("key"))
    async def cmd_key(message: Message) -> None:
        parts = (message.text or "").split(maxsplit=2)
        if len(parts) < 2:
            await _show_api_help(message, store)
            return

        new_key = parts[1].strip()
        custom_model = parts[2].strip() if len(parts) > 2 else ""
        if new_key.lower() in ("off", "clear", "reset", "удалить"):
            store.set_api_key(message.chat.id, "", "")
            await message.answer("🔄 API-ключ отключён. Включён бесплатный встроенный видео-движок.")
            return

        store.set_api_key(message.chat.id, new_key, custom_model)
        prov, _, mdl = resolve_provider(new_key, custom_model)
        try:
            await message.delete()
        except Exception:
            pass
        await message.answer(
            f"✅ <b>ИИ-ключ успешно подключён!</b> (сообщение с ключом удалено из чата для безопасности)\n"
            f"• Провайдер: <code>{prov}</code>\n"
            f"• Модель: <code>{mdl}</code>\n\n"
            "Теперь отправьте любой промпт — нейросеть напишет уникальную HTML5-анимацию и отрендерит в MP4!",
            parse_mode="HTML",
        )

    @router.message(Command("clear"))
    async def cmd_clear(message: Message) -> None:
        _clear_basket(message.chat.id)
        await message.answer("🗑 Корзина монтажа очищена! Теперь текстовые промпты снова создают видео с нуля.")

    @router.message(F.text == BTN_STYLE_VOICE)
    @router.message(Command("style"))
    async def menu_style_voice(message: Message) -> None:
        cfg = store.get(message.chat.id)
        await message.answer(
            _caption_style_voice(cfg),
            parse_mode="HTML",
            reply_markup=_kb_style_voice(cfg),
        )

    @router.message(F.text == BTN_FORMAT)
    @router.message(Command("format"))
    async def menu_format(message: Message) -> None:
        cfg = store.get(message.chat.id)
        await message.answer(
            _caption_format(cfg),
            parse_mode="HTML",
            reply_markup=_kb_format(cfg),
        )

    @router.message(F.text == BTN_BASKET)
    async def menu_basket(message: Message) -> None:
        basket = baskets.get(message.chat.id)
        count = len(basket.files) if basket else 0
        if count == 0:
            await message.answer(
                "✂️ <b>Корзина автомонтажа пуста.</b>\n\n"
                "Чтобы сделать монтаж:\n"
                "1. Просто отправьте сюда <b>1, 2, 3 или больше видео / фото</b>.\n"
                "2. Напишите текстом, как их смонтировать:\n"
                "   • <i>«Склей под Reels 9:16 с вспышками и ускорь 1.3x»</i>\n"
                "   • <i>«Киношный цвет, без обрезки с размытым фоном и титр: Лето»</i>\n"
                "   • <i>«Вырежи по 3 секунды и озвучь: Вот как прошёл наш день!»</i>",
                parse_mode="HTML",
            )
        else:
            await message.answer(
                f"✂️ В корзине сейчас <b>{count} файл(ов)</b>.\n"
                "Напишите промпт для монтажа в чат или выберите быстрый пресет ниже:",
                parse_mode="HTML",
                reply_markup=_kb_montage_presets(count),
            )

    @router.message(F.text == BTN_API_HELP)
    @router.message(Command("help"))
    async def menu_api_help(message: Message) -> None:
        await _show_api_help(message, store)

    # Приём видео, кружочков, фото и видео-документов в корзину монтажа
    @router.message(F.video | F.video_note | F.animation | F.photo)
    async def handle_media_upload(message: Message) -> None:
        chat_id = message.chat.id
        basket = _get_or_create_basket(chat_id)

        async with basket.lock:
            if len(basket.files) >= 12:
                await message.answer("Максимум 12 клипов в одном монтаже! Напишите промпт для сборки или нажмите /clear.")
                return

            file_obj = None
            ext = ".mp4"
            size = 0
            if message.video:
                file_obj = message.video
                ext = ".mp4"
                size = message.video.file_size or 0
            elif message.video_note:
                file_obj = message.video_note
                ext = ".mp4"
                size = message.video_note.file_size or 0
            elif message.animation:
                file_obj = message.animation
                ext = ".mp4"
                size = message.animation.file_size or 0
            elif message.photo:
                file_obj = message.photo[-1]
                ext = ".jpg"
                size = file_obj.file_size or 0

            if not file_obj:
                return

            if size > MAX_TG_DOWNLOAD_BYTES:
                await message.answer(
                    "⚠️ Этот файл больше 20 МБ (ограничение Telegram для ботов).\n"
                    "Отправьте видео обычным способом со сжатием Telegram или чуть более коротким фрагментом."
                )
                return

            idx = len(basket.files) + 1
            dest = basket.temp_dir / f"clip_{idx:02d}{ext}"
            await bot.download(file_obj, destination=dest)
            basket.files.append(dest)
            if message.caption and message.caption.strip():
                basket.pending_caption = message.caption.strip()

            count = len(basket.files)
            text_info = (
                f"📥 <b>Добавлено в корзину монтажа: {count} файл(ов)</b>\n\n"
                "Можете докинуть ещё видео/фото, а когда будете готовы — "
                "<b>просто напишите сообщением, как их смонтировать</b>, или нажмите готовую кнопку ниже:"
            )
            kb = _kb_montage_presets(count, has_caption=bool(basket.pending_caption))

            if basket.status_msg_id:
                try:
                    await bot.edit_message_text(
                        text=text_info,
                        chat_id=chat_id,
                        message_id=basket.status_msg_id,
                        parse_mode="HTML",
                        reply_markup=kb,
                    )
                    return
                except Exception:
                    pass

            sent = await message.answer(text_info, parse_mode="HTML", reply_markup=kb)
            basket.status_msg_id = sent.message_id

    @router.message(F.document)
    async def handle_video_document(message: Message) -> None:
        doc = message.document
        if not doc:
            return
        fname = (doc.file_name or "").lower()
        if not fname.endswith((".mp4", ".mov", ".webm", ".mkv", ".avi", ".jpg", ".jpeg", ".png")):
            await message.answer("Отправьте текстовый промпт для создания видео или видеофайлы (.mp4 / .mov) для автомонтажа.")
            return
        if (doc.file_size or 0) > MAX_TG_DOWNLOAD_BYTES:
            await message.answer("⚠️ Файл больше 20 МБ. Отправьте его как обычное видео в Telegram (со сжатием), чтобы бот мог его скачать.")
            return

        basket = _get_or_create_basket(message.chat.id)
        async with basket.lock:
            ext = Path(fname).suffix or ".mp4"
            dest = basket.temp_dir / f"clip_{len(basket.files) + 1:02d}{ext}"
            await bot.download(doc, destination=dest)
            basket.files.append(dest)
            count = len(basket.files)
            sent = await message.answer(
                f"📥 <b>Файл добавлен в корзину монтажа ({count} шт.)</b>\n"
                "Напишите промпт, как смонтировать, или выберите пресет:",
                parse_mode="HTML",
                reply_markup=_kb_montage_presets(count),
            )
            basket.status_msg_id = sent.message_id

    # Инлайн-колбэки настроек, артефактов и пресетов монтажа
    @router.callback_query(F.data.startswith("vset:"))
    async def cb_settings(callback: CallbackQuery) -> None:
        if not callback.message or not callback.data:
            await callback.answer()
            return
        chat_id = callback.message.chat.id
        cfg = store.get(chat_id)
        _, kind, val = callback.data.split(":", 2)

        if kind == "style" and val in STYLE_PRESETS:
            cfg = store.update(chat_id, style=val)
            await _safe_edit(callback.message, _caption_style_voice(cfg), _kb_style_voice(cfg))
        elif kind == "voice" and val in VOICE_PRESETS:
            cfg = store.update(chat_id, voice=val)
            await _safe_edit(callback.message, _caption_style_voice(cfg), _kb_style_voice(cfg))
        elif kind == "subs":
            cfg = store.update(chat_id, subtitles=not cfg.subtitles)
            await _safe_edit(callback.message, _caption_style_voice(cfg), _kb_style_voice(cfg))
        elif kind == "music":
            cfg = store.update(chat_id, ambient_music=not cfg.ambient_music)
            await _safe_edit(callback.message, _caption_style_voice(cfg), _kb_style_voice(cfg))
        elif kind == "rate":
            rates = ["+0%", "+12%", "-10%"]
            nxt = rates[(rates.index(cfg.speech_rate) + 1) % len(rates)] if cfg.speech_rate in rates else "+0%"
            cfg = store.update(chat_id, speech_rate=nxt)
            await _safe_edit(callback.message, _caption_style_voice(cfg), _kb_style_voice(cfg))
        elif kind == "aspect" and val in ASPECT_PRESETS:
            cfg = store.update(chat_id, aspect=val)
            await _safe_edit(callback.message, _caption_format(cfg), _kb_format(cfg))
        elif kind == "quality":
            cfg = store.update(chat_id, quality="1080p" if cfg.quality == "720p" else "720p")
            await _safe_edit(callback.message, _caption_format(cfg), _kb_format(cfg))
        elif kind == "fps":
            cfg = store.update(chat_id, fps=60 if cfg.fps == 30 else 30)
            await _safe_edit(callback.message, _caption_format(cfg), _kb_format(cfg))
        elif kind == "dur":
            cfg = store.update(chat_id, duration_sec=int(val))
            await _safe_edit(callback.message, _caption_format(cfg), _kb_format(cfg))

        await callback.answer("Сохранено!")

    @router.callback_query(F.data.startswith("vid_html:"))
    async def cb_download_html(callback: CallbackQuery) -> None:
        if not callback.message or not callback.data:
            await callback.answer()
            return
        aid = callback.data.split(":", 1)[1]
        item = html_artifacts.get(aid)
        if not item:
            await callback.answer("Код этой сцены уже очищен из памяти", show_alert=True)
            return
        title, html_code = item
        doc = BufferedInputFile(
            html_code.encode("utf-8"),
            filename=f"{_safe_name(title)}.html",
        )
        await callback.message.answer_document(
            document=doc,
            caption="💻 Исходный HTML5-код анимации (можно открыть в любом браузере, как артефакт Claude).",
        )
        await callback.answer()

    @router.callback_query(F.data == "vid_retry")
    async def cb_retry_video(callback: CallbackQuery) -> None:
        if not callback.message:
            await callback.answer()
            return
        chat_id = callback.message.chat.id
        prompt = last_prompts.get(chat_id)
        await callback.answer()
        if not prompt:
            await callback.message.answer("Напишите новый промпт в чат, и я сгенерирую видео!")
            return
        asyncio.create_task(_run_code_video_job(chat_id, prompt))

    @router.callback_query(F.data.startswith("mnt:"))
    async def cb_montage_action(callback: CallbackQuery) -> None:
        if not callback.message or not callback.data:
            await callback.answer()
            return
        chat_id = callback.message.chat.id
        action = callback.data.split(":", 1)[1]
        await callback.answer()

        if action == "clear":
            _clear_basket(chat_id)
            await callback.message.edit_text("🗑 Корзина монтажа очищена.")
            return

        basket = baskets.get(chat_id)
        if not basket or not basket.files:
            await callback.message.answer("Корзина пуста — сначала пришлите видео!")
            return

        preset_prompts = {
            "reels": "Сделай динамичный монтаж под Reels 9:16, ускорь 1.2x, яркий цвет, плавные переходы и фоновый бит",
            "cinema": "Киношная тёплая цветокоррекция, плавные переходы с затемнением, без обрезки кадра",
            "caption": basket.pending_caption or "Красиво склей с плавными переходами",
        }
        chosen_prompt = preset_prompts.get(action, "Красиво склей с плавными переходами")
        asyncio.create_task(_run_montage_job(chat_id, chosen_prompt))

    async def _run_claude_ask(message: Message, question: str) -> None:
        chat_id = message.chat.id
        wait_msg = await message.answer("🧠 Думаю и собираю точный разбор в стиле Claude...")
        ans = await ask_claude_expert(
            question,
            api_key=store.get_api_key(chat_id),
            model_override=store.get_model(chat_id),
        )
        qid = uuid.uuid4().hex[:10]
        ask_answers[qid] = f"{question}\n{ans}"
        while len(ask_answers) > 50:
            ask_answers.popitem(last=False)

        kb = InlineKeyboardMarkup(
            inline_keyboard=[
                [
                    InlineKeyboardButton(
                        text="🎬 Сделать видео (.mp4) по этому разбору",
                        callback_data=f"ask_vid:{qid}",
                    )
                ]
            ]
        )
        trimmed = ans if len(ans) <= 3900 else ans[:3900] + "…"
        await wait_msg.edit_text(trimmed, reply_markup=kb)

    @router.message(F.text == BTN_ASK_CLAUDE)
    async def menu_ask_claude(message: Message) -> None:
        ask_mode_chats.add(message.chat.id)
        await message.answer(
            "🧠 <b>Режим знаний Claude включён на следующий вопрос!</b>\n\n"
            "Напишите любой вопрос, тему, задачу или код — я дам глубокий структурированный разбор, "
            "а одной кнопкой под ответом вы сможете сразу превратить его в озвученное <code>.mp4</code> видео!",
            parse_mode="HTML",
        )

    @router.message(Command("ask"))
    async def cmd_ask(message: Message) -> None:
        parts = (message.text or "").split(maxsplit=1)
        if len(parts) < 2 or not parts[1].strip():
            await menu_ask_claude(message)
            return
        await _run_claude_ask(message, parts[1].strip())

    @router.callback_query(F.data.startswith("ask_vid:"))
    async def cb_ask_to_video(callback: CallbackQuery) -> None:
        if not callback.message or not callback.data:
            await callback.answer()
            return
        qid = callback.data.split(":", 1)[1]
        topic_text = ask_answers.get(qid)
        await callback.answer()
        if not topic_text:
            await callback.message.answer("Напишите тему в чат, и я сразу соберу видео!")
            return
        asyncio.create_task(_run_code_video_job(callback.message.chat.id, topic_text))

    # Любой обычный текст: вопрос эксперту, автомонтаж корзины или создание код-видео!
    @router.message(F.text & ~F.text.startswith("/"))
    async def handle_prompt_text(message: Message) -> None:
        prompt = (message.text or "").strip()
        if not prompt:
            return

        chat_id = message.chat.id
        if chat_id in ask_mode_chats:
            ask_mode_chats.discard(chat_id)
            await _run_claude_ask(message, prompt)
            return

        basket = baskets.get(chat_id)
        if basket and basket.files:
            asyncio.create_task(_run_montage_job(chat_id, prompt))
        else:
            asyncio.create_task(_run_code_video_job(chat_id, prompt))

    return router


def _safe_name(title: str) -> str:
    cleaned = "".join(c if c.isalnum() or c in " _-" else "" for c in title).strip()
    return (cleaned[:40] or "AI_Video").replace(" ", "_")


async def _safe_edit(msg: Message, text: str, kb: InlineKeyboardMarkup) -> None:
    try:
        await msg.edit_text(text, parse_mode="HTML", reply_markup=kb)
    except Exception:
        pass


def _caption_style_voice(cfg: VideoUserSettings) -> str:
    st = STYLE_PRESETS[cfg.style]
    vc = VOICE_PRESETS[cfg.voice]
    subs = "Вкл ✅" if cfg.subtitles else "Выкл ❌"
    mus = "Вкл ✅" if cfg.ambient_music else "Выкл ❌"
    return (
        "🎨 <b>Выбор визуального стиля и озвучки:</b>\n\n"
        f"• Стиль: <b>{st['label']}</b>\n  <i>{st['desc']}</i>\n"
        f"• Озвучка: <b>{vc['label']}</b> (скорость <code>{cfg.speech_rate}</code>)\n"
        f"• Авто-субтитры: <b>{subs}</b> | Фоновый эмбиент: <b>{mus}</b>"
    )


def _kb_style_voice(cfg: VideoUserSettings) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    style_items = list(STYLE_PRESETS.items())
    for i in range(0, len(style_items), 2):
        row = []
        for k, v in style_items[i : i + 2]:
            mark = "✅ " if cfg.style == k else ""
            row.append(InlineKeyboardButton(text=f"{mark}{v['label']}", callback_data=f"vset:style:{k}"))
        rows.append(row)

    voice_items = list(VOICE_PRESETS.items())
    for i in range(0, len(voice_items), 2):
        row = []
        for k, v in voice_items[i : i + 2]:
            mark = "✅ " if cfg.voice == k else ""
            row.append(InlineKeyboardButton(text=f"{mark}{v['label']}", callback_data=f"vset:voice:{k}"))
        rows.append(row)

    rows.append(
        [
            InlineKeyboardButton(
                text=f"📝 Субтитры: {'Вкл' if cfg.subtitles else 'Выкл'}",
                callback_data="vset:subs:toggle",
            ),
            InlineKeyboardButton(
                text=f"🎵 Музыка: {'Вкл' if cfg.ambient_music else 'Выкл'}",
                callback_data="vset:music:toggle",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text=f"⏩ Темп речи: {cfg.speech_rate}",
                callback_data="vset:rate:cycle",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


def _caption_format(cfg: VideoUserSettings) -> str:
    w, h = cfg.resolution()
    return (
        "📐 <b>Формат кадра, качество и плавность:</b>\n\n"
        f"• Соотношение сторон: <b>{ASPECT_PRESETS[cfg.aspect][0]}</b>\n"
        f"• Разрешение: <b>{w}×{h} ({cfg.quality})</b>\n"
        f"• Частота кадров: <b>{cfg.fps} FPS</b>\n"
        f"• Базовая длина ролика: <b>~{cfg.duration_sec} сек</b> <i>(подстраивается под длину речи диктора)</i>"
    )


def _kb_format(cfg: VideoUserSettings) -> InlineKeyboardMarkup:
    aspect_row = [
        InlineKeyboardButton(
            text=("✅ " if cfg.aspect == k else "") + k,
            callback_data=f"vset:aspect:{k}",
        )
        for k in ASPECT_PRESETS
    ]
    qual_fps_row = [
        InlineKeyboardButton(
            text=f"Качество: {cfg.quality}",
            callback_data="vset:quality:toggle",
        ),
        InlineKeyboardButton(
            text=f"Плавность: {cfg.fps} FPS",
            callback_data="vset:fps:toggle",
        ),
    ]
    dur_row = [
        InlineKeyboardButton(
            text=("✅ " if cfg.duration_sec == d else "") + f"{d}с",
            callback_data=f"vset:dur:{d}",
        )
        for d in (10, 16, 25, 40)
    ]
    return InlineKeyboardMarkup(inline_keyboard=[aspect_row, qual_fps_row, dur_row])


def _kb_montage_presets(count: int, *, has_caption: bool = False) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if has_caption:
        rows.append(
            [
                InlineKeyboardButton(
                    text="🚀 Смонтировать по подписи к видео",
                    callback_data="mnt:caption",
                )
            ]
        )
    rows.append(
        [
            InlineKeyboardButton(
                text=f"⚡ Динамичный Reels ({count} шт.)",
                callback_data="mnt:reels",
            ),
            InlineKeyboardButton(
                text="🎞 Киношный монтаж",
                callback_data="mnt:cinema",
            ),
        ]
    )
    rows.append(
        [
            InlineKeyboardButton(
                text="🗑 Очистить корзину",
                callback_data="mnt:clear",
            )
        ]
    )
    return InlineKeyboardMarkup(inline_keyboard=rows)


async def _show_api_help(message: Message, store: VideoSettingsStore) -> None:
    key = store.get_api_key(message.chat.id)
    mdl_custom = store.get_model(message.chat.id)
    if key:
        prov, _, mdl = resolve_provider(key, mdl_custom)
        status = f"✅ <b>Подключён ИИ-провайдер:</b> <code>{prov}</code> (модель <code>{mdl}</code>)"
    else:
        status = (
            "⚙️ <b>Сейчас работает встроенный бесплатный движок</b> "
            "(озвучка, субтитры, шаблоны сцен и автомонтаж работают без ключа!)."
        )

    await message.answer(
        f"{status}\n\n"
        "🧠 <b>Как включить генерацию уникального кода анимаций уровня Claude:</b>\n"
        "Отправьте прямо в этот чат команду:\n"
        "<code>/key ВАШ_КЛЮЧ</code>\n\n"
        "Поддерживаются любые ключи (бот сам определит сервис):\n"
        "• <b>Google Gemini (бесплатно):</b> <code>AIza...</code> — взять на aistudio.google.com/apikey\n"
        "• <b>OpenRouter (Claude / Gemini / бесплатные модели):</b> <code>sk-or-...</code> — openrouter.ai/keys\n"
        "• <b>Groq (бесплатно):</b> <code>gsk_...</code> — console.groq.com/keys\n"
        "• <b>Claude / OpenAI / DeepSeek:</b> <code>sk-ant-...</code> / <code>sk-...</code>\n\n"
        "<i>Можно также указать конкретную модель:</i>\n"
        "<code>/key sk-or-... anthropic/claude-3.7-sonnet</code>",
        parse_mode="HTML",
    )
