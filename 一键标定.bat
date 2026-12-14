@echo off
chcp 65001 >nul 2>&1
title Damai Rehearsal - One Click Calibration
echo ================================================
echo   Damai Rehearsal - One Click Calibration
echo   Make sure: phone connected, USB debugging ON
echo   Open your reserved date and price in the Damai App
echo ================================================
echo.
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" set "PATH=%~dp0.venv\Scripts;%PATH%"

REM auto-install OCR engine if missing (first run only)
python -c "import rapidocr_onnxruntime" >nul 2>&1
if errorlevel 1 (
    echo [0/2] First run: installing OCR engine, please wait 1-2 min...
    python -m pip install rapidocr_onnxruntime
    echo       OCR installed.
) else (
    echo [0/2] OCR engine OK.
)
echo.

echo Reading reservations without placing an order...
python rehearsal.py
echo.
echo ============ FINISHED ============
pause
