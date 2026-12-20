@echo off
rem Build dist\Vela\Vela.exe with the bundled offline voice model.
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo [!] .venv not found. Run install.bat first.
  exit /b 1
)
if not exist "models\base.en\model.bin" (
  echo [!] models\base.en\model.bin missing.
  echo     Run: .venv\Scripts\python.exe -m huggingface_hub.commands.huggingface_cli download Systran/faster-whisper-base.en --local-dir models\base.en
  exit /b 1
)
if not exist "assets\vela.ico" (
  ".venv\Scripts\python.exe" packaging\make_icon.py || exit /b 1
)
".venv\Scripts\python.exe" -m PyInstaller packaging\vela.spec --noconfirm --clean || exit /b 1
echo.
echo Built: %CD%\dist\Vela\Vela.exe
endlocal
