@echo off
setlocal
cd /d "%~dp0"
title ChrisDispatch Launcher

echo ============================================
echo   ChrisDispatch - one-click local launcher
echo ============================================
echo.

if not exist ".venv\Scripts\python.exe" (
  echo [ERROR] .venv\Scripts\python.exe not found.
  echo Create the venv and install dependencies first:
  echo   python -m venv .venv
  echo   .venv\Scripts\pip install -r requirements.txt
  echo.
  pause
  exit /b 1
)

set "PORT=18000"
set "URL=http://127.0.0.1:%PORT%"
.venv\Scripts\python.exe -c "import json,sys,urllib.request; data=json.load(urllib.request.urlopen('%URL%/api/health',timeout=2)); sys.exit(0 if data.get('status')=='ok' else 1)" >nul 2>&1
if not errorlevel 1 (
  echo [INFO] ChrisDispatch is already running at %URL%
  if not defined NO_BROWSER start "" "%URL%"
  exit /b 0
)

rem Ensure web\dist is fresh: rebuild only if missing or stale vs source.
rem Best-effort (needs npm); never hard-fails the launch. See scripts\ensure_web_build.py.
.venv\Scripts\python.exe scripts\ensure_web_build.py

rem Start the prepared local container, or use the supplied OSRM service URL.
if not defined CHRISDISPATCH_OSRM_URL set "CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000"
.venv\Scripts\python.exe scripts\start_osrm.py
if errorlevel 1 echo [WARN] Starting ChrisDispatch with geometric fallback available.

.venv\Scripts\python.exe -c "import socket,sys; s=socket.socket(); sys.exit(0 if s.connect_ex(('127.0.0.1',18000))!=0 else 1)" >nul 2>&1
if errorlevel 1 (
  echo [ERROR] Port 18000 is occupied by another process. Stop it before starting ChrisDispatch.
  pause
  exit /b 1
)
echo   URL : %URL%
echo   Stop: press Ctrl+C or close this window
echo.

rem Open the browser ~2s after launch (set NO_BROWSER=1 to skip, e.g. headless).
if not defined NO_BROWSER start "" /b cmd /c "ping -n 3 127.0.0.1 >nul & start %URL%"

rem Launch on the fixed local port so UI, CLI and Agent share one instance.
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%

echo.
echo Service stopped.
pause
endlocal
