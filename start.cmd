@echo off
rem Starts the platform on this computer only: http://localhost:8000
cd /d "%~dp0"
set PYTHONUTF8=1
if not exist .venv\Scripts\python.exe (
  py -3 -m venv .venv || python -m venv .venv || goto failed
  .venv\Scripts\python.exe -m pip install -r requirements.lock || goto failed
)
.venv\Scripts\python.exe run_local.py %*
if errorlevel 1 goto failed
exit /b 0
:failed
echo.
echo The platform did not start. See the message above.
pause
exit /b 1
