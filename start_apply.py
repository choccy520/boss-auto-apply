#!/usr/bin/env python3
"""
一键登录后投递：login + run 在同一个进程/BossAuth 实例里执行，避免 Chrome 端口冲突。
用法: python start_apply.py [--limit N]
"""
import os, sys, argparse
from pathlib import Path

BASE_DIR = Path(__file__).parent
sys.path.insert(0, str(BASE_DIR))


def _load_local_env():
    """解析本地私密环境变量文件 .env.local.sh（已被 .gitignore 排除）。

    只填补「尚未设置」的变量，因此真正的进程环境变量优先级最高。
    """
    env_file = BASE_DIR / ".env.local.sh"
    if not env_file.exists():
        return
    try:
        raw = env_file.read_text(encoding="utf-8")
    except OSError:
        return
    for line in raw.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        key = key.strip()
        if key.startswith("export "):
            key = key[len("export "):].strip()
        value = value.strip().strip('"').strip("'")
        if key:
            os.environ.setdefault(key, value)


_load_local_env()

# 设置 AI 环境变量（与 .env.local.sh 保持一致）
# 默认走智谱 GLM（open.bigmodel.cn，OpenAI 兼容协议）。
# 旧变量名 BOSS_QWEN_* 仍兼容：若 .env.local.* 里配的是旧名，
# 这里必须同步到新名，否则新名会盖掉旧名里配的值。
for _new, _legacy, _default in (
    ("BOSS_AI_BASE_URL", "BOSS_QWEN_BASE_URL", "https://open.bigmodel.cn/api/paas/v4"),
    ("BOSS_AI_MODEL", "BOSS_QWEN_MODEL", "glm-4-flash"),
):
    if not os.environ.get(_new) and os.environ.get(_legacy):
        os.environ[_new] = os.environ[_legacy]
    os.environ.setdefault(_new, _default)

os.environ.setdefault("BOSS_AI_PROVIDER", "openai_compatible")
os.environ.setdefault("BOSS_AI_REPLY", "1")

if not (os.environ.get("BOSS_AI_API_KEY") or os.environ.get("BOSS_QWEN_API_KEY")):
    print("❌ 未配置 BOSS_AI_API_KEY")
    print("   请执行: cp .env.local.example.sh .env.local.sh 并填入 API Key")
    sys.exit(1)

import yaml
from auth import BossAuth

DATA_DIR = BASE_DIR / "data"
DATA_DIR.mkdir(exist_ok=True)


def main():
    parser = argparse.ArgumentParser(description="BOSS 一键登录并投递")
    parser.add_argument("--limit", type=int, default=50, help="本次最多投递数量（默认50）")
    parser.add_argument("--dry-run", action="store_true", help="预演模式，不实际发送")
    args = parser.parse_args()

    # === Step 1: 登录（打开 Chrome，等待扫码）===
    print("\n" + "="*50)
    print("Step 1: 打开 BOSS 登录页，请用手机 APP 扫码...")
    print("="*50 + "\n")

    auth = BossAuth(DATA_DIR)

    if auth.check_login():
        print("✅ 当前已登录，跳过扫码")
    else:
        ok = auth.login()
        if not ok:
            print("❌ 登录失败，退出")
            sys.exit(1)
        print("✅ 登录成功！")

    # === Step 2: 复用同一个 auth 实例直接投递 ===
    print("\n" + "="*50)
    print(f"Step 2: 开始自动投递（上限 {args.limit} 个）...")
    print("="*50 + "\n")

    from main import cmd_run
    result = cmd_run(limit=args.limit, dry_run=args.dry_run, auth=auth)

    summary = result.get("summary", {})
    print(f"\n✅ 投递完成：成功 {summary.get('success', 0)} | 跳过 {summary.get('skipped', 0)} | 失败 {summary.get('failed', 0)}")


if __name__ == "__main__":
    main()
