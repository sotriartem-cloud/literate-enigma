@echo off
cd /d "%~dp0"

if not exist "start_video_bot.py" goto NOT_UNZIPPED

py -3 -c "import sys" >nul 2>&1
if %errorlevel%==0 goto RUN_PY3

py -c "import sys" >nul 2>&1
if %errorlevel%==0 goto RUN_PY

python -c "import sys" >nul 2>&1
if %errorlevel%==0 goto RUN_PYTHON

if exist "%LOCALAPPDATA%\Python\bin\python.exe" goto RUN_PYMGR_BIN
if exist "%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe" goto RUN_PYMGR_315
if exist "%LOCALAPPDATA%\Programs\Python\Python315\python.exe" goto RUN_LOCAL_315
if exist "%ProgramFiles%\Python315\python.exe" goto RUN_PROG_315
if exist "%LOCALAPPDATA%\Programs\Python\Python314\python.exe" goto RUN_LOCAL_314
if exist "%LOCALAPPDATA%\Programs\Python\Python313\python.exe" goto RUN_LOCAL_313
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" goto RUN_LOCAL_312

echo ============================================================
echo ERROR: Python is not found on this PC!
echo Please install Python from https://www.python.org/downloads/
echo ============================================================
pause
exit /b 1

:NOT_UNZIPPED
echo ============================================================
echo ERROR: Please extract the ZIP archive first!
echo Right-click the downloaded .zip file -^> "Extract All..."
echo Then open the extracted folder and run START_VIDEO_BOT_WINDOWS.bat
echo ============================================================
pause
exit /b 1

:RUN_PY3
py -3 -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_PY
py -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_PYTHON
python -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_PYMGR_BIN
"%LOCALAPPDATA%\Python\bin\python.exe" -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_PYMGR_315
"%LOCALAPPDATA%\Python\pythoncore-3.15-64\python.exe" -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_LOCAL_315
"%LOCALAPPDATA%\Programs\Python\Python315\python.exe" -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_PROG_315
"%ProgramFiles%\Python315\python.exe" -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_LOCAL_314
"%LOCALAPPDATA%\Programs\Python\Python314\python.exe" -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_LOCAL_313
"%LOCALAPPDATA%\Programs\Python\Python313\python.exe" -X utf8 start_video_bot.py
pause
exit /b 0

:RUN_LOCAL_312
"%LOCALAPPDATA%\Programs\Python\Python312\python.exe" -X utf8 start_video_bot.py
pause
exit /b 0
