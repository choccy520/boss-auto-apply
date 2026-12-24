from __future__ import annotations

import json
import urllib.request


BASE = "http://127.0.0.1:8787"


def get(path: str) -> tuple[int, str]:
    with urllib.request.urlopen(BASE + path, timeout=10) as response:
        return response.status, response.read().decode("utf-8", errors="ignore")


def main() -> int:
    status, body = get("/api/health")
    assert status == 200, status
    assert json.loads(body)["status"] == "ok", body
    status, body = get("/app")
    assert status == 200, status
    assert "BOSS SaaS MVP" in body, body[:200]
    status, body = get("/app/assets/app.js")
    assert status == 200, status
    assert "refreshAll" in body, body[:200]
    status, body = get("/app/assets/styles.css")
    assert status == 200, status
    assert "--primary" in body, body[:200]
    print("Docker smoke passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
