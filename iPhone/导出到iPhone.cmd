@echo off
setlocal
chcp 65001 >nul
set "PY=%~dp0..\.venv\Scripts\python.exe"
if not exist "%PY%" set "PY=python"
if "%~1"=="" goto menu
"%PY%" -B -s -X utf8 "%~dp0Tools\export_library.py" %*
exit /b %errorlevel%
:menu
"%PY%" -B -s -X utf8 "%~dp0Tools\export_library.py" --interactive
set "RESULT=%errorlevel%"
pause
exit /b %RESULT%
