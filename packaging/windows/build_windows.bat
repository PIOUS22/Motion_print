@echo off
REM Motion Print - Windows build: MotionPrint-Setup.exe (installer) + MotionPrint-Portable-win64.zip.
REM Run on Windows 10/11 x64 with Python 3.10+ and, for the installer, Inno Setup 6.
REM Set REQUIRE_INSTALLER=1 to make a missing Inno Setup an error (CI does this so a release is never published without Setup.exe).
setlocal EnableExtensions
cd /d "%~dp0\..\.."

echo ===== [1/6] virtual environment
if not exist .venv-win py -3 -m venv .venv-win
if errorlevel 1 ( echo FAILED at step 1: could not create the virtual environment & exit /b 1 )
call .venv-win\Scripts\activate.bat

echo ===== [2/6] dependencies
python -m pip install --upgrade pip
pip install -r requirements-dev.txt
if errorlevel 1 ( echo FAILED at step 2: pip install & exit /b 1 )

echo ===== [3/6] tests
python -m pytest tests -q -x --ignore=tests\test_scale.py
if errorlevel 1 ( echo FAILED at step 3: tests & exit /b 1 )

echo ===== [4/6] PyInstaller
python -m PyInstaller --noconfirm --clean MotionPrint.spec
if errorlevel 1 ( echo FAILED at step 4: PyInstaller & exit /b 1 )
if not exist dist\MotionPrint\MotionPrint.exe ( echo FAILED at step 4: dist\MotionPrint\MotionPrint.exe was not created & exit /b 1 )

echo ===== [5/6] portable zip
if not exist dist\packages mkdir dist\packages
if exist dist\MotionPrint-Portable rmdir /s /q dist\MotionPrint-Portable
xcopy /E /I /Q /Y dist\MotionPrint dist\MotionPrint-Portable >nul
echo portable> dist\MotionPrint-Portable\portable.flag
powershell -NoProfile -Command "Compress-Archive -Force -Path 'dist\MotionPrint-Portable\*' -DestinationPath 'dist\packages\MotionPrint-Portable-win64.zip'"
if errorlevel 1 ( echo FAILED at step 5: portable zip & exit /b 1 )

echo ===== [6/6] installer
call :installer
if errorlevel 1 ( echo FAILED at step 6: installer & exit /b 1 )
echo.
echo Done. Files in dist\packages:
dir /b dist\packages
exit /b 0

:installer
set "ISCC="
for /f "delims=" %%i in ('where iscc 2^>nul') do if not defined ISCC set "ISCC=%%i"
if not defined ISCC if exist "%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%ProgramFiles%\Inno Setup 6\ISCC.exe" set "ISCC=%ProgramFiles%\Inno Setup 6\ISCC.exe"
if not defined ISCC if exist "%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe" set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not defined ISCC (
  echo Inno Setup was not found - installer step skipped.
  if "%REQUIRE_INSTALLER%"=="1" exit /b 1
  exit /b 0
)
echo Using %ISCC%
for /f %%v in ('python -c "from motionprint.config import APP_VERSION as v; print(v)"') do set APPVER=%%v
"%ISCC%" /DAppVer=%APPVER% packaging\windows\MotionPrint.iss
exit /b %errorlevel%
