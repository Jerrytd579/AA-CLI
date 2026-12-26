@echo off
setlocal
cd /d "%~dp0"
set "session=%~1"
if not defined session for /f "delims=" %%f in ('dir /b /o-d "reports\AA-Run-*.zip" 2^>nul') do if not defined session set "session=reports\%%f"
if not defined session (
  echo No recording found. Drag an AA-Run ZIP onto Replay-Run.cmd.
  pause
  exit /b 1
)
echo Offline replay. No Roblox input will be sent.
call Start-AA.cmd --replay "%session%"
pause
