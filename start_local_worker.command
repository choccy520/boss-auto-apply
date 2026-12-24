#!/bin/zsh
set -e

cd "$(dirname "$0")"

BASE_PY="$(command -v python3 || true)"
if [[ -z "$BASE_PY" ]]; then
  echo "[ERROR] Python 3 not found."
  read -r "?Press Enter to close..."
  exit 1
fi

PY="./.venv/bin/python"
if [[ ! -x "$PY" ]]; then
  echo "[INFO] Creating local virtual environment..."
  "$BASE_PY" -m venv .venv
fi
if [[ ! -x "$PY" ]]; then
  echo "[ERROR] Failed to create .venv Python."
  read -r "?Press Enter to close..."
  exit 1
fi

echo "========================================"
echo "BOSS Local Worker Agent"
echo
echo "This starts the user-local execution service on:"
echo "  http://127.0.0.1:8790"
echo
echo "Keep this window open while using the SaaS page."
echo "========================================"
echo

"$PY" -B -m py_compile local_worker.py main.py auth.py search.py apply.py

echo "[INFO] Checking local worker dependencies..."
if ! "$PY" -c "import fastapi, uvicorn, pydantic; from local_worker import app" >/dev/null 2>&1; then
  echo "[INFO] Missing packages detected. Installing requirements..."
  "$PY" -m pip install --upgrade pip
  "$PY" -m pip install -r requirements.txt
  "$PY" -c "import fastapi, uvicorn, pydantic; from local_worker import app"
fi

if "$PY" - <<'PY'
import socket, sys
s = socket.socket()
s.settimeout(1)
code = s.connect_ex(("127.0.0.1", 8790))
s.close()
sys.exit(0 if code == 0 else 1)
PY
then
  echo "[OK] Port 8790 is already listening. Existing worker health:"
  curl -s http://127.0.0.1:8790/health || true
  echo
  read -r "?Press Enter to close..."
  exit 0
fi

echo "[INFO] Starting local worker on 127.0.0.1:8790 ..."
exec "$PY" -u local_worker.py
