@echo off
REM 专用调试用 Chrome 实例：非默认 user-data-dir，不触发 "Allow remote debugging" 弹窗
REM 用法：双击即可。首次启动后在新窗口登录目标站点，之后长期免授权。
setlocal
set "CHROME=C:\Program Files\Google\Chrome\Application\chrome.exe"
set "PROFILE=C:\Users\Administrats\ChromeCDP"
set "PORT=9222"

if not exist "%CHROME%" (
  echo [ERROR] Chrome not found at %CHROME%
  pause
  exit /b 1
)

REM 检查端口是否已被别的实例占用（例如日常 Chrome 已开调试端口）
netstat -ano | findstr /R /C:"LISTENING.*:%PORT% " >nul 2>&1
if not errorlevel 1 (
  echo [WARN] Port %PORT% already in use - close the other Chrome instance first.
  netstat -ano | findstr /R /C:"LISTENING.*:%PORT% "
  pause
  exit /b 1
)

echo [INFO] Starting Chrome with profile: %PROFILE%
start "" "%CHROME%" ^
  --user-data-dir="%PROFILE%" ^
  --remote-debugging-port=%PORT% ^
  --remote-allow-origins=* ^
  --no-first-run ^
  --no-default-browser-check ^
  --restore-last-session
