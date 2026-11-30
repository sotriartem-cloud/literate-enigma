@echo off
chcp 65001 >nul
set PYTHONUTF8=1
title Конспект-бот Telegram (Word .docx)
cd /d "%~dp0"

set "PY_EXE="
set "PY_ARGS="

py -3 -c "import sys" >nul 2>&1
if %errorlevel%==0 (
    set "PY_EXE=py"
    set "PY_ARGS=-3"
)

if not defined PY_EXE (
    python -c "import sys" >nul 2>&1
    if %errorlevel%==0 set "PY_EXE=python"
)

if not defined PY_EXE (
    for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do (
        if exist "%%~fD\python.exe" set "PY_EXE=%%~fD\python.exe"
    )
)

if not defined PY_EXE (
    for /d %%D in ("%LOCALAPPDATA%\Python\pythoncore-3*") do (
        if exist "%%~fD\python.exe" set "PY_EXE=%%~fD\python.exe"
    )
)

if not defined PY_EXE (
    echo ============================================================
    echo   На компьютере ещё не установлен Python!
    echo ============================================================
    echo 1. Установите Python с сайта https://www.python.org/downloads/
    echo 2. Внизу первого окна установщика поставьте галочку "Add python.exe to PATH".
    echo 3. После установки снова дважды нажмите на START_WINDOWS.bat.
    echo.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo Подготовка рабочего окружения Python (выполняется 1 раз, подождите 20-30 секунд)...
    "%PY_EXE%" %PY_ARGS% -m venv .venv
)

echo Установка библиотек для работы с Telegram и Word...
".venv\Scripts\python.exe" -m pip install --prefer-binary --quiet -r requirements.txt
if %errorlevel% neq 0 (
    echo Повторная попытка установки с выводом подробностей...
    ".venv\Scripts\python.exe" -m pip install --prefer-binary -r requirements.txt
    if %errorlevel% neq 0 (
        echo Ошибка при установке библиотек. Проверьте подключение к интернету.
        pause
        exit /b 1
    )
)

".venv\Scripts\python.exe" bot.py
echo.
pause
