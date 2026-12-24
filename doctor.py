import json
import os
import re
import socket
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"


def _ok(label: str, value: str = "") -> dict:
    return {"name": label, "status": "ok", "detail": value}


def _warn(label: str, value: str = "") -> dict:
    return {"name": label, "status": "warn", "detail": value}


def _fail(label: str, value: str = "") -> dict:
    return {"name": label, "status": "fail", "detail": value}


def _port_open(host: str, port: int) -> bool:
    try:
        with socket.create_connection((host, port), timeout=1):
            return True
    except OSError:
        return False


def run_checks() -> list[dict]:
    checks = []

    # === Python 版本 >= 3.10 ===
    py_ver = sys.version_info
    py_str = f"{py_ver.major}.{py_ver.minor}.{py_ver.micro}"
    if py_ver >= (3, 10):
        checks.append(_ok("python version", py_str))
    elif py_ver >= (3, 9):
        # 3.9 可用，但依赖 from __future__ import annotations
        checks.append(_warn("python version", f"{py_str} < 3.10, relies on future import for X|None syntax"))
    else:
        checks.append(_fail("python version", f"{py_str} < 3.9 (minimum required)"))

    # === DrissionPage ===
    try:
        import DrissionPage  # noqa: F401
        ver = getattr(DrissionPage, "__version__", "unknown")
        checks.append(_ok("DrissionPage", f"installed v{ver}"))
    except Exception as exc:
        checks.append(_fail("DrissionPage", str(exc)))

    # === config.yaml ===
    config_path = ROOT / "config.yaml"
    checks.append(_ok("config.yaml", "exists") if config_path.exists() else _fail("config.yaml", "missing"))

    # === from __future__ import annotations 一致性 ===
    _check_annotations_consistency(checks)

    # === Chrome profile ===
    profile_name = os.environ.get("BOSS_PROFILE_NAME", "chrome_profile_fengshen_managed")
    # auth.py 实际用的目录是 {profile_name}_managed（BOSS_PROFILE_NAME 只给到裸名时），
    # 这里按同样顺序去找，否则会误报「profile not found」。
    candidates = []
    if not profile_name.endswith("_managed"):
        candidates.append(DATA / f"{profile_name}_managed")
    candidates.append(DATA / profile_name)
    profile = next((c for c in candidates if c.exists()), None)
    if profile:
        checks.append(_ok("chrome profile", str(profile)))
    else:
        # 尝试 fallback 名称
        fallback = DATA / "chrome_profile_fengshen"
        if fallback.exists():
            checks.append(_warn("chrome profile", f"using fallback: {fallback} (expected {profile_name})"))
        else:
            checks.append(_warn("chrome profile", f"not found: {profile_name}"))

    # === Chrome debug port ===
    # 与 auth.py 保持一致：不同 profile 用不同端口（fengshen=9333 / sunny=9334），
    # 这里再写死 9333 会误报「端口未监听」。
    port = int(os.environ.get("BOSS_CHROME_PORT", "0").strip() or 0)
    if not port:
        try:
            from auth import BossAuth
            probe = BossAuth.__new__(BossAuth)
            probe.debug_port = None
            probe.profile_name = profile_name.replace("_managed", "")
            port = probe._resolve_debug_port()
        except Exception:
            port = 9333
    checks.append(_ok("chrome debug port", f"127.0.0.1:{port} listening") if _port_open("127.0.0.1", port) else _warn("chrome debug port", f"127.0.0.1:{port} not listening"))

    # === 登录态有效 ===
    _check_login_status(checks)

    # === 飞书凭证可达 ===
    _check_feishu_reachable(checks)

    # === applied.json 未损坏 ===
    _check_applied_json(checks)

    # === AI reply 配置 ===
    ai_enabled = os.environ.get("BOSS_AI_REPLY", "0") == "1"
    provider = os.environ.get("BOSS_AI_PROVIDER", "qwen")
    checks.append(_ok("AI reply", f"enabled provider={provider}") if ai_enabled else _warn("AI reply", "disabled; set BOSS_AI_REPLY=1"))

    if provider.lower() in {"qwen", "openai", "openai_compatible"}:
        # 新变量名 BOSS_AI_*，旧名 BOSS_QWEN_* 仍兼容
        model = (os.environ.get("BOSS_AI_MODEL") or os.environ.get("BOSS_QWEN_MODEL") or "glm-4-flash").strip()
        base_url = (os.environ.get("BOSS_AI_BASE_URL") or os.environ.get("BOSS_QWEN_BASE_URL") or "").strip()
        api_key = (os.environ.get("BOSS_AI_API_KEY") or os.environ.get("BOSS_QWEN_API_KEY") or "").strip()
        if base_url and api_key and model:
            checks.append(_ok("AI config", f"model={model} base_url_set=True api_key_set=True"))
        else:
            checks.append(_warn("AI config", f"model={model} base_url_set={bool(base_url)} api_key_set={bool(api_key)}"))

    # === 数据文件 ===
    for name in ("apply_status.json", "chat_state.json", "chat_states.json", "ai_calls.jsonl"):
        path = DATA / name
        checks.append(_ok(name, "exists") if path.exists() else _warn(name, "not found yet"))

    # === 运行锁 ===
    try:
        import run_lock
        lock = run_lock.status()
        if lock.get("locked") and lock.get("alive"):
            checks.append(_warn("run lock", f"active pid={lock.get('pid')} kind={lock.get('kind')}"))
        elif lock.get("locked"):
            checks.append(_warn("run lock", f"stale pid={lock.get('pid')}"))
        else:
            checks.append(_ok("run lock", "not locked"))
    except Exception as exc:
        checks.append(_warn("run lock", str(exc)))

    return checks


