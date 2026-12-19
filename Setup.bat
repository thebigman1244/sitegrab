@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" goto install
py -3 --version >nul 2>&1
if errorlevel 1 goto fallback
py -3 -m venv .venv || goto failed
goto install
:fallback
python --version >nul 2>&1 || goto missing
python -m venv .venv || goto failed
:install
set "PATH=%CD%\.venv\Scripts;%PATH%"
".venv\Scripts\python.exe" -m pip install -e ".[render,media]" || goto failed
".venv\Scripts\python.exe" -m playwright install chromium || goto failed
".venv\Scripts\sitegrab.exe" doctor || goto failed
echo Setup complete. Double-click SiteGrab.bat to save a page.
pause
exit /b 0
:missing
echo Install Python 3.12 from python.org, then reopen Setup.bat.
:failed
echo Setup failed. Check the message above before trying again.
pause
exit /b 1
