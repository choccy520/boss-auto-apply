#!/bin/zsh
# 一键登录后投递：顺序执行，登录完成后再开始投递

cd "$(dirname "$0")"

# 本地私密配置（API Key 等），已被 .gitignore 排除
if [ -f .env.local.sh ]; then
  source .env.local.sh
fi

export BOSS_AI_PROVIDER=openai_compatible
export BOSS_QWEN_BASE_URL=https://open.bigmodel.cn/api/paas/v4
export BOSS_QWEN_MODEL=glm-4-flash
export BOSS_AI_REPLY=1
export BOSS_COOKIE_FALLBACK=1

if [ -z "${BOSS_QWEN_API_KEY:-}" ]; then
  echo "❌ 未配置 BOSS_QWEN_API_KEY"
  echo "   请执行: cp .env.local.example.sh .env.local.sh 并填入 API Key"
  exit 1
fi

PY="./.venv/bin/python"

echo "======================================"
echo "BOSS 自动投递 - 先扫码登录"
echo "======================================"
echo ""
echo "Step 1: 打开 BOSS 登录页，请扫码..."
echo ""

# 登录（同步，等待扫码完成）
"$PY" -u main.py --login
LOGIN_EXIT=$?

if [ $LOGIN_EXIT -ne 0 ]; then
  echo "❌ 登录失败，退出"
  exit 1
fi

echo ""
echo "✅ 登录成功！3秒后开始自动投递..."
sleep 3

echo ""
echo "Step 2: 开始自动投递..."
echo ""

# 投递（同步，在同一个 shell 里复用 Chrome profile）
exec "$PY" -u main.py --run
