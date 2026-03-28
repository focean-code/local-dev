@echo off
setlocal
cd /d "%~dp0"

where python >nul 2>nul
if errorlevel 1 (
  echo Python not found in PATH.
  pause
  exit /b 1
)

echo [setup] ensuring Python dependencies...
python -m pip install --disable-pip-version-check --quiet groq playwright >nul 2>nul

echo [setup] ensuring Playwright Chromium...
python -m playwright install chromium >nul 2>nul

start "" http://localhost:7843
python server_local.py

endlocal
