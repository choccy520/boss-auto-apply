#!/bin/bash
# ============================================================
# 导出「换机不能丢」的状态包
#
# 为什么要导：
#   config.yaml / .env.local.* / data/ 下的去重集与轨迹都被 .gitignore 排除，
#   不在 git 里。换了电脑，光 clone 代码是不够的——
#   尤其 data/applied.json（已投递 URL 去重集）丢了，
#   会把已经投过的岗位全部重投一遍，正是触发 BOSS 限流封号的原因。
#
# 导出什么（不可再生 / 影响行为）：
#   config.yaml          搜索关键词、目标岗位、招呼语、黑名单
#   .env.local.sh        API Key、飞书频道
#   .env.local.ps1       个人画像（姓名/手机号/年龄/籍贯/简历）
#   data/applied.json    已投递去重集（最重要）
#   data/chat_states.json / chat_state.json   会话状态
#   data/jobs_log.csv    投递轨迹
#   data/interviews.json 面试记录
#   data/jd_cache.json   JD 快照
#   data/apply_status.json
#
# 刻意不导出：
#   data/chrome_profile*  4.4G Chrome 登录态，且已过期；新机重新扫码即可
#   data/ai_calls.jsonl   AI 回复明文日志，纯日志不影响功能
#   data/boss_data.db     SaaS 库，含账号邮箱
#   data/ledger.db        个人记账，与求职无关
#   data/dom_dumps/ logs/  可再生
#
# 用法:
#   ./scripts/export_state.sh                  # 交互式输入口令
#   ./scripts/export_state.sh -o <输出路径>
# ============================================================
set -e

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

OUT="${1:-}"
if [ -z "$OUT" ]; then
  OUT="$PROJECT_DIR/boss-state-$(date +%Y%m%d-%H%M%S).tar.gz.enc"
fi

# 打包清单（相对项目根）
FILES=(
  "config.yaml"
  ".env.local.sh"
  ".env.local.ps1"
  "data/applied.json"
  "data/chat_states.json"
  "data/chat_state.json"
  "data/jobs_log.csv"
  "data/interviews.json"
  "data/jd_cache.json"
  "data/apply_status.json"
)

echo "==============================================="
echo " 导出状态包"
echo "==============================================="
echo ""

# 检查存在性，缺失的跳过并提示
EXISTING=()
MISSING=()
for f in "${FILES[@]}"; do
  if [ -f "$f" ]; then
    EXISTING+=("$f")
  else
    MISSING+=("$f")
  fi
done

if [ ${#EXISTING[@]} -eq 0 ]; then
  echo "  ✗ 没有任何可导出的文件。先确认项目跑过、有 config.yaml 与 .env.local.*"
  exit 1
fi

echo "将导出 ${#EXISTING[@]} 个文件："
for f in "${EXISTING[@]}"; do
  printf "  · %-32s %s\n" "$f" "$(du -h "$f" | cut -f1)"
done
if [ ${#MISSING[@]} -gt 0 ]; then
  echo ""
  echo "跳过（不存在）：${MISSING[*]}"
fi
echo ""

# 打包
TMP_ARCHIVE="$(mktemp -u)/boss-state.tar.gz"
mkdir -p "$(dirname "$TMP_ARCHIVE")"
tar czf "$TMP_ARCHIVE" "${EXISTING[@]}"
SIZE="$(du -h "$TMP_ARCHIVE" | cut -f1)"
echo "  打包完成: $SIZE"
echo ""

# 加密
if [ ! -f "$OUT" ]; then
  echo "请输入加密口令（用于在新机 import_state.sh 解开）："
  echo "  · 至少 8 位"
  echo "  · 这个口令丢失 = 状态包无法恢复，务必自己记住"
  echo ""
  read -s -p "口令: " PASSPHRASE
  echo ""
  if [ ${#PASSPHRASE} -lt 8 ]; then
    echo "  ✗ 口令太短"
    rm -f "$TMP_ARCHIVE"
    exit 1
  fi
  read -s -p "再输一次: " PASSPHRASE2
  echo ""
  if [ "$PASSPHRASE" != "$PASSPHRASE2" ]; then
    echo "  ✗ 两次输入不一致"
    rm -f "$TMP_ARCHIVE"
    exit 1
  fi
else
  echo "  ⚠ 输出文件已存在: ${OUT}（将覆盖）"
  read -p "  确认覆盖? [y/N] " ans
  [ "$ans" = "y" ] || exit 1
fi

export BOSS_STATE_PASSPHRASE="$PASSPHRASE"
openssl enc -aes-256-cbc -pbkdf2 -iter 200000 -salt \
  -in "$TMP_ARCHIVE" -out "$OUT" -pass env:BOSS_STATE_PASSPHRASE
unset BOSS_STATE_PASSPHRASE PASSPHRASE PASSPHRASE2
rm -f "$TMP_ARCHIVE"

# 校验和
if command -v shasum > /dev/null 2>&1; then
  shasum -a 256 "$OUT" > "$OUT.sha256"
else
  sha256sum "$OUT" > "$OUT.sha256"
fi

echo ""
echo "==============================================="
echo " ✓ 导出完成"
echo "==============================================="
echo ""
echo "文件: $OUT"
echo "大小: $(du -h "$OUT" | cut -f1)"
echo "校验: $OUT.sha256"
echo ""
echo "下一步："
echo "  1) 把这个 .enc 文件和 .sha256 传到新电脑"
echo "     （AirDrop / 移动硬盘 / 阿里云 OSS —— 不要进 git）"
echo "  2) 新电脑上执行："
echo "     ./scripts/import_state.sh <那个 .enc 文件>"
echo ""
