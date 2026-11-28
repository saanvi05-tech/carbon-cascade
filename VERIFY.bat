@echo off
setlocal
cd /d "%~dp0"
if not exist "venv\Scripts\python.exe" (
  echo Virtual environment not found. Create venv and install requirements.txt first.
  pause
  exit /b 1
)
"venv\Scripts\python.exe" "verify_project.py"
if errorlevel 1 (
  echo.
  echo Carbon Cascade verification failed. See the FAIL lines above.
  pause
)
