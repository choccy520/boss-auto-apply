#!/bin/zsh
set -e

ROOT="$(cd "$(dirname "$0")" && pwd)"
APP="$HOME/Applications/BOSS Worker Launcher.app"
CONTENTS="$APP/Contents"
MACOS="$CONTENTS/MacOS"
PLIST="$CONTENTS/Info.plist"
LAUNCHER="$MACOS/boss-worker-launcher"
WORKER="$ROOT/start_local_worker.command"

if [[ ! -f "$WORKER" ]]; then
  echo "[ERROR] Missing start_local_worker.command:"
  echo "        $WORKER"
  read -r "?Press Enter to close..."
  exit 1
fi

chmod +x "$WORKER"
mkdir -p "$MACOS"

cat > "$PLIST" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>BOSS Worker Launcher</string>
  <key>CFBundleDisplayName</key>
  <string>BOSS Worker Launcher</string>
  <key>CFBundleIdentifier</key>
  <string>local.boss.worker.launcher</string>
  <key>CFBundleVersion</key>
  <string>1.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>boss-worker-launcher</string>
  <key>CFBundleURLTypes</key>
  <array>
    <dict>
      <key>CFBundleURLName</key>
      <string>BOSS Worker Protocol</string>
      <key>CFBundleURLSchemes</key>
      <array>
        <string>boss-worker</string>
      </array>
    </dict>
  </array>
</dict>
</plist>
PLIST

cat > "$LAUNCHER" <<EOF
#!/bin/zsh
open -a Terminal "$WORKER"
EOF
chmod +x "$LAUNCHER"

/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" >/dev/null 2>&1 || true

echo "[OK] Registered boss-worker://start for macOS."
echo "You can now click '启动本机 Worker' in the SaaS page."
read -r "?Press Enter to close..."
