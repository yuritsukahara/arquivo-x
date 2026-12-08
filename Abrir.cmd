@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    python -m venv .venv || goto falha
)
".venv\Scripts\python.exe" -c "import playwright.sync_api" >nul 2>&1
if errorlevel 1 (
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto falha
)
".venv\Scripts\python.exe" main.py
if not errorlevel 1 exit /b 0
:falha
pause
exit /b 1
