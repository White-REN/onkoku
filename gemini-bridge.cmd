@echo off
setlocal
set "PYBIN=%LOCALAPPDATA%\Programs\Python\Python313\python.exe"
if not exist "%PYBIN%" set "PYBIN=python"
"%PYBIN%" "%~dp0gemini_bridge.py" %*
exit /b %ERRORLEVEL%
