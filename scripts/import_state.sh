#!/bin/bash
# ============================================================
# 恢复「换机不能丢」的状态
#
# 与 scripts/export_state.sh 配对使用。
#
# 重要：默认**不覆盖**已存在的文件。
#   config.yaml / .env.local.* 如果新机上已经填好了，保留新机的；
#   data/ 下的状态文件则总是恢复（它们是历史，不是配置）。
#
# 用法:
#   ./scripts/import_state.sh <备份包.tar.gz.enc>
#   ./scripts/import_state.sh <备份包.tar.gz.enc> --force   # 覆盖已存在的配置
# ============================================================
set -e

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
cd "$PROJECT_DIR"

ARCHIVE="${1:-}"
if [ -z "$ARCHIVE" ]; then
  echo "用法: ./scripts/import_state.sh <备份包.tar.gz.enc> [--force]"
  exit 1
fi
if [ ! -f "$ARCHIVE" ]; then
  echo "✗ 找不到文件: $ARCHIVE"
  exit 1
fi

FORCE=0
[ "${2:-}" = "--force" ] && FORCE=1

echo "==============================================="
echo " 恢复状态包"
echo "==============================================="
echo "包文件: $ARCHIVE"
echo ""

# 校验和（如果有）
if [ -f "$ARCHIVE.sha256" ]; then
  if command -v shasum > /dev/null 2>&1; then
    if shasum -a 256 -c "$ARCHIVE.sha256" > /dev/null 2>&1; then
      echo "✓ 校验和通过"
    else
      echo "✗ 校验和不匹配 —— 文件可能损坏或传输不全，不要继续。"
      exit 1
    fi
  fi
fi

echo "请输入解密口令："
read -s -p "口令: " PASSPHRASE
echo ""

TMP_DIR="$(mktemp -d)"
trap 'rm -rf "$TMP_DIR"' EXIT

export BOSS_STATE_PASSPHRASE="$PASSPHRASE"
if ! openssl enc -d -aes-256-cbc -pbkdf2 -iter 200000 \
     -in "$ARCHIVE" -out "$TMP_DIR/state.tar.gz" -pass env:BOSS_STATE_PASSPHRASE 2>/dev/null; then
  unset BOSS_STATE_PASSPHRASE
  echo "✗ 解密失败。口令不对，或文件不是本脚本导出的包。"
  exit 1
fi
unset BOSS_STATE_PASSPHRASE PASSPHRASE

tar xzf "$TMP_DIR/state.tar.gz" -C "$TMP_DIR" || {
  echo "✗ 解压失败，文件可能损坏"
  exit 1
}
echo "✓ 解密解压成功"
echo ""

# ---------------------------------------------------------
# 分两类处理：配置类（不覆盖）与状态类（总是恢复）
# ---------------------------------------------------------

# 配置类：新机上已存在则保留，除非 --force
CONFIG_FILES=("config.yaml" ".env.local.sh" ".env.local.ps1")
# 状态类：历史数据，总是恢复
STATE_FILES=(
  "data/applied.json"
  "data/chat_states.json"
  "data/chat_state.json"
  "data/jobs_log.csv"
  "data/interviews.json"
  "data/jd_cache.json"
  "data/apply_status.json"
)

echo "=== 配置类 ==="
for f in "${CONFIG_FILES[@]}"; do
  src="$TMP_DIR/$f"
  [ -f "$src" ] || continue
  if [ -f "$f" ] && [ "$FORCE" -eq 0 ]; then
    # 例外：如果新机上的这份还是「未经修改的模板」，说明用户没填过，
    # 那就用备份里的真实版本覆盖——否则模板值会静默顶掉真实配置
    # （比如 37 个搜索关键词变回模板里的 5 个）。
    template=""
    case "$f" in
      config.yaml)          template="config.yaml.example" ;;
      .env.local.sh)        template=".env.local.example.sh" ;;
      .env.local.ps1)       template="env.local.example.ps1" ;;
    esac
    if [ -n "$template" ] && [ -f "$template" ] && cmp -s "$f" "$template"; then
      cp "$src" "$f"
      echo "  ✓ 已恢复 ${f}（新机上这份还是模板，已用备份里的真实版本覆盖）"
    else
      echo "  ⊘ $f 已存在且已被修改，保留新机的（--force 可覆盖）"
    fi
  else
    mkdir -p "$(dirname "$f")"
    cp "$src" "$f"
    [ "${f##*.}" = "sh" ] || [ "${f##*.}" = "ps1" ] && chmod 600 "$f"
    echo "  ✓ 已恢复 $f"
  fi
done

echo ""
echo "=== 状态类（历史数据，总是恢复） ==="
for f in "${STATE_FILES[@]}"; do
  src="$TMP_DIR/$f"
  [ -f "$src" ] || continue
  mkdir -p "$(dirname "$f")"
  if [ -f "$f" ]; then
    cp "$f" "$f.bak-before-import"
  fi
  cp "$src" "$f"
  echo "  ✓ 已恢复 $f"
done

echo ""
echo "==============================================="
echo " ✓ 恢复完成"
echo "==============================================="
echo ""

# 报告关键统计
if [ -f "data/applied.json" ]; then
  if [ -x ".venv/bin/python" ]; then
    N=$(./.venv/bin/python -c "
import json
try:
    print(len(json.load(open('data/applied.json',encoding='utf-8'))))
except Exception:
    print('?')
" 2>/dev/null || echo "?")
  else
    # 没装依赖时用系统 python3 兜底，只是数个数，不需要第三方库
    N=$(python3 -c "
import json
try:
    print(len(json.load(open('data/applied.json',encoding='utf-8'))))
except Exception:
    print('?')
" 2>/dev/null || echo "?")
  fi
  echo "已投递去重记录: $N 条（这是防重复投递的关键，别删）"
fi

echo ""
echo "接下来还需要："
echo "  1) 检查配置是否正确（若是 --force 恢复的，重点核对）："
echo "       grep -c 'keywords' config.yaml"
echo "  2) 扫码登录（本机必做，登录态无法通过状态包迁移）："
echo "       .venv/bin/python main.py --login"
echo "  3) 自检："
echo "       .venv/bin/python main.py --doctor"
echo ""
