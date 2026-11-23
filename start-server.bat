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

rem Ensure web\dist is fresh: rebuild only if missing or stale vs source.
rem Best-effort (needs npm); never hard-fails the launch. See scripts\ensure_web_build.py.
.venv\Scripts\python.exe scripts\ensure_web_build.py

rem Start the prepared local container, or use the supplied OSRM service URL.
if not defined CHRISDISPATCH_OSRM_URL set "CHRISDISPATCH_OSRM_URL=http://127.0.0.1:5000"
.venv\Scripts\python.exe scripts\start_osrm.py
if errorlevel 1 echo [WARN] Starting ChrisDispatch with geometric fallback available.

rem Pick an idle port, avoiding common/major ports (scripts\free_port.py).
set "PORT="
for /f "delims=" %%p in ('.venv\Scripts\python.exe scripts\free_port.py') do set "PORT=%%p"
if not defined PORT (
  echo [ERROR] Could not find a free port.
  pause
  exit /b 1
)

set "URL=http://127.0.0.1:%PORT%"
echo   URL : %URL%
echo   Stop: press Ctrl+C or close this window
echo.

rem Open the browser ~2s after launch (set NO_BROWSER=1 to skip, e.g. headless).
if not defined NO_BROWSER start "" /b cmd /c "ping -n 3 127.0.0.1 >nul & start %URL%"

rem Launch on the chosen port. uvicorn is invoked directly so app code is untouched.
.venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port %PORT%

echo.
echo Service stopped.
pause
endlocal
