@echo off
setlocal EnableExtensions
chcp 65001 >nul
title BOSS Worker Diagnose

echo ========================================
echo BOSS Local Worker Agent Diagnose
echo ========================================
echo.

echo [1] 当前目录:
echo     %CD%
echo.

echo [2] BAT 所在目录:
echo     %~dp0
echo.

echo [3] 检查项目文件:
if exist "%~dp0local_worker.py" (
  echo     OK: local_worker.py exists beside this BAT.
) else (
  echo     MISSING: %~dp0local_worker.py
)
if exist "%~dp0requirements.txt" (
  echo     OK: requirements.txt exists beside this BAT.
) else (
  echo     MISSING: %~dp0requirements.txt
)
echo.

echo [4] 检查 Python:
py -3 -V
if errorlevel 1 python -V
echo.

echo [5] 检查 8790 端口:
netstat -ano | findstr :8790
if errorlevel 1 echo     8790 没有进程监听。
echo.

echo [6] 检查 health:
curl http://127.0.0.1:8790/health
echo.
echo.

echo [7] 最近 worker 日志:
if exist "%~dp0data\local_worker_agent.log" (
  powershell -NoProfile -ExecutionPolicy Bypass -Command "Get-Content '%~dp0data\local_worker_agent.log' -Tail 80"
) else (
  echo     没有找到 %~dp0data\local_worker_agent.log
)
echo.

echo 请把这个窗口截图发给我。
pause
