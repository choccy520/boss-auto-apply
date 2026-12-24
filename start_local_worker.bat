@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set "PY=%~dp0.venv\Scripts\python.exe"
set "BASE_PY="
if not exist "%PY%" (
  py -3 -V >nul 2>nul
  if not errorlevel 1 set "BASE_PY=py -3"
)
if not exist "%PY%" if not defined BASE_PY (
  python -V >nul 2>nul
  if not errorlevel 1 set "BASE_PY=python"
)
if not exist "%PY%" if not defined BASE_PY (
  echo [ERROR] Python not found. Install Python 3 first.
  pause
  exit /b 1
)
if not exist "%PY%" (
  echo [INFO] Creating local virtual environment...
  %BASE_PY% -m venv "%~dp0.venv"
  if errorlevel 1 (
    echo [ERROR] Failed to create .venv. Run this command to see the direct error:
    echo        %BASE_PY% -m venv "%~dp0.venv"
    pause
    exit /b 1
  )
)
if not exist "%PY%" (
  echo [ERROR] .venv Python was not created at:
  echo        %PY%
  pause
  exit /b 1
)

echo ========================================
echo BOSS Local Worker Agent
echo.
echo This starts the user-local execution service on:
echo   http://127.0.0.1:8790
echo.
echo Keep this window open while using the public SaaS page.
echo ========================================
echo.

"%PY%" -B -m py_compile local_worker.py main.py auth.py search.py apply.py
if errorlevel 1 (
  echo [ERROR] Syntax check failed.
  pause
  exit /b 1
)

echo [INFO] Checking local worker dependencies...
"%PY%" -c "import fastapi, uvicorn, pydantic; from local_worker import app" >nul 2>nul
if errorlevel 1 (
  echo [INFO] Missing packages detected. Installing requirements...
  "%PY%" -m pip install --upgrade pip
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [ERROR] Failed to install requirements.
    pause
    exit /b 1
  )
  "%PY%" -c "import fastapi, uvicorn, pydantic; from local_worker import app" >nul 2>nul
  if errorlevel 1 (
    echo [ERROR] Local worker import check failed after dependency install.
    echo [ERROR] Run this command to see the direct error:
    echo        "%PY%" -c "from local_worker import app"
    pause
    exit /b 1
  )
)

echo [INFO] Checking whether 127.0.0.1:8790 is already in use...
"%PY%" -c "import socket,sys; s=socket.socket(); s.settimeout(1); code=0 if s.connect_ex(('127.0.0.1',8790)) else 1; s.close(); sys.exit(code)"
if errorlevel 1 (
  echo [INFO] Port 8790 is already listening. Existing worker health:
  curl -s http://127.0.0.1:8790/health
  echo.
  echo [INFO] If the health response says status ok, keep this existing worker and return to the SaaS page.
  echo [INFO] If it is not the BOSS worker, close the process using port 8790 and run this script again.
  pause
  exit /b 0
)

echo [INFO] Starting local worker on 127.0.0.1:8790 ...
if not exist data mkdir data
set "LOG=%~dp0data\local_worker_agent.log"
echo [%DATE% %TIME%] Starting local worker with "%PY%" > "%LOG%"
start "BOSS Local Worker Agent Server" /b cmd /c ""%PY%" -u local_worker.py >> "%LOG%" 2>&1"

echo [INFO] Waiting for health check...
set HEALTH_OK=
for /L %%i in (1,1,20) do (
  curl -fsS http://127.0.0.1:8790/health >nul 2>nul
  if not errorlevel 1 (
    set HEALTH_OK=1
    goto HEALTH_READY
  )
  timeout /t 1 /nobreak >nul
)

:HEALTH_READY
if not defined HEALTH_OK (
  echo [ERROR] Local worker did not become healthy within 20 seconds.
  echo [ERROR] Last startup log lines:
  powershell -NoProfile -ExecutionPolicy Bypass -Command "if (Test-Path '%LOG%') { Get-Content '%LOG%' -Tail 80 }"
  echo [ERROR] Run this command to see the direct startup error:
  echo        "%PY%" -u local_worker.py
  pause
  exit /b 1
)

echo [OK] Local worker is ready:
curl -s http://127.0.0.1:8790/health
echo.
echo [INFO] Keep this window open while using the public SaaS page.
echo [INFO] Press Ctrl+C to stop the local worker.
echo.

:KEEP_OPEN
timeout /t 3600 /nobreak >nul
goto KEEP_OPEN
