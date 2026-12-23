@echo off
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  echo VERO: runtime .venv not found. Run setup.bat first.
  pause
  exit /b 1
)
if not exist "logs" mkdir "logs"
".venv\Scripts\python.exe" -m app.main 2>>"logs\run.log"
if errorlevel 1 (
  echo.
  echo VERO failed to start. See logs\run.log for details.
  pause
)
