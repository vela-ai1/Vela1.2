@echo off
rem Build installer\Output\Vela-Setup-1.0.0.exe from dist\Vela (run build_exe.bat first).
setlocal
cd /d "%~dp0"
set "ISCC="
if exist ".tools\InnoSetup\ISCC.exe" set "ISCC=.tools\InnoSetup\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo [!] Inno Setup 6 not found. Install it with:
  echo     winget install JRSoftware.InnoSetup --location "%CD%\.tools\InnoSetup"
  exit /b 1
)
if not exist "dist\Vela\Vela.exe" (
  echo [!] dist\Vela\Vela.exe not found. Run build_exe.bat first.
  exit /b 1
)
"%ISCC%" "installer\Vela.iss" || exit /b 1
echo.
echo Installer: %CD%\installer\Output\Vela-Setup-1.0.0.exe
endlocal
