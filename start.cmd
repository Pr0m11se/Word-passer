@echo off
setlocal
cd /d "%~dp0"
set "bundled=%USERPROFILE%\.cache\codex-runtimes\codex-primary-runtime\dependencies\python\python.exe"
for %%P in (py "%bundled%" python) do (
    %%P -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
    if not errorlevel 1 (
        %%P -X utf8 server.py --open
        if errorlevel 1 pause
        exit /b
    )
)
echo Python 3.10+ required. Please install Python and add it to PATH.
pause
