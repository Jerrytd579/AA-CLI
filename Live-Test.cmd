@echo off
rem This is the live test entry point. The Python worker owns the stop key and recording.
setlocal
cd /d "%~dp0"
echo AA CLI - Planet Greenie Infinite, one live match.
echo This controls the mouse and keyboard. Press F8 at any time to stop.
echo A local replay ZIP will contain images of the game area, including visible chat.
echo It stays in the reports folder. Nothing is uploaded.
echo Preparing AA CLI. The first launch can take a few minutes to install dependencies.
echo After setup you have five seconds to bring the Roblox lobby to the front.
call Start-AA.cmd --test-live "Planet Greenie Infinite"
echo.
if exist "reports" echo The recordings are in "%CD%\reports".
pause
