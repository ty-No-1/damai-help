@echo off
setlocal
chcp 65001 >nul
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" set "PATH=%~dp0.venv\Scripts;%PATH%"
set "PYTHONUTF8=1"
if exist "runtime\python\python.exe" (
    set "PATH=%~dp0runtime\android\platform-tools;%~dp0runtime\node;%~dp0runtime\appium-server\node_modules\.bin;%PATH%"
    set "APPIUM_HOME=%~dp0runtime\appium"
    set "ANDROID_HOME=%~dp0runtime\android"
    set "JAVA_HOME=%~dp0runtime\java"
    "runtime\python\python.exe" -B -X utf8 damai_app_v2.py --dry-run
) else (
    python -B -X utf8 damai_app_v2.py --dry-run
)
set "result=%errorlevel%"
pause
exit /b %result%
