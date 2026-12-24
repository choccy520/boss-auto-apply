#!/bin/zsh
# 每日自动投递脚本 — 由 launchd 在早 9:00 触发
# 目标：每天投满 60 份，不足自动补投

# 项目根目录由脚本自身位置推导，换机器/换路径都不用改这里
DIR="$(cd "$(dirname "$0")/.." && pwd)"
LOG_DIR="$DIR/data/scheduler_logs"
mkdir -p "$LOG_DIR"

DATE=$(date +"%Y-%m-%d")
LOG="$LOG_DIR/daily_$DATE.log"
TARGET=60
MAX_ROUNDS=5  # 最多补投轮次，防止死循环

echo "==============================" >> "$LOG"
echo "⏰ 定时投递启动 $(date '+%Y-%m-%d %H:%M:%S')  目标: ${TARGET} 份" >> "$LOG"
echo "==============================" >> "$LOG"

# 检查登录态（Chrome 是否在线）
if ! lsof -ti :9333 > /dev/null 2>&1; then
    echo "⚠ Chrome 未运行，尝试检查登录态..." >> "$LOG"
fi

cd "$DIR"

# 本地私密环境变量（API Key / 飞书频道），已被 .gitignore 排除
if [ -f "$DIR/.env.local.sh" ]; then
  source "$DIR/.env.local.sh"
fi

# 统计今日成功投递数
# 用项目 venv 的 python，并让异常显式失败——否则统计恒为 0 会触发无限补投循环
count_today() {
    "$DIR/.venv/bin/python" - <<'EOF'
import csv, datetime
today = datetime.date.today().strftime("%Y-%m-%d")
count = 0
try:
    with open("data/jobs_log.csv", encoding="utf-8") as f:
        for row in csv.reader(f):
            if len(row) > 5 and row[0].startswith(today) and row[5] == "success":
                count += 1
except FileNotFoundError:
    # 还没有投递记录，当作 0 份，正常
    count = 0
print(count)
EOF
}

ROUND=0
while true; do
    ROUND=$((ROUND + 1))
    CURRENT=$(count_today)
    
    echo "" >> "$LOG"
    echo "--- 第 ${ROUND} 轮  已成功: ${CURRENT} 份 ---  $(date '+%H:%M:%S')" >> "$LOG"
    
    if [ "$CURRENT" -ge "$TARGET" ]; then
        echo "🎉 已达到目标 ${TARGET} 份，停止投递" >> "$LOG"
        break
    fi
    
    if [ "$ROUND" -gt "$MAX_ROUNDS" ]; then
        echo "⚠ 已跑 ${MAX_ROUNDS} 轮仍未达标（当前 ${CURRENT} 份），停止" >> "$LOG"
        break
    fi
    
    REMAIN=$((TARGET - CURRENT))
    echo "  还差 ${REMAIN} 份，继续投递..." >> "$LOG"
    
    # 每轮最多扫 300 个候选。
    # 注意：main.py 内部取 min(daily_max, limit)，config.yaml 的 limits.daily_max=60
    # 会把实际投递量截到 60，因此 --limit 300 并不代表一轮能投 300 份。
    "$DIR/.venv/bin/python" main.py --run --limit 300 >> "$LOG" 2>&1
    
    # 每轮之间休息 60 秒，降低风控风险
    CURRENT_AFTER=$(count_today)
    if [ "$CURRENT_AFTER" -ge "$TARGET" ]; then
        echo "🎉 已达到目标 ${TARGET} 份，停止投递" >> "$LOG"
        break
    fi
    
    if [ "$ROUND" -lt "$MAX_ROUNDS" ]; then
        echo "  本轮结束，等待 60 秒后继续..." >> "$LOG"
        sleep 60
    fi
done

FINAL=$(count_today)
echo "" >> "$LOG"
echo "==============================" >> "$LOG"
echo "✅ 今日最终投递: ${FINAL} 份  $(date '+%Y-%m-%d %H:%M:%S')" >> "$LOG"
echo "==============================" >> "$LOG"
