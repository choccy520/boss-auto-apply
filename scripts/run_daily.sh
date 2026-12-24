#!/bin/bash
# launchd 每日定时调用入口 — 不要直接 cron，macOS 推荐 launchd
# 行为：cd 项目目录 → 加载本地私密环境变量 → 激活 venv → 前置自检 → 跑 50 单 → 日志按日期落到 logs/
# 2026-07-06: 新增 doctor 前置自检 + 异常退出飞书告警
# 2026-12-24: 注释与实现对齐（实际 --limit 50）；新增 .env.local.sh 加载

set -u
# 项目根目录由脚本自身位置推导，换机器/换路径都不用改这里
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR" || exit 1

mkdir -p logs
LOG_FILE="logs/daily_$(date +%Y%m%d).log"

{
  echo "============================================"
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] launchd 触发，开始投递"
  echo "PWD=$(pwd)"
  echo "PATH=$PATH"
  echo "============================================"

  # 本地私密环境变量（API Key / 飞书频道），已被 .gitignore 排除
  if [ -f .env.local.sh ]; then
    # shellcheck disable=SC1091
    source .env.local.sh
  fi

  # 激活 venv
  # shellcheck disable=SC1091
  source .venv/bin/activate

  # === 前置自检 ===
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] 运行 doctor 自检..."
  python main.py --doctor
  DOCTOR_EXIT=$?
  if [ "$DOCTOR_EXIT" -ne 0 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ⚠ doctor 自检失败 (exit=$DOCTOR_EXIT)，发送飞书告警并跳过投递"
    python -c "
from notify_feishu import notify
notify('🔴 BOSS每日任务自检失败，跳过投递。请检查登录态/配置。')
" 2>/dev/null || true
    exit 1
  fi
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] ✅ doctor 自检通过"

  # 主流程：每天最多 50 单（config.yaml 的 limits.daily_max=60 也会兜底），到达上限自动停
  python main.py --run --limit 50
  EXIT_CODE=$?

  # === 异常退出飞书告警 ===
  if [ "$EXIT_CODE" -ne 0 ]; then
    echo "[$(date '+%Y-%m-%d %H:%M:%S')] ❌ 投递异常退出 (exit=$EXIT_CODE)，发送飞书告警"
    python -c "
from notify_feishu import notify
notify('🔴 BOSS每日投递异常退出(exit=$EXIT_CODE)，请查看日志。')
" 2>/dev/null || true
  fi

  echo "============================================"
  echo "[$(date '+%Y-%m-%d %H:%M:%S')] 退出码 $EXIT_CODE"
  echo "============================================"
  exit "$EXIT_CODE"
} >> "$LOG_FILE" 2>&1
