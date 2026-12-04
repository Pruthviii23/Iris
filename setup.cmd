@echo off
rem Double-click to set up Iris. Safe to run again any time.
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
echo.
pause
