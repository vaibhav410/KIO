@echo off
rem KIO on your phone: same two dev servers, but reachable from other devices on this Wi-Fi.
rem
rem Three things have to line up or the site loads and every API call fails:
rem   1. both servers must listen on 0.0.0.0, not 127.0.0.1
rem   2. the browser on the phone must call the API by LAN IP, not "localhost" (which would
rem      mean the phone itself)
rem   3. the backend must accept that origin for CORS and for the Clerk session
rem This script works all three out from your current Wi-Fi address.
setlocal EnableDelayedExpansion
set ROOT=%~dp0

if not exist "%ROOT%backend\.venv\Scripts\python.exe" (
  echo [KIO] backend\.venv not found. See README.
  pause
  exit /b 1
)

rem ---- find the Wi-Fi IPv4 address ------------------------------------------------------
for /f "tokens=* usebackq" %%i in (`powershell -NoProfile -Command ^
  "(Get-NetIPAddress -AddressFamily IPv4 | Where-Object { $_.IPAddress -notlike '127.*' -and $_.IPAddress -notlike '169.254.*' -and $_.InterfaceAlias -notlike '*Loopback*' } | Sort-Object { if ($_.InterfaceAlias -like '*Wi-Fi*') { 0 } else { 1 } } | Select-Object -First 1 -ExpandProperty IPAddress)"`) do set LANIP=%%i

if "%LANIP%"=="" (
  echo [KIO] Could not find a LAN IP address. Are you connected to Wi-Fi?
  pause
  exit /b 1
)

set FRONT=http://%LANIP%:3000
set API=http://%LANIP%:8000

echo.
echo   ================================================================
echo     Open this on your phone ^(same Wi-Fi^):   %FRONT%
echo     API:                                     %API%/healthz
echo   ================================================================
echo.
echo   If the phone cannot reach it, allow Node and Python through
echo   Windows Firewall, then re-run this file.
echo.
echo   GITHUB: connect it once on the DESKTOP at http://localhost:3000.
echo   The token is stored per account on the backend, so the phone is
echo   then already connected - there is nothing to do on the phone.
echo.
echo   ^(Only if you want to run the GitHub authorization from the phone
echo   itself: set your OAuth App's Authorization callback URL to
echo   %API%/api/auth/github/callback and start this with
echo   GITHUB_REDIRECT_URI set to the same value. An OAuth App allows
echo   one callback URL, so localhost would stop working.^)
echo.

rem ---- backend: listen on every interface, trust the phone's origin ----------------------
start "KIO backend :8000 (LAN)" cmd /k "cd /d "%ROOT%backend" && set CORS_EXTRA_ORIGINS=%FRONT%&& set FRONTEND_URL=http://localhost:3000&& .venv\Scripts\python.exe -m uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload"

rem ---- frontend: same, and point the browser at the API by IP ---------------------------
start "KIO frontend :3000 (LAN)" cmd /k "cd /d "%ROOT%frontend" && set NEXT_PUBLIC_API_URL=%API%&& npm run dev -- --hostname 0.0.0.0"

echo [KIO] two windows opened. Close them to stop the servers.
endlocal
