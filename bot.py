from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

from aiogram import Bot, Dispatcher
from aiogram.exceptions import TelegramUnauthorizedError
from aiogram.types import BotCommand

from konspekt_bot.config import get_bot_token
from konspekt_bot.handlers import create_router


async def main() -> None:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(message)s",
    )

    env_path = Path(".env")
    try:
        token = get_bot_token(env_path)
    except RuntimeError as err:
        print(f"\n[ОШИБКА КОНФИГУРАЦИИ]\n{err}\n", file=sys.stderr)
        sys.exit(1)

    bot = Bot(token=token)
    dp = Dispatcher()
    dp.include_router(create_router(bot))

    try:
        me = await bot.get_me()
    except TelegramUnauthorizedError:
        await bot.session.close()
        if env_path.exists():
            env_path.unlink(missing_ok=True)
        os.environ.pop("BOT_TOKEN", None)
        print(
            "\n[ОШИБКА] Telegram отклонил токен (возможно, он устарел или был отозван через /revoke).\n"
            "Запустите скрипт ещё раз и вставьте актуальный токен от @BotFather.\n",
            file=sys.stderr,
        )
        sys.exit(1)

    await bot.set_my_commands(
        [
            BotCommand(command="start", description="Описание и стандарты оформления"),
            BotCommand(command="settings", description="Настройки интервала, отступа и шрифта"),
            BotCommand(command="help", description="Как пользоваться ботом"),
        ]
    )

    print("\n" + "=" * 62)
    print("  БОТ УСПЕШНО ЗАПУЩЕН И ГОТОВ К РАБОТЕ!")
    print(f"  Тег вашего бота:   @{me.username}")
    print(f"  Прямая ссылка:     https://t.me/{me.username}")
    print("  Отправьте боту любой текст — в ответ придёт файл Word (.docx).")
    print("  (Не закрывайте это окно, пока бот должен работать)")
    print("=" * 62 + "\n")

    try:
        await dp.start_polling(bot)
    finally:
        await bot.session.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        print("\nБот остановлен.")
