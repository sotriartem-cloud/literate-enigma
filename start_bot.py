from __future__ import annotations

import os
import subprocess
import sys
import traceback
from pathlib import Path


def _venv_python_path(root: Path) -> Path:
    if os.name == "nt":
        return root / ".venv" / "Scripts" / "python.exe"
    return root / ".venv" / "bin" / "python"


def run_launcher() -> int:
    root = Path(__file__).resolve().parent
    os.chdir(root)

    if os.name == "nt":
        os.system("chcp 65001 >nul")

    print("============================================================")
    print(f"  Запуск Конспект-бота (Python {sys.version.split()[0]})")
    print("============================================================\n")

    req_file = root / "requirements.txt"
    bot_file = root / "bot.py"
    if not req_file.exists() or not bot_file.exists():
        print("[ОШИБКА] Не найдены файлы проекта (bot.py / requirements.txt)!")
        print("Скорее всего, вы открыли файл прямо внутри ZIP-архива без распаковки.")
        print("Решение: нажмите правой кнопкой мыши по скачанному архиву -> «Извлечь всё...»,")
        print("откройте распакованную папку и запустите START_WINDOWS.bat оттуда.")
        return 1

    venv_py = _venv_python_path(root)
    if not venv_py.exists():
        print("[1/3] Создаю изолированное окружение .venv (15–20 секунд)...")
        subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], check=True)

    # Проверяем, установлены ли уже библиотеки, чтобы повторный запуск был мгновенным
    check = subprocess.run(
        [str(venv_py), "-c", "import aiogram, docx, dotenv"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if check.returncode != 0:
        print("[2/3] Устанавливаю библиотеки для Telegram и Word (только при первом запуске)...")
        subprocess.run([str(venv_py), "-m", "ensurepip", "--upgrade"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        install = subprocess.run(
            [
                str(venv_py),
                "-m",
                "pip",
                "install",
                "--prefer-binary",
                "-r",
                str(req_file),
            ]
        )
        if install.returncode != 0:
            print("\n[ОШИБКА] Не удалось скачать библиотеки. Проверьте подключение к интернету.")
            return install.returncode

    print("[3/3] Запускаю бота...\n")
    result = subprocess.run([str(venv_py), "-X", "utf8", str(bot_file)])
    return result.returncode


if __name__ == "__main__":
    exit_code = 0
    try:
        exit_code = run_launcher()
    except KeyboardInterrupt:
        print("\nБот остановлен пользователем.")
    except BaseException:
        print("\n[КРИТИЧЕСКАЯ ОШИБКА ПРИ ЗАПУСКЕ]")
        traceback.print_exc()
        exit_code = 1

    if sys.stdin is not None and sys.stdin.isatty():
        try:
            input("\nНажмите Enter, чтобы закрыть это окно...")
        except EOFError:
            pass
    sys.exit(exit_code)
