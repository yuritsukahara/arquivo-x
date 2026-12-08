@echo off
title Arquivo X
chcp 65001 >nul
setlocal
set PYTHONUTF8=1
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo Preparando o ambiente do Arquivo X...
    python -m venv .venv || goto falha
)
".venv\Scripts\python.exe" -c "import playwright.sync_api" >nul 2>&1
if errorlevel 1 (
    echo Instalando as dependencias da interface e do navegador...
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto falha
)
".venv\Scripts\python.exe" main.py
if not errorlevel 1 exit /b 0
:falha
pause
exit /b 1
