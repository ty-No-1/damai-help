@echo off
chcp 65001 >nul 2>&1
title Install Phone Components
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" set "PATH=%~dp0.venv\Scripts;%PATH%"
echo ================================================
echo   Install Phone Components
echo   Make sure: phone connected, USB debugging ON
echo ================================================
echo.
python install_phone_apks.py
