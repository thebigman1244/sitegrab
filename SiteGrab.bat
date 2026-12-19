@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
set "PATH=%CD%\.venv\Scripts;%PATH%"
if not exist ".venv\Scripts\sitegrab.exe" (
    echo Run Setup.bat first.
    pause
    exit /b 1
)
".venv\Scripts\sitegrab.exe" %*
set "result=%errorlevel%"
if "%~1"=="" pause
exit /b %result%
