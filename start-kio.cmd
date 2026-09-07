@echo off
rem KIO local dev launcher: opens the backend and the frontend in two windows that stay open.
rem Close a window (or Ctrl+C inside it) to stop that server. Re-run this file to restart.
setlocal
set ROOT=%~dp0

if not exist "%ROOT%backend\.venv\Scripts\python.exe" (
  echo [KIO] backend\.venv not found. Create it first:  cd backend ^&^& py -3.12 -m venv .venv ^&^& .venv\Scripts\pip install -e .[dev]
  pause
  exit /b 1
)
if not exist "%ROOT%frontend\node_modules" (
  echo [KIO] frontend\node_modules not found. Run:  cd frontend ^&^& npm install
  pause
  exit /b 1
)

echo [KIO] starting backend on http://127.0.0.1:8000 ...
start "KIO backend :8000" cmd /k "cd /d "%ROOT%backend" && .venv\Scripts\python.exe -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload"

echo [KIO] starting frontend on http://localhost:3000 ...
start "KIO frontend :3000" cmd /k "cd /d "%ROOT%frontend" && npm run dev"

echo [KIO] both windows opened. Health: http://127.0.0.1:8000/healthz   App: http://localhost:3000
endlocal
