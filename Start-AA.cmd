@echo off
rem AA-CLI.pyw and this terminal share the same environment and setup checks.
setlocal
cd /d "%~dp0"
rem Keep run recordings next to this checkout even when started from a shortcut.
set "AA_REPORT_DIR=%CD%\reports"
if not exist ".venv\Scripts\python.exe" goto create_env
if not exist ".venv\Scripts\pythonw.exe" goto create_env
".venv\Scripts\python.exe" -I aa_cli\launcher.py
if errorlevel 1 goto failure
goto run
:create_env
rem Only a new environment needs the Windows Python launcher.
where py >nul 2>&1
if errorlevel 1 goto no_launcher
py -3 -I aa_cli\launcher.py
if errorlevel 1 goto failure
:run
rem Pass the original arguments through so the Python entry point owns option parsing.
if /i "%~1"=="--gui" goto gui
".venv\Scripts\python.exe" -m aa_cli %*
if errorlevel 1 goto failure
exit /b 0
:gui
rem Check Tk in this console first so import errors stay visible before pythonw starts.
".venv\Scripts\python.exe" -c "import tkinter, aa_cli.gui.app"
if errorlevel 1 goto no_gui
start "" ".venv\Scripts\pythonw.exe" -m aa_cli %*
if errorlevel 1 goto failure
exit /b 0
:no_gui
echo The desktop app needs Python with Tcl/Tk. Check the error above or run Start-AA.cmd for the CLI.
goto failure
:no_launcher
echo Install Python 3.11 or newer with the Windows py launcher, then reopen this file.
:failure
pause
exit /b 1
