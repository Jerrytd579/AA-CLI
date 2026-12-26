@echo off
setlocal
cd /d "%~dp0"
call "%~dp0Start-AA.cmd" --gui %*
exit /b %errorlevel%
