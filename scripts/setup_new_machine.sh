#!/bin/bash
# ============================================================
# 新电脑一键初始化
#
# 做什么：
#   1. 检查 Python / Chrome 前置条件
#   2. 建虚拟环境并装依赖
#   3. 从 .example 生成缺失的本地配置（已存在的绝不覆盖）
#   4. 建 data/ logs/ 目录
#   5. 跑 doctor 自检并汇总
#
# 不做什么（需要你自己来）：
#   · API Key / 个人画像 —— 按脚本末尾提示填
#   · 扫码登录 —— 之后手动跑 python main.py --login
#   · 历史状态（已投递去重集等）—— 用 scripts/import_state.sh 恢复
#
# 用法:
#   ./scripts/setup_new_machine.sh
# ============================================================
set -e

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

echo "==============================================="
echo " BOSS 自动投递助手 - 新机初始化"
echo " 项目目录: $PROJECT_DIR"
echo "==============================================="
echo ""

# ---------------------------------------------------------
echo "=== [1/5] 检查前置条件 ==="

PY_BIN=""
for cand in python3.13 python3.12 python3.11 python3.10 python3; do
  if command -v "$cand" > /dev/null 2>&1; then
    if "$cand" -c 'import sys; sys.exit(0 if sys.version_info >= (3,9) else 1)' 2>/dev/null; then
      PY_BIN="$cand"
      break
    fi
  fi
done

if [ -z "$PY_BIN" ]; then
  echo "  ✗ 找不到 Python 3.9+"
  echo "    macOS: brew install python@3.12   （或从 python.org 下载安装包）"
  exit 1
fi
PY_VER="$("$PY_BIN" -c 'import sys; print("%d.%d.%d" % sys.version_info[:3])')"
echo "  ✓ Python: $PY_VER ($PY_BIN)"
if "$PY_BIN" -c 'import sys; sys.exit(0 if sys.version_info >= (3,10) else 1)'; then
  echo "    版本 OK"
else
  echo "    ⚠ 低于 3.10。代码能跑（已用 from __future__ import annotations 兼容），"
  echo "      但建议装 3.12 以免个别脚本报类型标注错误。"
fi

CHROME=""
for c in "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome" \
         "/Applications/Chromium.app/Contents/MacOS/Chromium" \
         "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"; do
  [ -x "$c" ] && { CHROME="$c"; break; }
done
if [ -n "$CHROME" ]; then
  echo "  ✓ Chrome: $CHROME"
else
  echo "  ⚠ 没找到 Chrome。浏览器自动化必须有 Chrome/Chromium/Edge。"
  echo "    下载: https://www.google.com/chrome/  或  brew install --cask google-chrome"
  echo "    装完后重跑本脚本即可。"
fi
echo ""

# ---------------------------------------------------------
echo "=== [2/5] 虚拟环境与依赖 ==="
if [ ! -d ".venv" ]; then
  echo "  创建 .venv（用 ${PY_BIN}）..."
  "$PY_BIN" -m venv .venv
else
  echo "  .venv 已存在，跳过创建"
fi

echo "  安装依赖（首次较慢）..."
./.venv/bin/pip install --quiet --upgrade pip 2>/dev/null || true
./.venv/bin/pip install --quiet -r requirements.txt
echo "  ✓ 依赖就绪"
echo ""

# ---------------------------------------------------------
echo "=== [3/5] 生成本地配置（已存在的不覆盖） ==="

# 真实配置：搜索关键词 / 目标岗位 / 招呼语 / 黑名单
if [ -f "config.yaml" ]; then
  echo "  ✓ config.yaml 已存在，不覆盖"
else
  cp config.yaml.example config.yaml
  echo "  ○ 已生成 config.yaml（需要你填搜索关键词、目标岗位、招呼语）"
fi

# API Key + 飞书频道（shell 侧）
if [ -f ".env.local.sh" ]; then
  echo "  ✓ .env.local.sh 已存在，不覆盖"
else
  cp .env.local.example.sh .env.local.sh
  chmod 600 .env.local.sh
  echo "  ○ 已生成 .env.local.sh（需要你填 API Key）"
fi

# 个人画像（Python 侧读这个）
if [ -f ".env.local.ps1" ]; then
  echo "  ✓ .env.local.ps1 已存在，不覆盖"
else
  cp env.local.example.ps1 .env.local.ps1
  chmod 600 .env.local.ps1
  echo "  ○ 已生成 .env.local.ps1（需要你填姓名/手机号/年龄/籍贯等画像）"
fi
echo ""

# ---------------------------------------------------------
echo "=== [4/5] 创建运行目录 ==="
mkdir -p data logs data/scheduler_logs
echo "  ✓ data/ logs/ data/scheduler_logs/"
echo ""

# ---------------------------------------------------------
echo "=== [5/5] 环境自检 ==="
if [ -x ".venv/bin/python" ]; then
  # doctor 会先打印登录态检查等文本再输出 JSON 数组，所以从第一个 '[' 开始截取
  ./.venv/bin/python doctor.py --json 2>/dev/null | ./.venv/bin/python -c "
import json,sys
raw=sys.stdin.read()
i=raw.find('[')
if i<0:
    print('  （doctor 未输出 JSON，跳过解析）')
    raise SystemExit(0)
try:
    items=json.loads(raw[i:])
except Exception:
    print('  （doctor 输出解析失败，跳过解析）')
    raise SystemExit(0)
if not isinstance(items,list):
    print('  （doctor 输出结构变化，跳过解析）')
    raise SystemExit(0)
mark={'ok':'✓','pass':'✓','warn':'⚠','fail':'✗','error':'✗'}
for c in items:
    st=str(c.get('status','')).lower()
    print(f\"  {mark.get(st,'·')} {c.get('name','?')} {c.get('detail','')}\")
" || true
fi
echo ""

echo "==============================================="
echo " 初始化完成，还差这几步："
echo "==============================================="
echo ""
echo "1) 填 API Key 与个人画像"
echo "     编辑 .env.local.sh   → BOSS_AI_API_KEY"
echo "     编辑 .env.local.ps1  → 姓名/手机号/年龄/籍贯/简历字段"
echo "     编辑 config.yaml     → 搜索关键词 / 目标岗位 / 招呼语"
echo ""
echo "2) 扫码登录（必须，本机首次必做）"
echo "     .venv/bin/python main.py --login"
echo "     弹出 Chrome 后用手机 BOSS APP 扫码，等待约 45 秒"
echo ""
echo "3) 恢复历史状态（可选但强烈建议）"
echo "     有旧机的备份包时："
echo "     ./scripts/import_state.sh <备份包路径>"
echo "     没有则跳过 —— 但会丢失已投递去重记录，可能重复投递"
echo ""
echo "4) 装定时任务（可选）"
echo "     ./scripts/install_launchd.sh"
echo ""
echo "5) 试跑一次（建议先 dry-run）"
echo "     .venv/bin/python main.py --run --dry-run --limit 3"
echo ""
echo "自检命令： .venv/bin/python main.py --doctor"
echo "投启动作： ./start_sunny_apply.sh"
echo ""
