@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3.11 -m venv .venv || exit /b 1
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt || exit /b 1
where appium >nul 2>nul
if errorlevel 1 (
    call npm install -g appium@4.1.0 || exit /b 1
)
call appium driver list --installed 2>&1 | findstr /i "uiautomator2" >nul
if errorlevel 1 (
    call appium driver install uiautomator2@10.8.5 || exit /b 1
)
if not exist config.jsonc copy /Y config.example.jsonc config.jsonc >nul
echo Ready. Run start.bat to open the console.
