@echo off
REM Motion Print - Windows build: MotionPrint-Setup.exe (installer) + MotionPrint-Portable.zip.
REM Run on Windows 10/11 x64 with Python 3.10+ (python.org) and, for the installer, Inno Setup 6 (iscc.exe).
setlocal
cd /d "%~dp0\..\.."
if not exist .venv-win ( py -3 -m venv .venv-win || goto :err )
call .venv-win\Scripts\activate.bat
python -m pip install --upgrade pip
pip install -r requirements-dev.txt || goto :err
python -m pytest tests -q -x --ignore=tests\test_scale.py || goto :err
pyinstaller --noconfirm --clean MotionPrint.spec || goto :err
if not exist dist\packages mkdir dist\packages

REM ---- portable version: data is stored in .\data next to the program
if exist dist\MotionPrint-Portable rmdir /s /q dist\MotionPrint-Portable
xcopy /E /I /Q dist\MotionPrint dist\MotionPrint-Portable >nul
echo portable> dist\MotionPrint-Portable\portable.flag
powershell -NoProfile -Command "Compress-Archive -Force -Path dist\MotionPrint-Portable\* -DestinationPath dist\packages\MotionPrint-Portable-win64.zip" || goto :err

REM ---- installer
where iscc >nul 2>nul
if errorlevel 1 ( echo Inno Setup (iscc.exe) not found - installer skipped. Install it from jrsoftware.org and rerun. ) else (
  for /f %%v in ('python -c "from motionprint.config import APP_VERSION as v; print(v)"') do set APPVER=%%v
  iscc /DAppVer=%APPVER% packaging\windows\MotionPrint.iss || goto :err
)
echo.
echo Done. See dist\packages\
exit /b 0
:err
echo BUILD FAILED
exit /b 1
