#!/bin/bash
# ============================================================
# BOSS 直聘扫码登录 · 自愈式看护
#
# 为什么不用 `python main.py --login`：
#   DrissionPage attach 到受控 Chrome 有启动竞态（端口开得慢），
#   本脚本全程只用 CDP 的 HTTP 接口，不 attach 浏览器对象，稳得多。
#
# 做什么：
#   1. 保证 Chrome（sunny_managed profile）活着，且 9334 调试端口可用
#   2. 保证 BOSS 登录页标签页存在（被关掉就自动重开）
#   3. 轮询页面 URL，一旦离开登录页即判定登录成功
#
# 用法：
#   ./boss-login-helper.sh [轮询小时数，默认 6]
#
# 暂停开关（默认暂停，避免反复弹出登录页）：
#   脚本默认拒绝执行，需显式放行：
#     BOSS_ALLOW_LOGIN_HELPER=1 ./boss-login-helper.sh 6
#   环境变量可覆盖：
#     BOSS_CHROME_PROFILE  受控 Chrome 的 profile 目录
#     BOSS_CHROME_PORT     调试端口（sunny=9334 / fengshen=9333）
#
# 成功输出：LOGIN_OK <url>
# 超时输出：TIMEOUT
# ============================================================
set -u

# ============================================================
# 暂停开关（2026-12-24 加入）
#
# 本机已把 BOSS 全部自动入口设为暂停：
#   - launchd: com.vera.boss-auto-apply / com.vera.boss-daily-apply
#     （plist 保留但带 Disabled=true）
#   - 每日投递的定时任务（enabled=0 / paused）
#
# 本脚本是手动工具，不会自己启动。但为了防止误跑，这里默认拒绝执行，
# 需要时显式打开：
#   BOSS_ALLOW_LOGIN_HELPER=1 ./boss-login-helper.sh 6
# 或把下面 PAUSED 改成 0。
# ============================================================
PAUSED="${PAUSED:-1}"
[ "${BOSS_ALLOW_LOGIN_HELPER:-0}" = "1" ] && PAUSED=0

if [ "$PAUSED" = "1" ]; then
  echo "⏸  BOSS 登录看护已暂停（避免反复弹出登录页）" >&2
  echo "    需要时执行: BOSS_ALLOW_LOGIN_HELPER=1 $0 ${1:-6}" >&2
  exit 0
fi

CHROME="/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"
PROJECT_DIR="$(cd "$(dirname "$0")/.." && pwd)"
PROFILE="${BOSS_CHROME_PROFILE:-$PROJECT_DIR/data/chrome_profile_sunny_managed}"
PORT="${BOSS_CHROME_PORT:-9334}"
LOGIN_URL="https://www.zhipin.com/web/user/?ka=header-login"
HOURS="${1:-6}"

cd "$PROJECT_DIR" || exit 1
LOG_DIR="$PROJECT_DIR/logs"
mkdir -p "$LOG_DIR"
LOG="$LOG_DIR/login-helper.log"

say() { echo "[$(date '+%Y-%m-%d %H:%M:%S')] $*" | tee -a "$LOG"; }

port_alive()  { curl -s --max-time 4 "http://127.0.0.1:$PORT/json/version" >/dev/null 2>&1; }
has_tab()     { curl -s --max-time 5 "http://127.0.0.1:$PORT/json" 2>/dev/null | grep -q 'zhipin.com'; }

ensure_chrome() {
  port_alive && return 0
  say "Chrome 调试端口不可用，正在重启 Chrome..."
  pkill -9 -f "user-data-dir=$PROFILE" 2>/dev/null
  sleep 1
  nohup "$CHROME" \
    --remote-debugging-port="$PORT" --remote-debugging-address=127.0.0.1 \
    --user-data-dir="$PROFILE" \
    --no-first-run --no-default-browser-check \
    --disable-blink-features=AutomationControlled \
    "$LOGIN_URL" >/dev/null 2>&1 &
  for _ in $(seq 1 90); do
    sleep 0.5
    port_alive && { say "Chrome 已就绪"; return 0; }
  done
  say "⚠ Chrome 启动超时（45 秒），下一轮重试"
  return 1
}

ensure_tab() {
  has_tab && return 0
  say "登录页标签页不存在，重新打开..."
  curl -s -X PUT --max-time 8 "http://127.0.0.1:$PORT/json/new?$LOGIN_URL" >/dev/null 2>&1
  sleep 2
}

say "===== BOSS 登录看护启动（最长 ${HOURS} 小时）====="
say "Chrome 窗口已就绪，请用 BOSS 直聘 APP 扫码（不要关闭该窗口）"

DEADLINE=$(( $(date +%s) + HOURS * 3600 ))
while [ "$(date +%s)" -lt "$DEADLINE" ]; do
  ensure_chrome || { sleep 10; continue; }
  ensure_tab
  URL=$(curl -s --max-time 5 "http://127.0.0.1:$PORT/json" 2>/dev/null | python3 -c "
import sys, json
try:
    for t in json.load(sys.stdin):
        if t.get('type') == 'page' and 'zhipin.com' in t.get('url', ''):
            print(t['url']); break
except Exception:
    pass" 2>/dev/null)
  case "$URL" in
    "" | *login* | *"user/?ka"*) : ;;
    *) say "✅ 登录成功，当前页面：$URL"
       say "LOGIN_OK $URL"
       exit 0 ;;
  esac
  sleep 5
done

say "TIMEOUT"
exit 1
