@echo off
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\pythonw.exe" (
    start "" ".venv\Scripts\pythonw.exe" -m vela %*
    exit /b 0
)
echo Vela's virtual environment was not found.
echo Run install.bat once, or create it manually:
echo   py -3.13 -m venv .venv
echo   .venv\Scripts\python.exe -m pip install -r requirements-voice.txt
echo   .venv\Scripts\python.exe packaging\fetch_model.py
pause
