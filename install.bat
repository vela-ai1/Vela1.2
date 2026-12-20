@echo off
setlocal
cd /d "%~dp0"

if exist ".venv\Scripts\python.exe" goto deps

echo Creating virtual environment (.venv)...
where py >nul 2>nul
if errorlevel 1 goto use_python
py -3.13 -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" goto deps
py -3 -m venv .venv 2>nul
if exist ".venv\Scripts\python.exe" goto deps
echo Could not find Python 3.13 via the py launcher. Trying python...
goto use_python

:use_python
python -m venv .venv
if not exist ".venv\Scripts\python.exe" (
    echo Could not create the virtual environment. Install Python 3.13 first.
    pause
    exit /b 1
)

:deps
echo Installing dependencies (core + offline voice + build tools)...
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r requirements-voice.txt
if errorlevel 1 (
    echo Dependency installation failed.
    pause
    exit /b 1
)

echo Downloading bundled offline speech model (base.en, ~145 MB)...
".venv\Scripts\python.exe" packaging\fetch_model.py
if errorlevel 1 (
    echo [!] Offline speech model download failed - Vela will still run,
    echo     but local voice input needs it. Re-run packaging\fetch_model.py later.
)

echo Running Vela self-test...
".venv\Scripts\python.exe" -m vela --self-test
if errorlevel 1 (
    echo Self-test failed.
    pause
    exit /b 1
)

echo.
echo Vela is ready. Start it with run.bat
pause
