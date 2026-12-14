@echo off
chcp 65001 >nul 2>&1
title Damai Helper - Web Console
cd /d "%~dp0"
echo ================================================
echo   Damai Helper - Web Console
echo   Browser will open automatically...
echo   Keep this window open. Close it to exit.
echo ================================================
echo.
if not exist config.jsonc copy /Y config.example.jsonc config.jsonc >nul
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" server.py
) else (
    python server.py
)
echo.
echo Program exited. Press any key to close.
pause >nul
