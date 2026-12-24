#!/bin/zsh
# BOSS 投递启动脚本（sunny profile）— 环境变量在此固化，任何调用方式都不会丢失
# 用法: ./start_sunny_apply.sh
set -e
cd "$(dirname "$0")"

export BOSS_PROFILE_NAME=chrome_profile_sunny
export BOSS_COOKIE_FALLBACK=1
export BOSS_AI_PROVIDER=openai_compatible
# AI 服务默认走智谱 GLM（open.bigmodel.cn，OpenAI 兼容协议）。
# 若 .env.local.sh 里配的是旧变量名 BOSS_QWEN_*，这里同步到新名，旧配置不失效。
if [ -n "${BOSS_QWEN_BASE_URL:-}" ] && [ -z "${BOSS_AI_BASE_URL:-}" ]; then
  export BOSS_AI_BASE_URL="$BOSS_QWEN_BASE_URL"
fi
if [ -n "${BOSS_QWEN_MODEL:-}" ] && [ -z "${BOSS_AI_MODEL:-}" ]; then
  export BOSS_AI_MODEL="$BOSS_QWEN_MODEL"
fi
export BOSS_AI_BASE_URL="${BOSS_AI_BASE_URL:-https://open.bigmodel.cn/api/paas/v4}"
export BOSS_AI_MODEL="${BOSS_AI_MODEL:-glm-4-flash}"
export BOSS_AI_REPLY=1
# 每日总量上限：绝不超 60，远离 BOSS 沟通限流线（约150）
export BOSS_DAILY_TOTAL_MAX=60

# 本地私密配置（API Key 等），已被 .gitignore 排除
if [ -f .env.local.sh ]; then
  source .env.local.sh
fi
if [ -z "${BOSS_AI_API_KEY:-}" ] && [ -z "${BOSS_QWEN_API_KEY:-}" ]; then
  echo "❌ 未配置 BOSS_AI_API_KEY" >&2
  echo "   请执行: cp .env.local.example.sh .env.local.sh 并填入 API Key" >&2
  exit 1
fi

PY="./.venv/bin/python"

# 日志目录（新机 clone 后 logs/ 不存在，重定向会失败）
mkdir -p logs data

# 清理残留端口
lsof -ti:9333 2>/dev/null | xargs kill -9 2>/dev/null || true
sleep 1

LOG="logs/sunny_run_$(date +%Y%m%d_%H%M).log"
exec "$PY" -u main.py --run > "$LOG" 2>&1
