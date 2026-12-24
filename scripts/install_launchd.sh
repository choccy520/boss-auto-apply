#!/bin/bash
# ============================================================
# 安装 / 更新 launchd 定时任务
#
# 从 scripts/launchd/ 下的模板生成 plist，替换掉硬编码的项目路径，
# 写入 ~/Library/LaunchAgents/ 并加载。
#
# 用法:
#   ./scripts/install_launchd.sh          # 安装并加载
#   ./scripts/install_launchd.sh --status # 只看当前状态，不改动
#   ./scripts/install_launchd.sh --uninstall
# ============================================================
set -e

PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
TEMPLATE_DIR="$PROJECT_DIR/scripts/launchd"
AGENT_DIR="$HOME/Library/LaunchAgents"

PLISTS=(
  "com.vera.boss-auto-apply.plist"
  "com.vera.boss-daily-apply.plist"
)

MODE="install"

case "${1:-}" in
  --status)    MODE="status" ;;
  --pause)    MODE="pause" ;;
  --resume)   MODE="resume" ;;
  --uninstall) MODE="uninstall" ;;
  "")          MODE="install" ;;
  *) echo "未知参数: $1（可用: --status / --pause / --resume / --uninstall）"; exit 1 ;;
esac

# ---------------------------------------------------------
# status
# ---------------------------------------------------------
if [ "$MODE" = "status" ]; then
  echo "=== launchd 任务状态 ==="
  for p in "${PLISTS[@]}"; do
    label="${p%.plist}"
    installed="$AGENT_DIR/$p"
    if [ -f "$installed" ]; then
      echo "  [已安装] $label"
      echo "             文件: $installed"
      # 打印实际生效的脚本路径，确认没有指向旧位置
      entry=$(grep -A3 '<key>ProgramArguments</key>' "$installed" \
              | grep -oE '[^<>]*\.sh' | tail -1)
      if [ -n "$entry" ]; then
        echo "             入口: $entry"
        if [ ! -f "$entry" ]; then
          echo "             ⚠ 入口文件不存在——plist 指向的路径已失效，请重装"
        fi
      fi
    else
      echo "  [未安装] $label"
    fi
    if launchctl list | grep -q "$label"; then
      echo "             运行状态: 已加载"
    else
      echo "             运行状态: 未加载（装了也不会自动跑）"
    fi
    # 暂停标记：plist 保留但带 Disabled=true，launchd 不会加载，重启后也不会自动跑
    if [ -f "$installed" ] && /usr/libexec/PlistBuddy -c "Print :Disabled" "$installed" 2>/dev/null | grep -q true; then
      echo "             状态: ⏸ 已暂停（Disabled=true，用 --resume 恢复）"
    fi
  done
  echo ""
  echo "提示: 装了但'未加载'是最常见的问题，用 ./scripts/install_launchd.sh 重新安装即可"
  exit 0
fi

# ---------------------------------------------------------
# pause —— 保留 plist 文件，只打 Disabled 标记
#
# 与 uninstall 的区别：plist 仍在 ~/Library/LaunchAgents/，
# 里面所有配置（路径、日志、环境变量）原样保留，只是不让 launchd 加载。
# 适合「本机先停用、功能配置不丢」的场景。
#   ./scripts/install_launchd.sh --pause    暂停
#   ./scripts/install_launchd.sh --resume   恢复
# ---------------------------------------------------------
if [ "$MODE" = "pause" ]; then
  echo "=== 暂停 launchd 任务（保留 plist 文件）==="
  for p in "${PLISTS[@]}"; do
    label="${p%.plist}"
    installed="$AGENT_DIR/$p"
    if [ ! -f "$installed" ]; then
      echo "  [未安装] $label —— 先跑 install 再暂停"
      continue
    fi
    launchctl unload -w "$installed" 2>/dev/null || true
    if /usr/libexec/PlistBuddy -c "Print :Disabled" "$installed" 2>/dev/null | grep -q true; then
      echo "  [已暂停] $label"
    else
      /usr/libexec/PlistBuddy -c "Add :Disabled bool true" "$installed" 2>/dev/null \
        && echo "  ✓ $label 已暂停（plist 保留，Disabled=true）"
    fi
  done
  echo ""
  echo "提示：恢复用 ./scripts/install_launchd.sh --resume"
  exit 0
fi

# ---------------------------------------------------------
# resume —— 去掉 Disabled 标记并重新加载
# ---------------------------------------------------------
if [ "$MODE" = "resume" ]; then
  echo "=== 恢复 launchd 任务 ==="
  for p in "${PLISTS[@]}"; do
    label="${p%.plist}"
    installed="$AGENT_DIR/$p"
    if [ ! -f "$installed" ]; then
      echo "  [未安装] $label —— 先跑 install 再 resume"
      continue
    fi
    /usr/libexec/PlistBuddy -c "Delete :Disabled" "$installed" 2>/dev/null || true
    launchctl unload -w "$installed" 2>/dev/null || true
    if launchctl load -w "$installed" 2>/dev/null; then
      echo "  ✓ $label 已恢复并加载"
    else
      echo "  ✗ ${label} 加载失败"
    fi
  done
  exit 0
fi

# ---------------------------------------------------------
# uninstall
# ---------------------------------------------------------
if [ "$MODE" = "uninstall" ]; then
  echo "=== 卸载 launchd 任务 ==="
  for p in "${PLISTS[@]}"; do
    label="${p%.plist}"
    launchctl unload -w "$AGENT_DIR/$p" 2>/dev/null && echo "  已 unload ${label}" || echo "  跳过 ${label}（未加载）"
    rm -f "$AGENT_DIR/$p" && echo "  已删除 $AGENT_DIR/$p"
  done
  exit 0
fi

# ---------------------------------------------------------
# install
# ---------------------------------------------------------
echo "=== 安装 launchd 定时任务 ==="
echo "项目目录: $PROJECT_DIR"
echo ""

mkdir -p "$AGENT_DIR"
mkdir -p "$PROJECT_DIR/logs"
mkdir -p "$PROJECT_DIR/data/scheduler_logs"

for p in "${PLISTS[@]}"; do
  tpl="$TEMPLATE_DIR/$p"
  dst="$AGENT_DIR/$p"
  label="${p%.plist}"

  if [ ! -f "$tpl" ]; then
    echo "  ✗ 模板缺失: $tpl"
    exit 1
  fi

  # 替换占位符
  sed -e "s|__PROJECT_DIR__|$PROJECT_DIR|g" \
      -e "s|__HOME_DIR__|$HOME|g" \
      "$tpl" > "$dst"

  # 语法校验
  if ! plutil -lint "$dst" > /dev/null 2>&1; then
    echo "  ✗ plist 语法错误: $dst"
    plutil -lint "$dst"
    exit 1
  fi

  # 重新加载（先卸载旧的，避免重复注册）
  launchctl unload -w "$dst" 2>/dev/null || true
  if launchctl load -w "$dst" 2>/dev/null; then
    echo "  ✓ $label 已安装并加载"
  else
    echo "  ✗ ${label} 加载失败（plist 已写入 ${dst}）"
    exit 1
  fi
done

echo ""
echo "=== 当前状态 ==="
launchctl list | grep -E "boss-(auto|daily)-apply" || echo "  （launchctl list 里没找到，可能未成功加载）"
echo ""
echo "提示: 定时任务每天 09:00 / 09:30 触发。想立刻验证："
echo "  launchctl start com.vera.boss-auto-apply"
echo "  tail -f logs/daily_\$(date +%Y%m%d).log"
