@echo off
rem Launch Onkoku from source with the installed runtime.
rem Double-click this file, or run it from any shell.

setlocal
set "ROOT=%~dp0"
set "ONKOKU_RUNTIME_DIR=%LOCALAPPDATA%\Programs\Onkoku\runtime"
set "ONKOKU_MODEL_DIR=%ROOT%models"

set "PY=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PY%" set "PY=python"

if not exist "%ONKOKU_RUNTIME_DIR%" (
    echo Runtime not found: %ONKOKU_RUNTIME_DIR%
    echo Install Onkoku first, or edit ONKOKU_RUNTIME_DIR in this file.
    pause
    exit /b 1
)

cd /d "%ROOT%"
rem 走 app.py：默认启动 Qt 界面，Qt 起不来会自动退回 Tk 版
rem 想强制旧界面：set ONKOKU_UI=tk
"%PY%" "%ROOT%app.py"

if errorlevel 1 pause
