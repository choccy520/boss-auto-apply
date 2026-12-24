@echo off
setlocal EnableExtensions
chcp 65001 >nul
cd /d "%~dp0"

set SCRIPT=%~dp0start_local_worker.bat
set ICON=%SystemRoot%\System32\shell32.dll,220

if not exist "%SCRIPT%" (
  echo [ERROR] start_local_worker.bat not found:
  echo        %SCRIPT%
  pause
  exit /b 1
)

echo Registering boss-worker:// protocol...
reg add "HKCU\Software\Classes\boss-worker" /ve /d "URL:BOSS Local Worker" /f >nul
reg add "HKCU\Software\Classes\boss-worker" /v "URL Protocol" /d "" /f >nul
reg add "HKCU\Software\Classes\boss-worker\DefaultIcon" /ve /d "%ICON%" /f >nul
reg add "HKCU\Software\Classes\boss-worker\shell\open\command" /ve /d "\"%SCRIPT%\"" /f >nul

if errorlevel 1 (
  echo [ERROR] Protocol registration failed.
  pause
  exit /b 1
)

echo [OK] Registered boss-worker://start
echo You can now click "启动本机 Worker" in the SaaS page.
pause
