#!/bin/zsh
# ============================================================
# 本地私密环境变量模板 —— 复制为 .env.local.sh 后填入真实值
#   cp .env.local.example.sh .env.local.sh
# .env.local.sh 已被 .gitignore 排除，不要提交
# ============================================================

# ── AI 回复服务（阿里云百炼，OpenAI 兼容接口）──
# 在阿里云百炼控制台「API-KEY 管理」生成
export BOSS_QWEN_API_KEY=填入你的APIKey

# ── 以下为可选覆盖项，一般不用改 ──
# export BOSS_AI_PROVIDER=openai_compatible
# export BOSS_QWEN_BASE_URL=https://open.bigmodel.cn/api/paas/v4
# export BOSS_QWEN_MODEL=glm-4-flash
# export BOSS_AI_REPLY=1
# export BOSS_COOKIE_FALLBACK=1
# export BOSS_PROFILE_NAME=chrome_profile_sunny
# export BOSS_DAILY_TOTAL_MAX=60
