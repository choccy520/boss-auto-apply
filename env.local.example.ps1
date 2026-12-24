# ============================================================
# 本地私密环境变量模板 —— 复制为 .env.local.ps1 后填入真实值
#   cp env.local.example.ps1 .env.local.ps1
# .env.local.ps1 已被 .gitignore 排除，不要提交
#
# Python 代码通过 candidate_profile._load_local_ps_env() 解析本文件，
# 只认 `$env:NAME = "值"` 这种写法（双引号或单引号都行）。
# ============================================================

# ── AI 服务（智谱 GLM，OpenAI 兼容接口）──
# 在智谱开放平台 bigmodel.cn「API-KEY 管理」生成
$env:BOSS_AI_REPLY = "1"
$env:BOSS_RAG_ENABLE = "1"
$env:BOSS_AI_PROVIDER = "openai_compatible"
$env:BOSS_AI_BASE_URL = "https://open.bigmodel.cn/api/paas/v4"
$env:BOSS_AI_API_KEY = "replace-with-your-api-key"
$env:BOSS_AI_MODEL = "glm-4-flash"

$env:BOSS_CODEX_BIN = "codex"
# Optional: set one of these if you want a specific local Codex profile/model for fallback.
# $env:BOSS_CODEX_PROFILE = "gpt"
# $env:BOSS_CODEX_MODEL = "gpt-5.5"

# ── 飞书通知（可选，不配则不推送）──
# 目标频道 chat_id；也可在 .env.local.sh 里配同名变量
# $env:FEISHU_HOME_CHANNEL = "oc_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"
# $env:BOSS_FEISHU_CHAN = "oc_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"

# ── 候选人画像 ──
# 这些字段会被 AI 拿去回答 HR 的提问，也会进 RAG 检索上下文。
# 缺了不影响启动，但 AI 回复会变成占位符。
$env:BOSS_CANDIDATE_NAME = "replace-with-your-name"
$env:BOSS_CANDIDATE_PHONE = "replace-with-your-phone"
$env:BOSS_CANDIDATE_EMAIL = "replace-with-your-email"
$env:BOSS_CANDIDATE_CITY = "深圳"
$env:BOSS_CANDIDATE_EXPERIENCE = "replace-with-your-years-of-experience"
$env:BOSS_CANDIDATE_EDUCATION = "replace-with-your-education"
$env:BOSS_CANDIDATE_SCHOOL = "replace-with-your-school"
$env:BOSS_CANDIDATE_MAJOR = "replace-with-your-major"
$env:BOSS_CANDIDATE_GRAD_YEAR = "replace-with-your-grad-year"
$env:BOSS_CANDIDATE_CURRENT_COMPANY = "replace-with-your-current-company"
$env:BOSS_CANDIDATE_CURRENT_TITLE = "replace-with-your-current-title"
$env:BOSS_CANDIDATE_TARGET_DIRECTION = "replace-with-your-target-direction"
$env:BOSS_CANDIDATE_AVAILABLE = "可尽快到岗"

# 年龄硬过滤与 HR 问答会用到，按需填
# $env:BOSS_CANDIDATE_AGE = "0"
# $env:BOSS_CANDIDATE_BIRTH_YEAR = "0"
# $env:BOSS_CANDIDATE_HOMETOWN = "replace-with-your-hometown"

# 逗号分隔
$env:BOSS_CANDIDATE_SKILLS = "replace-with-skill-1,replace-with-skill-2"
$env:BOSS_CANDIDATE_HIGHLIGHTS = "replace-with-highlight-1;replace-with-highlight-2"

# 任职过的公司（个人履历，HR 问起时能答上）
# $env:BOSS_CANDIDATE_COMPANIES = "公司A、公司B"

$env:BOSS_RESUME_FILE = "D:\path\to\resume.pdf"

# ── 兼容说明 ──
# 旧变量名 BOSS_QWEN_API_KEY / BOSS_QWEN_BASE_URL / BOSS_QWEN_MODEL 仍然生效，
# 但那套服务实际接的是智谱 GLM，名字里的 "Qwen" 是历史遗留，容易误导排查。
# 新旧任选其一即可；若同时存在，以 BOSS_AI_* 为准。
