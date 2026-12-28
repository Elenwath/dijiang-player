@echo off
setlocal
cd /d "%~dp0"
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -B -s -m pip --version >nul 2>&1
    if not errorlevel 1 goto ready
)
py -3.12 -c "import sys, struct;sys.exit(struct.calcsize('P')!=8)" >nul 2>&1
if not errorlevel 1 (
    py -3.12 -m venv .venv
    goto ready
)
py -3.11 -c "import sys, struct;sys.exit(struct.calcsize('P')!=8)" >nul 2>&1
if not errorlevel 1 (
    py -3.11 -m venv .venv
    goto ready
)
python -c "import sys, struct;sys.exit(struct.calcsize('P')!=8 or sys.version_info[:2] not in ((3,11),(3,12)))" >nul 2>&1
if errorlevel 1 (
    echo Please install 64-bit Python 3.12 or 3.11 from python.org and reopen Setup.
    goto failed
)
python -m venv .venv
:ready
".venv\Scripts\python.exe" -m pip --version >nul 2>&1
if errorlevel 1 (
    echo Could not create the local Python environment. See docs/troubleshooting.md.
    goto failed
)
".venv\Scripts\python.exe" -B -s tools\setup.py %*
if errorlevel 1 goto failed
echo Setup complete. Open play.cmd to start Dijiang Player.
if not defined DIJIANG_NO_PAUSE pause
exit /b 0
:failed
if not defined DIJIANG_NO_PAUSE pause
exit /b 1
