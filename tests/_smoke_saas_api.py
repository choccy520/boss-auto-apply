from __future__ import annotations

import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import saas_api
from fastapi.testclient import TestClient


def main() -> int:
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "boss_saas_smoke.db"
        saas_api.DB_PATH = db_path
        client = TestClient(saas_api.app)

        stamp = int(time.time() * 1000)
        email = f"smoke-{stamp}@example.com"
        password = "Aa11111111.."

        register = client.post(
            "/api/auth/register",
            json={"email": email, "password": password, "phone": "13800138000"},
        )
        assert register.status_code == 200, register.text
        token = register.json()["token"]
        headers = {"Authorization": f"Bearer {token}"}

        login = client.post("/api/auth/login", json={"email": email, "password": password})
        assert login.status_code == 200, login.text

        me = client.get("/api/auth/me", headers=headers)
        assert me.status_code == 200, me.text
        assert me.json()["user"]["email"] == email

        resume = client.post(
            "/api/resumes/text",
            headers=headers,
            json={"raw_text": "5年测试开发经验，熟悉Python、自动化测试、金融业务。"},
        )
        assert resume.status_code == 200, resume.text
        resume_id = resume.json()["id"]

        profile = client.post(
            "/api/profiles",
            headers=headers,
            json={
                "resume_id": resume_id,
                "name": "Smoke User",
                "target_titles": ["测试开发", "QA Lead"],
                "target_cities": ["深圳"],
                "expected_salary_min_k": 20,
                "expected_salary_max_k": 30,
                "skills": ["Python", "Selenium", "API Test"],
            },
        )
        assert profile.status_code == 200, profile.text
        assert profile.json()["status"] == "draft"
        profile_id = profile.json()["id"]

        confirm_profile = client.post(f"/api/profiles/{profile_id}/confirm", headers=headers)
        assert confirm_profile.status_code == 200, confirm_profile.text
        assert confirm_profile.json()["status"] == "confirmed"

        boss_account = client.post(
            "/api/boss-accounts",
            headers=headers,
            json={"display_name": "我的BOSS账号", "login_status": "not_logged_in"},
        )
        assert boss_account.status_code == 200, boss_account.text
        boss_account_id = boss_account.json()["id"]

        with (
            patch("saas_api.open_boss_login_page", return_value="https://www.zhipin.com/web/user/?ka=header-login"),
            patch("saas_api.run_login_session_worker", return_value=None),
        ):
            login_session = client.post(f"/api/boss-accounts/{boss_account_id}/login-session", headers=headers)
        assert login_session.status_code == 200, login_session.text
        assert login_session.json()["login_status"] in {"opening_browser", "pending_qr"}
        assert login_session.json().get("already_logged_in") is False
        assert login_session.json().get("reused_user_id") == me.json()["user"]["id"]

        task = client.post(
            "/api/delivery-tasks",
            headers=headers,
            json={
                "boss_account_id": boss_account_id,
                "profile_id": profile_id,
                "mode": "confirm_apply",
                "keywords": ["测试开发", "QA Lead"],
                "city": "深圳",
                "target_apply_count": 20,
            },
        )
        assert task.status_code == 200, task.text
        assert task.json()["status"] == "draft"

        tasks = client.get("/api/delivery-tasks", headers=headers)
        assert tasks.status_code == 200, tasks.text
        assert tasks.json()["items"][0]["keywords"] == ["测试开发", "QA Lead"]

        task_id = task.json()["id"]
        start = client.post(f"/api/delivery-tasks/{task_id}/start", headers=headers)
        assert start.status_code in {200, 503}, start.text
        if start.status_code == 200:
            assert start.json()["status"] == "running"
        else:
            assert "BOSS login is invalid" in start.text

        scan = client.post(f"/api/delivery-tasks/{task_id}/scan", headers=headers, json={"dry_run": True})
        assert scan.status_code == 200, scan.text
        assert scan.json()["scanned"] == 1

        jobs = client.get(f"/api/delivery-tasks/{task_id}/jobs", headers=headers)
        assert jobs.status_code == 200, jobs.text
        assert jobs.json()["items"][0]["company"] == "SaaS Worker Dry Run"
        job_id = jobs.json()["items"][0]["id"]

        match = client.post(f"/api/jobs/{job_id}/match", headers=headers)
        assert match.status_code == 200, match.text
        assert match.json()["score"] >= 60
        assert match.json()["decision"] == "apply"

        apply = client.post(f"/api/jobs/{job_id}/confirm-apply", headers=headers)
        assert apply.status_code == 200, apply.text
        assert apply.json()["status"] == "pending_user_confirm"

        records = client.get(f"/api/delivery-tasks/{task_id}/delivery-records", headers=headers)
        assert records.status_code == 200, records.text
        assert records.json()["items"][0]["status"] == "pending_user_confirm"

        thread = client.post(
            "/api/messages/threads",
            headers=headers,
            json={
                "boss_account_id": boss_account_id,
                "job_snapshot_id": job_id,
                "company": "SaaS Worker Dry Run",
                "hr_name": "HR",
                "job_title": "测试开发工程师",
            },
        )
        assert thread.status_code == 200, thread.text
        thread_id = thread.json()["id"]

        message = client.post(
            f"/api/messages/threads/{thread_id}/messages",
            headers=headers,
            json={"sender_type": "hr", "message_text": "方便留个电话沟通吗？"},
        )
        assert message.status_code == 200, message.text

        suggestion = client.post(f"/api/messages/threads/{thread_id}/reply-suggestions", headers=headers)
        assert suggestion.status_code == 200, suggestion.text
        assert suggestion.json()["risk_level"] == "medium"
        assert suggestion.json()["send_policy"] == "require_confirm"
        assert suggestion.json()["status"] == "pending_confirm"

        progress = client.get(f"/api/delivery-tasks/{task_id}/progress", headers=headers)
        assert progress.status_code == 200, progress.text
        assert progress.json()["progress_json"]["scanned"] == 1

        pause = client.post(f"/api/delivery-tasks/{task_id}/pause", headers=headers)
        assert pause.status_code == 200, pause.text
        assert pause.json()["status"] == "paused"

        resume = client.post(f"/api/delivery-tasks/{task_id}/resume", headers=headers)
        assert resume.status_code == 200, resume.text
        assert resume.json()["status"] == "running"

        users = client.get("/api/admin/users")
        assert users.status_code == 200, users.text
        assert users.json()["items"][0]["resume_count"] == 1
        assert users.json()["items"][0]["profile_count"] == 1

        admin_tasks = client.get("/api/admin/tasks")
        assert admin_tasks.status_code == 200, admin_tasks.text
        assert admin_tasks.json()["items"][0]["id"] == task_id

        browser_sessions = client.get("/api/admin/browser-sessions")
        assert browser_sessions.status_code == 200, browser_sessions.text
        assert browser_sessions.json()["items"][0]["session_status"] in {"opening_browser", "pending_qr"}

        risk_events = client.get("/api/admin/risk-events")
        assert risk_events.status_code == 200, risk_events.text
        assert risk_events.json()["items"][0]["risk_level"] == "medium"

        logs = client.get("/api/admin/operation-logs")
        assert logs.status_code == 200, logs.text
        actions = {row["action"] for row in logs.json()["items"]}
        expected_actions = {
            "auth.register",
            "auth.login",
            "resume.text.create",
            "profile.create",
            "profile.confirm",
            "boss_account.create",
            "boss.login.prepare",
            "delivery_task.create",
            "job.scan",
            "job.match",
            "job.apply",
            "chat.thread.create",
            "chat.message.create",
            "reply.generate",
            "delivery_task.paused",
            "delivery_task.running",
        }
        if start.status_code == 200:
            expected_actions.add("delivery_task.start")
        assert expected_actions <= actions

    print("SaaS API smoke passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
