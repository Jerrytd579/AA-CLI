@echo off
rem The other launchers call this one so every mode uses the same Python environment.
setlocal
cd /d "%~dp0"
rem Keep run recordings next to this checkout even when started from a shortcut.
set "AA_REPORT_DIR=%CD%\reports"
if not exist ".venv\Scripts\python.exe" goto create_env
rem Compare installed metadata with the source version before deciding to install.
".venv\Scripts\python.exe" -c "import importlib.metadata as m, sys; from aa_cli import __version__; sys.exit(m.version('aa-observer-cli') != __version__)" 2>nul
if not errorlevel 1 goto run
goto install
:create_env
rem Only a new environment needs the Windows Python launcher.
where py >nul 2>&1
if errorlevel 1 goto no_launcher
py -3 -c "import sys; sys.exit(sys.version_info < (3, 11))"
if errorlevel 1 goto no_launcher
py -3 -m venv .venv
if errorlevel 1 goto failure
:install
".venv\Scripts\python.exe" -m pip install .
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
