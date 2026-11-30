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


def run_video_launcher() -> int:
    root = Path(__file__).resolve().parent
    os.chdir(root)

    if os.name == "nt":
        os.system("chcp 65001 >nul")

    print("============================================================")
    print(f"  Запуск AI Видео-Студии & Автомонтажа (Python {sys.version.split()[0]})")
    print("============================================================\n")

    req_file = root / "requirements.txt"
    entry_file = root / "video_bot_main.py"
    if not req_file.exists() or not entry_file.exists():
        print("[ОШИБКА] Не найдены файлы проекта!")
        print("Распакуйте скачанный ZIP-архив (правой кнопкой -> «Извлечь всё...»)")
        print("и запустите START_VIDEO_BOT_WINDOWS.bat из распакованной папки.")
        return 1

    venv_py = _venv_python_path(root)
    if not venv_py.exists():
        print("[1/3] Создаю рабочее окружение .venv (15–20 секунд)...")
        subprocess.run([sys.executable, "-m", "venv", str(root / ".venv")], check=True)

    check = subprocess.run(
        [
            str(venv_py),
            "-c",
            "import aiogram, dotenv, imageio_ffmpeg, edge_tts, PIL, playwright, aiohttp_socks",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    if check.returncode != 0:
        print("[2/3] Скачиваю видео-движок FFmpeg, озвучку и библиотеки (выполняется 1 раз, ~30–60 секунд)...")
        subprocess.run(
            [str(venv_py), "-m", "ensurepip", "--upgrade"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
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

    print("[3/3] Запускаю AI Видео-Студию...\n")
    result = subprocess.run([str(venv_py), "-X", "utf8", str(entry_file)])
    return result.returncode


if __name__ == "__main__":
    code = 0
    try:
        code = run_video_launcher()
    except KeyboardInterrupt:
        print("\nБот остановлен пользователем.")
    except BaseException:
        print("\n[КРИТИЧЕСКАЯ ОШИБКА ПРИ ЗАПУСКЕ]")
        traceback.print_exc()
        code = 1

    if sys.stdin is not None and sys.stdin.isatty():
        try:
            input("\nНажмите Enter, чтобы закрыть это окно...")
        except EOFError:
            pass
    sys.exit(code)
