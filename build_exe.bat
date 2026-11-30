@echo off
rem ============================================================
rem  Сборка MinecraftAutoclicker.exe (Windows, один файл)
rem  Требуется Python 3.8+ с tkinter
rem ============================================================
python -m pip install --upgrade pip
pip install -r requirements.txt pyinstaller
if errorlevel 1 goto :fail

pyinstaller --onefile --windowed --noconfirm --clean ^
  --name MinecraftAutoclicker ^
  --collect-submodules pynput ^
  --collect-submodules pygetwindow ^
  autoclicker_gui.py
if errorlevel 1 goto :fail

echo.
echo Готово: dist\MinecraftAutoclicker.exe
goto :end

:fail
echo.
echo Ошибка сборки.
:end
pause
