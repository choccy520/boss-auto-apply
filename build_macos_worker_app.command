#!/bin/zsh
set -e

ROOT="$(cd "$(dirname "$0")" && pwd)"
APP="$ROOT/BOSS Local Worker Agent.app"
CONTENTS="$APP/Contents"
MACOS="$CONTENTS/MacOS"
RESOURCES="$CONTENTS/Resources"
PLIST="$CONTENTS/Info.plist"
LAUNCHER="$MACOS/BOSS Local Worker Agent"
HELPER="$RESOURCES/worker_launcher.py"

mkdir -p "$MACOS" "$RESOURCES"

cat > "$PLIST" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN"
  "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
  <key>CFBundleName</key>
  <string>BOSS Local Worker Agent</string>
  <key>CFBundleDisplayName</key>
  <string>BOSS Local Worker Agent</string>
  <key>CFBundleIdentifier</key>
  <string>local.boss.worker.agent</string>
  <key>CFBundleVersion</key>
  <string>1.0.0</string>
  <key>CFBundleShortVersionString</key>
  <string>1.0.0</string>
  <key>CFBundlePackageType</key>
  <string>APPL</string>
  <key>CFBundleExecutable</key>
  <string>BOSS Local Worker Agent</string>
  <key>LSMinimumSystemVersion</key>
  <string>10.15</string>
  <key>LSUIElement</key>
  <true/>
  <key>CFBundleURLTypes</key>
  <array>
    <dict>
      <key>CFBundleURLName</key>
      <string>BOSS Local Worker Agent Protocol</string>
      <key>CFBundleURLSchemes</key>
      <array>
        <string>boss-worker</string>
      </array>
    </dict>
  </array>
</dict>
</plist>
PLIST

cat > "$LAUNCHER" <<'SH'
#!/bin/zsh
APP_DIR="$(cd "$(dirname "$0")/.." && pwd)"
exec /usr/bin/python3 "$APP_DIR/Resources/worker_launcher.py" "$@"
SH
chmod +x "$LAUNCHER"

cat > "$HELPER" <<'PY'
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path


PORT = 8790


def notify(title: str, message: str) -> None:
    script = f'display notification {json.dumps(message)} with title {json.dumps(title)}'
    subprocess.run(["/usr/bin/osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def alert(title: str, message: str) -> None:
    script = f'display alert {json.dumps(title)} message {json.dumps(message)} as informational'
    subprocess.run(["/usr/bin/osascript", "-e", script], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def port_open(port: int = PORT) -> bool:
    with socket.socket() as sock:
        sock.settimeout(0.4)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def health() -> dict | None:
    try:
        with urllib.request.urlopen(f"http://127.0.0.1:{PORT}/health", timeout=2) as response:
            return json.loads(response.read().decode("utf-8"))
    except Exception:
        return None


def find_project_root() -> Path:
    app_path = Path(__file__).resolve()
    candidates = [
        app_path.parents[3],
        Path.home() / "dpu" / "boss-auto-apply",
        Path.home() / "Desktop" / "boss-auto-apply",
        Path.home() / "Downloads" / "boss-auto-apply",
    ]
    for candidate in candidates:
        if (candidate / "local_worker.py").exists() and (candidate / "requirements.txt").exists():
            return candidate
    raise RuntimeError("找不到 boss-auto-apply 项目目录。请把 BOSS Local Worker Agent.app 放在 boss-auto-apply 目录内。")


def python_bin(root: Path) -> str:
    venv_python = root / ".venv" / "bin" / "python"
    if venv_python.exists():
        return str(venv_python)
    base_python = "/usr/bin/python3"
    subprocess.run([base_python, "-m", "venv", str(root / ".venv")], cwd=str(root), check=True)
    return str(venv_python)


def ensure_dependencies(root: Path, py: str) -> None:
    check = "import fastapi, uvicorn, pydantic; from local_worker import app"
    env = dict(os.environ)
    env["PYTHONNOUSERSITE"] = "1"
    result = subprocess.run([py, "-c", check], cwd=str(root), env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if result.returncode == 0:
        return
    subprocess.run([py, "-m", "pip", "install", "--upgrade", "pip"], cwd=str(root), env=env, check=True)
    subprocess.run([py, "-m", "pip", "install", "-r", "requirements.txt"], cwd=str(root), env=env, check=True)


def start_worker(root: Path, py: str) -> None:
    log_path = root / "data" / "local_worker_app.log"
    log_path.parent.mkdir(parents=True, exist_ok=True)
    with log_path.open("ab") as log:
        env = dict(os.environ)
        env["PYTHONNOUSERSITE"] = "1"
        subprocess.Popen(
            [py, "-u", "local_worker.py"],
            cwd=str(root),
            env=env,
            stdout=log,
            stderr=log,
            stdin=subprocess.DEVNULL,
            start_new_session=True,
        )


def wait_ready(seconds: int = 20) -> bool:
    deadline = time.time() + seconds
    while time.time() < deadline:
        if health():
            return True
        time.sleep(0.5)
    return False


def main() -> int:
    if health():
        notify("BOSS Local Worker Agent", "本机 Worker 已在运行。")
        return 0
    try:
        root = find_project_root()
        py = python_bin(root)
        ensure_dependencies(root, py)
        start_worker(root, py)
        if wait_ready():
            notify("BOSS Local Worker Agent", "已启动 http://127.0.0.1:8790")
            return 0
        alert("BOSS Local Worker Agent 启动失败", "20 秒内没有检测到 127.0.0.1:8790，请查看 data/local_worker_app.log。")
        return 1
    except Exception as exc:
        alert("BOSS Local Worker Agent 启动失败", str(exc))
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
PY

chmod +x "$HELPER"
/System/Library/Frameworks/CoreServices.framework/Frameworks/LaunchServices.framework/Support/lsregister -f "$APP" >/dev/null 2>&1 || true

echo "[OK] Built: $APP"
echo "[OK] Registered boss-worker://start to BOSS Local Worker Agent.app"
