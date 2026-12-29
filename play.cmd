@echo off
setlocal
cd /d "%~dp0" || goto missing
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="
if not exist ".venv\Scripts\pythonw.exe" goto missing
".venv\Scripts\python.exe" -B -s tools\setup.py --check
if errorlevel 1 goto missing
start "" ".venv\Scripts\pythonw.exe" -B -s "%~dp0app\desktop.py"
exit /b 0
:missing
echo Please run setup.cmd first. See docs/troubleshooting.md for details.
if not defined DIJIANG_NO_PAUSE pause
exit /b 1
