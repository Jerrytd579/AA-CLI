@echo off
rem Use the common setup and add the option that opens the desktop companion.
setlocal
cd /d "%~dp0"
call "%~dp0Start-AA.cmd" --gui %*
exit /b %errorlevel%
