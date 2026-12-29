@echo off
setlocal
cd /d "%~dp0" || goto failed
set "PYTHONUTF8=1"
set "PYTHONHOME="
set "PYTHONPATH="
set "CHECK=import sys, struct, ssl, venv, pyexpat; sys.exit(struct.calcsize('P')!=8 or sys.version_info[:2] not in ((3,11),(3,12)) or sys.implementation.name!='cpython')"
if exist ".venv\Scripts\python.exe" goto ready
if defined DIJIANG_PYTHON (
    "%DIJIANG_PYTHON%" -I -c "%CHECK%" >nul 2>&1
    if errorlevel 1 goto missing
    "%DIJIANG_PYTHON%" -I -m venv .venv
    if errorlevel 1 goto repair
    goto ready
)
py -3.12 -I -c "%CHECK%" >nul 2>&1
if not errorlevel 1 (
    py -3.12 -I -m venv .venv
    if errorlevel 1 goto repair
    goto ready
)
py -3.11 -I -c "%CHECK%" >nul 2>&1
if not errorlevel 1 (
    py -3.11 -I -m venv .venv
    if errorlevel 1 goto repair
    goto ready
)
python -I -c "%CHECK%" >nul 2>&1
if errorlevel 1 goto missing
python -I -m venv .venv
if errorlevel 1 goto repair
:ready
".venv\Scripts\python.exe" -I -c "import pip; %CHECK%" >nul 2>&1
if errorlevel 1 goto repair
".venv\Scripts\python.exe" -B -s tools\setup.py %*
if errorlevel 1 goto failed
echo Setup complete. Open play.cmd to start Dijiang Player.
if not defined DIJIANG_NO_PAUSE pause
exit /b 0
:missing
echo Compatible Python not found. Install 64-bit Python 3.12 or 3.11 from python.org.
echo Python needs working ssl, venv and pyexpat modules. See docs/troubleshooting.md.
goto failed
:repair
echo The local .venv is incomplete. Rename that folder, then run setup.cmd again.
echo See docs/troubleshooting.md for instructions.
:failed
if not defined DIJIANG_NO_PAUSE pause
exit /b 1
