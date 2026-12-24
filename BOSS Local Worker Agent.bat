@echo off
setlocal EnableExtensions
chcp 65001 >nul
title BOSS Local Worker Agent

echo ========================================
echo BOSS Local Worker Agent
echo ========================================
echo.
echo This window starts:
echo   http://127.0.0.1:8790
echo.
echo Keep this window open while using the web page.
echo.

set "ROOT=%~dp0"
if "%ROOT:~-1%"=="\" set "ROOT=%ROOT:~0,-1%"

if not exist "%ROOT%\local_worker.py" (
  echo [ERROR] local_worker.py not found.
  echo [ERROR] Please unzip the full package first, then run this BAT inside boss-auto-apply.
  echo [ERROR] Current BAT folder:
  echo        %ROOT%
  echo.
  echo Do not run this BAT inside the ZIP preview window.
  echo.
  pause
  exit /b 1
)

if not exist "%ROOT%\requirements.txt" (
  echo [ERROR] requirements.txt not found.
  echo [ERROR] Please unzip the full package first, then run this BAT inside boss-auto-apply.
  echo [ERROR] Current BAT folder:
  echo        %ROOT%
  echo.
  pause
  exit /b 1
)

cd /d "%ROOT%"
if errorlevel 1 (
  echo [ERROR] Cannot enter worker folder:
  echo        %ROOT%
  echo.
  pause
  exit /b 1
)

echo [INFO] Worker folder:
echo        %CD%
echo.

set "PY=%CD%\.venv\Scripts\python.exe"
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
  echo [ERROR] Python 3 not found.
  echo [ERROR] Please install Python 3, then run this BAT again.
  echo.
  pause
  exit /b 1
)

if not exist "%PY%" (
  echo [INFO] Creating .venv ...
  %BASE_PY% -m venv "%CD%\.venv"
  if errorlevel 1 (
    echo [ERROR] Failed to create .venv.
    echo [ERROR] Try running this BAT from PowerShell to see details.
    echo.
    pause
    exit /b 1
  )
)

if not exist "%PY%" (
  echo [ERROR] .venv python not found:
  echo        %PY%
  echo.
  pause
  exit /b 1
)

echo [INFO] Checking syntax ...
"%PY%" -B -m py_compile local_worker.py main.py auth.py search.py apply.py
if errorlevel 1 (
  echo [ERROR] Syntax check failed.
  echo.
  pause
  exit /b 1
)

echo [INFO] Checking dependencies ...
"%PY%" -c "import fastapi, uvicorn, pydantic; from local_worker import app" >nul 2>nul
if errorlevel 1 (
  echo [INFO] Installing dependencies ...
  "%PY%" -m pip install --upgrade pip
  if errorlevel 1 (
    echo [ERROR] Failed to upgrade pip.
    echo.
    pause
    exit /b 1
  )
  "%PY%" -m pip install -r requirements.txt
  if errorlevel 1 (
    echo [ERROR] Failed to install requirements.
    echo.
    pause
    exit /b 1
  )
)

"%PY%" -c "import fastapi, uvicorn, pydantic; from local_worker import app" >nul 2>nul
if errorlevel 1 (
  echo [ERROR] Local worker import failed.
  echo [ERROR] Run this command for details:
  echo        "%PY%" -c "from local_worker import app"
  echo.
  pause
  exit /b 1
)

echo [INFO] Checking Chrome/Edge browser ...
"%PY%" -c "from auth import BossAuth; print(BossAuth.find_browser_path())"
if errorlevel 1 (
  echo [WARN] Browser auto-detection failed. The worker can start, but BOSS login cannot open yet.
  echo [WARN] Please install Google Chrome, or set BOSS_CHROME_PATH to chrome.exe / msedge.exe.
  echo [WARN] Common examples:
  echo        setx BOSS_CHROME_PATH "C:\Program Files\Google\Chrome\Application\chrome.exe"
  echo        setx BOSS_CHROME_PATH "C:\Program Files\Microsoft\Edge\Application\msedge.exe"
  echo.
)

echo [INFO] Checking port 8790 ...
"%PY%" -c "import socket,sys; s=socket.socket(); s.settimeout(1); code=s.connect_ex(('127.0.0.1',8790)); s.close(); sys.exit(0 if code==0 else 1)"
if not errorlevel 1 (
  echo [INFO] Port 8790 is already listening. Health:
  curl -s http://127.0.0.1:8790/health
  echo.
  echo [INFO] If status is ok, keep this window open and return to the web page.
  echo.
  pause
  exit /b 0
)

if not exist data mkdir data
set "LOG=%CD%\data\local_worker_agent.log"
echo [%DATE% %TIME%] Starting local worker with "%PY%" > "%LOG%"

echo [INFO] Starting local worker in this window ...
echo [INFO] Wait until you see:
echo        Uvicorn running on http://127.0.0.1:8790
echo.
echo [INFO] Keep this window open, then return to the web page.
echo.
"%PY%" -u local_worker.py
echo.
echo [ERROR] Local worker stopped. See log file:
echo        %LOG%
echo.
pause
exit /b 1
