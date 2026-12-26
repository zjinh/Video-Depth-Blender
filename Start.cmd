@echo off
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
  ".venv\Scripts\python.exe" run.py %*
) else (
  py -3 run.py %*
)
set "result=%errorlevel%"
if not "%result%"=="0" pause
exit /b %result%
