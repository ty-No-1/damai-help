@echo off
chcp 65001 >nul 2>&1
title Extract Phone Components
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" set "PATH=%~dp0.venv\Scripts;%PATH%"
echo ================================================
echo   Extract Phone Components (run on YOUR PC)
echo   This PC must have Appium installed
echo ================================================
echo.
python extract_apks.py
