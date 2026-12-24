#!/bin/bash
set -e
# 项目根目录由脚本自身位置推导，换机器/换路径都不用改这里
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

echo "=== [1/4] plist 语法 ==="
plutil -lint ~/Library/LaunchAgents/com.vera.boss-auto-apply.plist && echo "OK"
plutil -lint ~/Library/LaunchAgents/com.vera.boss-daily-apply.plist && echo "OK"

echo ""
echo "=== [2/4] reload launchd ==="
launchctl unload ~/Library/LaunchAgents/com.vera.boss-auto-apply.plist 2>/dev/null || true
launchctl load -w ~/Library/LaunchAgents/com.vera.boss-auto-apply.plist
echo "load exit=$?"
launchctl unload ~/Library/LaunchAgents/com.vera.boss-daily-apply.plist 2>/dev/null || true
launchctl load -w ~/Library/LaunchAgents/com.vera.boss-daily-apply.plist
echo "load exit=$?"
launchctl list | grep boss

echo ""
echo "=== [3/4] 手动触发验证 ==="
launchctl start com.vera.boss-auto-apply
sleep 8
LOG="logs/daily_$(date +%Y%m%d).log"
if [ -f "$LOG" ]; then
    echo "--- log (头25行) ---"
    head -25 "$LOG"
else
    echo "日志未生成，查看 launchd.err.log："
    cat logs/launchd.err.log 2>/dev/null || echo "(无 err log)"
fi

echo ""
echo "=== [4/4] 重启 saas_api + local_worker ==="
pkill -f "uvicorn saas_api" 2>/dev/null || true
pkill -f "local_worker.py" 2>/dev/null || true
sleep 2

nohup .venv/bin/uvicorn saas_api:app --host 0.0.0.0 --port 8787 --log-level info \
    > logs/saas_api.log 2>&1 &
echo "saas_api PID=$!"

nohup .venv/bin/python local_worker.py \
    > logs/local_worker.log 2>&1 &
echo "local_worker PID=$!"

sleep 3
echo ""
echo "=== alive check ==="
pgrep -fl "uvicorn saas_api\|local_worker" | grep -v grep || echo "(没找到进程，检查日志)"
echo ""
echo "=== 全部完成 ==="
