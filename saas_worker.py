from __future__ import annotations

import os
from pathlib import Path
from typing import Optional

import yaml

from auth import BossAuth
from search import JobSearcher


ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
CONFIG_PATH = ROOT / "config.yaml"
CONFIG_EXAMPLE_PATH = ROOT / "config.yaml.example"


def load_worker_config() -> dict:
    path = CONFIG_PATH if CONFIG_PATH.exists() else CONFIG_EXAMPLE_PATH
    with path.open("r", encoding="utf-8") as handle:
        config = yaml.safe_load(handle) or {}
    config.setdefault("limits", {})
    config["limits"]["max_pages"] = max(1, min(int(os.environ.get("BOSS_SAAS_SCAN_MAX_PAGES", "1")), 3))
    return config


def scan_jobs(keyword: str, city: Optional[str] = None, limit: int = 10, *, user_id: int | None = None, account_id: int | None = None) -> list[dict]:
    config = load_worker_config()
    if city:
        config.setdefault("search", {})["city"] = city
    if user_id is not None and account_id is not None:
        import saas_api

        auth = saas_api.get_boss_account_auth(user_id, account_id)
    else:
        auth = BossAuth.get_shared(DATA_DIR)
    if not auth.check_login():
        raise RuntimeError("BOSS login is invalid. Prepare a login session and scan the QR code first.")
    searcher = JobSearcher(auth.page, config)
    jobs = searcher.search(keyword)
    normalized = []
    for job in jobs[: max(1, min(limit, 50))]:
        normalized.append(
            {
                "source_url": job.get("url", ""),
                "title": job.get("title", ""),
                "company": job.get("company", ""),
                "city": city or job.get("location", ""),
                "salary_text": job.get("salary", ""),
                "salary_min_k": job.get("salary_min_k"),
                "salary_max_k": job.get("salary_max_k"),
                "tags": job.get("tags") or [],
                "jd_text": job.get("jd", ""),
                "raw_snapshot": job,
            }
        )
    return normalized
