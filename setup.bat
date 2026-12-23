@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>&1
if %errorlevel%==0 (
  set "VERO_PY=py -3"
) else (
  set "VERO_PY=python"
)

if not exist ".venv\Scripts\python.exe" (
  %VERO_PY% -m venv .venv
  if errorlevel 1 goto :failed
)

".venv\Scripts\python.exe" -m pip install --upgrade pip
if errorlevel 1 goto :failed
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :failed

if not exist "models" mkdir "models"
if not exist "downloads" mkdir "downloads"
if not exist "logs" mkdir "logs"

echo.
echo VERO AI setup complete.
echo Add the model files described in MODELS.md, then run run.bat.
pause
exit /b 0

:failed
echo.
echo VERO AI setup failed. Check that Python 3.10 or newer is installed.
pause
exit /b 1
