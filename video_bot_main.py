from __future__ import annotations

import asyncio
import logging
import os
import sys
import urllib.request
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramNetworkError, TelegramUnauthorizedError
from aiogram.types import BotCommand

from video_bot.config import ensure_video_bot_credentials
from video_bot.handlers import create_video_router


def _detect_system_proxy() -> str | None:
    env_proxy = (
        os.getenv("TELEGRAM_PROXY")
        or os.getenv("HTTPS_PROXY")
        or os.getenv("HTTP_PROXY")
        or ""
    ).strip()
    if env_proxy:
        return env_proxy
    proxies = urllib.request.getproxies()
    raw = proxies.get("https") or proxies.get("http") or proxies.get("socks")
    if not raw:
        return None
    if "://" not in raw:
        raw = f"http://{raw}"
    return raw


async def _connect_bot(token: str) -> tuple[Bot, object]:
    # 1. Пробуем прямое подключение
    bot = Bot(token=token)
    try:
        me = await bot.get_me()
        return bot, me
    except TelegramNetworkError:
        await bot.session.close()
        # 2. Если прямой доступ закрыт, пробуем системный прокси Windows (VPN)
        sys_proxy = _detect_system_proxy()
        if sys_proxy:
            print(f"Прямое соединение недоступно, пробую через системный прокси ({sys_proxy})...")
            proxy_bot = Bot(token=token, session=AiohttpSession(proxy=sys_proxy))
            try:
                me = await proxy_bot.get_me()
                return proxy_bot, me
            except Exception:
                await proxy_bot.session.close()
        raise


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
    )

    env_file = Path(".env_video")
    try:
        token = ensure_video_bot_credentials(env_file)
    except RuntimeError as err:
        print(f"\n[ОШИБКА КОНФИГУРАЦИИ]\n{err}\n", file=sys.stderr)
        sys.exit(1)

    try:
        bot, me = await _connect_bot(token)
    except TelegramUnauthorizedError:
        if env_file.exists():
            env_file.unlink(missing_ok=True)
        os.environ.pop("VIDEO_BOT_TOKEN", None)
        print(
            "\n[ОШИБКА] Telegram отклонил токен бота (опечатка или токен отозван в @BotFather).\n"
            "Запустите START_VIDEO_BOT_WINDOWS.bat ещё раз и вставьте актуальный токен.\n",
            file=sys.stderr,
        )
        sys.exit(1)
    except TelegramNetworkError as err:
        print(
            f"\n[ОШИБКА СЕТИ] Не удалось подключиться к api.telegram.org ({err}).\n"
            "Проверьте подключение к интернету (или включите VPN на ПК в режиме системного прокси / TUN).\n",
            file=sys.stderr,
        )
        sys.exit(1)

    dp = Dispatcher()
    dp.include_router(create_video_router(bot))

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Главное меню Видео-Студии"),
            BotCommand(command="ask", description="Спросить разбор темы со знаниями Claude"),
            BotCommand(command="style", description="Выбор стиля и голоса диктора"),
            BotCommand(command="format", description="Формат 9:16 / 16:9 / 1:1 и FPS"),
            BotCommand(command="key", description="Подключить API-ключ Claude / OpenRouter / Gemini"),
            BotCommand(command="clear", description="Очистить корзину автомонтажа"),
        ]
    )

    username = getattr(me, "username", "bot")
    print("\n" + "=" * 66)
    print("  🎬 AI ВИДЕО-СТУДИЯ & АВТОМОНТАЖ УСПЕШНО ЗАПУЩЕНА!")
    print(f"  Тег вашего бота:   @{username}")
    print(f"  Прямая ссылка:     https://t.me/{username}")
    print("  • Напишите любой промпт -> бот сгенерирует код-видео и пришлёт .mp4")
    print("  • Скиньте видеофайлы + промпт -> бот сделает автомонтаж в .mp4")
    print("  (Не закрывайте это окно, пока пользуетесь ботом)")
    print("=" * 66 + "\n")

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nВидео-бот остановлен.")
