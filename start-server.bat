@echo off
setlocal
cd /d "%~dp0"
title Foodsup Dispatch Launcher

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv\Scripts\python.exe not found.
  echo Create the venv and install dependencies first:
  echo   python -m venv .venv
  echo   .venv\Scripts\pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)

.venv\Scripts\python.exe scripts\local_launcher.py %*
set "EXIT_CODE=%ERRORLEVEL%"
if not "%EXIT_CODE%"=="0" (
  echo.
  echo [ERROR] Launcher stopped with exit code %EXIT_CODE%.
  pause
)
endlocal & exit /b %EXIT_CODE%