def _check_annotations_consistency(checks: list) -> None:
    """检查所有 .py 文件：如果使用了 str | None 等新式标注但缺少 from __future__ import annotations，则报错。"""
    bad_files = []
    pipe_hint_re = re.compile(r"\b\w+\s*\|\s*None\b")

    for py_file in ROOT.glob("*.py"):
        try:
            text = py_file.read_text(encoding="utf-8")
        except Exception:
            continue
        has_future = "from __future__ import annotations" in text
        has_pipe = bool(pipe_hint_re.search(text))
        if has_pipe and not has_future:
            bad_files.append(py_file.name)

    if bad_files:
        checks.append(_fail(
            "annotations consistency",
            f"以下文件用了 X | None 但缺 from __future__ import annotations: {', '.join(bad_files)}",
        ))
    else:
        checks.append(_ok("annotations consistency", "all .py files consistent"))


def _check_login_status(checks: list) -> None:
    """检查 BOSS 登录态是否有效（需要浏览器可达）。"""
    try:
        sys.path.insert(0, str(ROOT))
        from auth import BossAuth
        auth = BossAuth(DATA)
        if auth.check_login():
            checks.append(_ok("BOSS login", "cookie valid"))
        else:
            checks.append(_fail("BOSS login", "cookie invalid or expired, run --login first"))
    except Exception as exc:
        checks.append(_warn("BOSS login", f"check failed: {exc}"))


def _check_feishu_reachable(checks: list) -> None:
    """检查飞书告警通道是否可达（发一条心跳消息）。"""
    try:
        from notify_feishu import notify
        notify("🏥 doctor 心跳检测")
        checks.append(_ok("feishu notify", "reachable"))
    except Exception as exc:
        checks.append(_warn("feishu notify", f"unreachable: {exc}"))


def _check_applied_json(checks: list) -> None:
    """检查 applied.json 是否可正常解析。"""
    applied_path = DATA / "applied.json"
    if not applied_path.exists():
        checks.append(_warn("applied.json", "not found yet (first run?)"))
        return
    try:
        data = json.loads(applied_path.read_text(encoding="utf-8"))
        if isinstance(data, (dict, list)):
            checks.append(_ok("applied.json", f"{len(data)} records"))
        else:
            checks.append(_warn("applied.json", f"unexpected type: {type(data).__name__}"))
    except json.JSONDecodeError as exc:
        checks.append(_fail("applied.json", f"corrupted: {exc}"))
    except Exception as exc:
        checks.append(_warn("applied.json", f"read error: {exc}"))


def main() -> int:
    checks = run_checks()
    if "--json" in sys.argv:
        print(json.dumps(checks, ensure_ascii=False, indent=2))
        return 0
    print("=== boss-auto-apply doctor ===")
    for item in checks:
        marker = {"ok": "[OK]", "warn": "[WARN]", "fail": "[FAIL]"}[item["status"]]
        print(f"{marker} {item['name']}: {item['detail']}")
    return 1 if any(c["status"] == "fail" for c in checks) else 0


if __name__ == "__main__":
    raise SystemExit(main())
