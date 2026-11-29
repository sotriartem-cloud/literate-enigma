@echo off
chcp 65001 >nul
set PYTHONUTF8=1
title Конспект-бот Telegram (Word .docx)
cd /d "%~dp0"

set PY_CMD=
py -3 -c "import sys" >nul 2>&1
if %errorlevel%==0 (
    set PY_CMD=py -3
) else (
    python -c "import sys" >nul 2>&1
    if %errorlevel%==0 (
        set PY_CMD=python
    )
)

if "%PY_CMD%"=="" (
    echo ============================================================
    echo   На компьютере ещё не установлен Python!
    echo ============================================================
    echo 1. Скачайте Python с официального сайта: https://www.python.org/downloads/
    echo 2. При установке обязательно поставьте галочку "Add python.exe to PATH".
    echo 3. После установки снова дважды нажмите на START_WINDOWS.bat.
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Подготовка рабочего окружения (выполняется 1 раз, подождите 20-30 секунд^)...
    %PY_CMD% -m venv .venv
)

echo Проверка библиотек...
".venv\Scripts\python.exe" -m pip install --quiet -r requirements.txt
if %errorlevel% neq 0 (
    echo Ошибка при установке библиотек. Проверьте подключение к интернету.
    pause
    exit /b 1
)

".venv\Scripts\python.exe" bot.py
echo.
pause
