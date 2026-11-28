@echo off
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0start_site.ps1"
if errorlevel 1 (
  echo.
  echo Carbon Cascade could not start. See the message above.
  pause
)
