from __future__ import annotations

import json
import os
import sqlite3
import tempfile
import time
from pathlib import Path
from unittest.mock import patch

import saas_api
from fastapi.testclient import TestClient
from docx import Document
from reportlab.pdfgen import canvas


class CaseRunner:
    def __init__(self) -> None:
        self.results: list[tuple[str, str, str]] = []

    def record(self, case_id: str, status: str, evidence: str) -> None:
        self.results.append((case_id, status, evidence))

    def assert_ok(self, case_id: str, condition: bool, evidence: str) -> None:
        if not condition:
            self.record(case_id, "FAIL", evidence)
            raise AssertionError(f"{case_id}: {evidence}")
        self.record(case_id, "PASS", evidence)


def register_user(client: TestClient, email: str, password: str = "Aa11111111..") -> tuple[dict, dict]:
    response = client.post("/api/auth/register", json={"email": email, "password": password, "phone": "13800138000"})
    assert response.status_code == 200, response.text
    token = response.json()["token"]
    return response.json()["user"], {"Authorization": f"Bearer {token}"}


def seed_low_match_job(db_path: Path, *, task_id: int, user_id: int, boss_account_id: int) -> int:
    now = saas_api.now_iso()
    with sqlite3.connect(db_path) as conn:
        cur = conn.execute(
            """
            INSERT INTO job_snapshots(
              task_id, user_id, boss_account_id, source_url, title, company, city,
              salary_text, salary_min_k, salary_max_k, tags, jd_text, raw_snapshot,
              first_seen_at, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                task_id,
                user_id,
                boss_account_id,
                "https://example.invalid/frontend",
                "Web前端工程师",
                "低匹配公司",
                "深圳",
                "20-30K",
                20,
                30,
                json.dumps(["Vue"], ensure_ascii=False),
                "负责 Vue React 前端开发。",
                json.dumps({"seed": "low_match"}, ensure_ascii=False),
                now,
                now,
            ),
        )
        conn.commit()
        return int(cur.lastrowid)


def make_pdf(path: Path, text: str) -> None:
    page = canvas.Canvas(str(path))
    page.drawString(72, 760, text)
    page.save()


def make_blank_pdf(path: Path) -> None:
    page = canvas.Canvas(str(path))
    page.showPage()
    page.save()


def make_docx(path: Path, text: str) -> None:
    doc = Document()
    doc.add_paragraph(text)
    doc.save(str(path))


def main() -> int:
    runner = CaseRunner()
    with tempfile.TemporaryDirectory() as tmp:
        db_path = Path(tmp) / "boss_saas_cases.db"
        saas_api.DB_PATH = db_path
        client = TestClient(saas_api.app)

        stamp = int(time.time() * 1000)
        email = f"case-{stamp}@example.com"
        password = "Aa11111111.."

        user, headers = register_user(client, email, password)
        user_id = user["id"]
        login = client.post("/api/auth/login", json={"email": email, "password": password})
        me = client.get("/api/auth/me", headers=headers)
        runner.assert_ok("BSM-P0-001", login.status_code == 200 and me.json()["user"]["email"] == email, f"login={login.status_code}, me={me.status_code}")

        duplicate = client.post("/api/auth/register", json={"email": email, "password": password})
        runner.assert_ok("BSM-P1-001", duplicate.status_code == 409, f"status={duplicate.status_code}")

        unauthorized = client.get("/api/profiles")
        runner.assert_ok("BSM-P1-002", unauthorized.status_code == 401, f"status={unauthorized.status_code}")

        resume = client.post("/api/resumes/text", headers=headers, json={"raw_text": "5年测试开发经验，熟悉Python、自动化测试、金融业务。"})
        runner.assert_ok("BSM-P0-002", resume.status_code == 200 and resume.json()["parse_status"] == "parsed", f"status={resume.status_code}")
        resume_id = resume.json()["id"]

        upload = client.post(
            "/api/resumes/upload",
            headers=headers,
            files={"file": ("resume.txt", b"Python Selenium API Test", "text/plain")},
        )
        runner.assert_ok("BSM-P0-003", upload.status_code == 200 and upload.json()["parse_status"] == "parsed", f"status={upload.status_code}")

        pdf_path = Path(tmp) / "resume.pdf"
        make_pdf(pdf_path, "PDF Resume Python Selenium Financial QA")
        pdf_upload = client.post(
            "/api/resumes/upload",
            headers=headers,
            files={"file": ("resume.pdf", pdf_path.read_bytes(), "application/pdf")},
        )
        pdf_detail = client.get(f"/api/resumes/{pdf_upload.json()['id']}", headers=headers)
        runner.assert_ok(
            "BSM-P1-007",
            pdf_upload.status_code == 200 and pdf_upload.json()["parse_status"] == "parsed" and "Python" in pdf_detail.json()["raw_text"],
            f"status={pdf_upload.status_code}, parse={pdf_upload.json().get('parse_status')}",
        )

        docx_path = Path(tmp) / "resume.docx"
        make_docx(docx_path, "DOCX Resume Python Selenium Financial QA")
        docx_upload = client.post(
            "/api/resumes/upload",
            headers=headers,
            files={"file": ("resume.docx", docx_path.read_bytes(), "application/vnd.openxmlformats-officedocument.wordprocessingml.document")},
        )
        docx_parse = client.post(f"/api/resumes/{docx_upload.json()['id']}/parse", headers=headers)
        runner.assert_ok(
            "BSM-P1-008",
            docx_upload.status_code == 200 and docx_parse.json()["parse_status"] == "parsed" and "Python" in docx_parse.json()["raw_text_preview"],
            f"status={docx_upload.status_code}, parse={docx_parse.json().get('parse_status')}",
        )

        blank_pdf_path = Path(tmp) / "scan.pdf"
        make_blank_pdf(blank_pdf_path)
        blank_pdf_upload = client.post(
            "/api/resumes/upload",
            headers=headers,
            files={"file": ("scan.pdf", blank_pdf_path.read_bytes(), "application/pdf")},
        )
        runner.assert_ok(
            "BSM-P1-009",
            blank_pdf_upload.status_code == 200 and blank_pdf_upload.json()["parse_status"] == "ocr_required",
            f"status={blank_pdf_upload.status_code}, parse={blank_pdf_upload.json().get('parse_status')}",
        )

        legacy_doc_upload = client.post(
            "/api/resumes/upload",
            headers=headers,
            files={"file": ("legacy.doc", b"not a real binary doc", "application/msword")},
        )
        runner.assert_ok(
            "BSM-P1-010",
            legacy_doc_upload.status_code == 200 and legacy_doc_upload.json()["parse_status"] in {"parsed", "parse_failed"},
            f"status={legacy_doc_upload.status_code}, parse={legacy_doc_upload.json().get('parse_status')}",
        )

        profile = client.post(
            "/api/profiles",
            headers=headers,
            json={
                "resume_id": resume_id,
                "name": "Case User",
                "target_titles": ["测试开发", "QA Lead"],
                "target_cities": ["深圳"],
                "expected_salary_min_k": 20,
                "expected_salary_max_k": 30,
                "skills": ["Python", "Selenium", "API Test"],
            },
        )
        profile_id = profile.json()["id"]
        profile_rows = client.get("/api/profiles", headers=headers)
        created_profile = profile_rows.json()["items"][0]
        runner.assert_ok(
            "BSM-P1-013",
            created_profile["filter_outsource"] == 0
            and created_profile["filter_onsite"] == 0
            and created_profile["filter_big_small_week"] == 0
            and created_profile["filter_sales"] == 0,
            (
                f"outsource={created_profile['filter_outsource']}, "
                f"onsite={created_profile['filter_onsite']}, "
                f"big_small_week={created_profile['filter_big_small_week']}, "
                f"sales={created_profile['filter_sales']}"
            ),
        )
        confirm_profile = client.post(f"/api/profiles/{profile_id}/confirm", headers=headers)
        runner.assert_ok("BSM-P0-004", profile.status_code == 200 and confirm_profile.json()["status"] == "confirmed", f"profile={profile.status_code}, confirm={confirm_profile.status_code}")

        account = client.post("/api/boss-accounts", headers=headers, json={"display_name": "测试BOSS账号"})
        runner.assert_ok("BSM-P0-005", account.status_code == 200 and account.json()["status"] == "active", f"status={account.status_code}")
        boss_account_id = account.json()["id"]

        with (
            patch("saas_api.open_boss_login_page", return_value="https://www.zhipin.com/web/user/?ka=header-login"),
            patch("saas_api.run_login_session_worker", return_value=None),
        ):
            login_session = client.post(f"/api/boss-accounts/{boss_account_id}/login-session", headers=headers)
        runner.assert_ok(
            "BSM-P0-013A",
            login_session.status_code == 200
            and login_session.json()["login_status"] in {"opening_browser", "pending_qr"}
            and login_session.json().get("already_logged_in") is False
            and login_session.json().get("reused_user_id") == user_id,
            f"status={login_session.status_code}, body={login_session.text}",
        )

        empty_keywords = client.post(
            "/api/delivery-tasks",
            headers=headers,
            json={"boss_account_id": boss_account_id, "profile_id": profile_id, "mode": "confirm_apply", "keywords": [], "target_apply_count": 20},
        )
        runner.assert_ok("BSM-P1-003", empty_keywords.status_code == 400, f"status={empty_keywords.status_code}")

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
        task_id = task.json()["id"]
        runner.assert_ok("BSM-P0-006", task.status_code == 200 and task.json()["status"] == "draft", f"status={task.status_code}, task_id={task_id}")

        start = client.post(f"/api/delivery-tasks/{task_id}/start", headers=headers)
        pause = client.post(f"/api/delivery-tasks/{task_id}/pause", headers=headers)
        resume_task = client.post(f"/api/delivery-tasks/{task_id}/resume", headers=headers)
        cancel = client.post(f"/api/delivery-tasks/{task_id}/cancel", headers=headers)
        start_ok = start.status_code == 200 and start.json().get("status") == "running"
        start_blocked_by_login = start.status_code == 503 and "BOSS login is invalid" in start.text
        runner.assert_ok(
            "BSM-P0-007",
            (start_ok or start_blocked_by_login)
            and [pause.json()["status"], resume_task.json()["status"], cancel.json()["status"]] == ["paused", "running", "cancelled"],
            (
                f"start={start.status_code}:{start.text[:120]}, "
                f"statuses={[pause.json()['status'], resume_task.json()['status'], cancel.json()['status']]}"
            ),
        )
        client.post(f"/api/delivery-tasks/{task_id}/resume", headers=headers)
        heartbeat = client.post(
            f"/api/delivery-tasks/{task_id}/heartbeat",
            headers=headers,
            json={"worker_id": "case-worker", "note": "5 minute progress heartbeat", "progress": {"heartbeat_case": True}},
        )
        runner.assert_ok(
            "BSM-P1-011",
            heartbeat.status_code == 200 and heartbeat.json()["progress"]["heartbeat_case"] is True,
            f"status={heartbeat.status_code}, last={heartbeat.json().get('last_heartbeat_at')}",
        )

        if os.environ.get("BOSS_TEST_REAL_SCAN") == "1":
            records_before_real_scan = client.get(f"/api/delivery-tasks/{task_id}/delivery-records", headers=headers).json()["items"]
            real_scan = client.post(f"/api/delivery-tasks/{task_id}/scan", headers=headers, json={"dry_run": False})
            records_after_real_scan = client.get(f"/api/delivery-tasks/{task_id}/delivery-records", headers=headers).json()["items"]
            runner.assert_ok(
                "BSM-P1-004",
                real_scan.status_code in {200, 404, 503} and len(records_after_real_scan) == len(records_before_real_scan),
                f"status={real_scan.status_code}, records_before={len(records_before_real_scan)}, records_after={len(records_after_real_scan)}",
            )
        else:
            runner.record("BSM-P1-004", "SKIP", "set BOSS_TEST_REAL_SCAN=1 to hit external BOSS site")

        scan = client.post(f"/api/delivery-tasks/{task_id}/scan", headers=headers, json={"dry_run": True})
        jobs = client.get(f"/api/delivery-tasks/{task_id}/jobs", headers=headers)
        job_id = jobs.json()["items"][0]["id"]
        progress = client.get(f"/api/delivery-tasks/{task_id}/progress", headers=headers)
        runner.assert_ok("BSM-P0-008", scan.status_code == 200 and progress.json()["progress_json"]["scanned"] >= 1, f"scan={scan.status_code}, job_id={job_id}")

        match = client.post(f"/api/jobs/{job_id}/match", headers=headers)
        runner.assert_ok("BSM-P0-009", match.status_code == 200 and match.json()["score"] >= 60 and match.json()["decision"] == "apply", f"score={match.json().get('score')}, decision={match.json().get('decision')}")

        low_job_id = seed_low_match_job(db_path, task_id=task_id, user_id=user_id, boss_account_id=boss_account_id)
        low_match = client.post(f"/api/jobs/{low_job_id}/match", headers=headers)
        low_apply = client.post(f"/api/jobs/{low_job_id}/confirm-apply", headers=headers)
        runner.assert_ok("BSM-P0-010", low_match.json()["decision"] == "skip" and low_apply.status_code == 409, f"decision={low_match.json().get('decision')}, apply={low_apply.status_code}")

        apply = client.post(f"/api/jobs/{job_id}/confirm-apply", headers=headers)
        records = client.get(f"/api/delivery-tasks/{task_id}/delivery-records", headers=headers)
        runner.assert_ok("BSM-P0-011", apply.status_code == 200 and records.json()["items"][0]["status"] == "pending_user_confirm", f"apply={apply.status_code}")

        thread = client.post(
            "/api/messages/threads",
            headers=headers,
            json={"boss_account_id": boss_account_id, "job_snapshot_id": job_id, "company": "SaaS Worker Dry Run", "hr_name": "HR", "job_title": "测试开发工程师"},
        )
        thread_id = thread.json()["id"]
        client.post(f"/api/messages/threads/{thread_id}/messages", headers=headers, json={"sender_type": "hr", "message_text": "方便留个电话沟通吗？"})
        suggestion = client.post(f"/api/messages/threads/{thread_id}/reply-suggestions", headers=headers)
        runner.assert_ok(
            "BSM-P0-012",
            suggestion.json()["risk_level"] == "medium"
            and suggestion.json()["send_policy"] == "require_confirm"
            and suggestion.json()["status"] == "pending_confirm"
            and bool(suggestion.json()["suggested_text"]),
            (
                f"risk={suggestion.json().get('risk_level')}, "
                f"policy={suggestion.json().get('send_policy')}, "
                f"text_len={len(suggestion.json().get('suggested_text') or '')}"
            ),
        )

        high_thread = client.post(
            "/api/messages/threads",
            headers=headers,
            json={"boss_account_id": boss_account_id, "job_snapshot_id": job_id, "company": "SaaS Worker Dry Run", "hr_name": "HR", "job_title": "测试开发工程师"},
        )
        high_thread_id = high_thread.json()["id"]
        client.post(f"/api/messages/threads/{high_thread_id}/messages", headers=headers, json={"sender_type": "hr", "message_text": "请发一下身份证号和银行卡信息"})
        high_suggestion = client.post(f"/api/messages/threads/{high_thread_id}/reply-suggestions", headers=headers)
        runner.assert_ok(
            "BSM-P1-006",
            high_suggestion.json()["risk_level"] == "high"
            and high_suggestion.json()["status"] == "pending_confirm"
            and bool(high_suggestion.json()["suggested_text"]),
            f"risk={high_suggestion.json().get('risk_level')}, text_len={len(high_suggestion.json().get('suggested_text') or '')}",
        )

        user_b, headers_b = register_user(client, f"case-b-{stamp}@example.com", password)
        cross_user = client.post(f"/api/delivery-tasks/{task_id}/pause", headers=headers_b)
        runner.assert_ok("BSM-P1-005", cross_user.status_code == 404, f"user_b={user_b['id']}, status={cross_user.status_code}")

        admin_users = client.get("/api/admin/users")
        admin_tasks = client.get("/api/admin/tasks")
        sessions = client.get("/api/admin/browser-sessions")
        risks = client.get("/api/admin/risk-events")
        logs = client.get("/api/admin/operation-logs")
        runner.assert_ok(
            "BSM-P0-013",
            all(resp.status_code == 200 for resp in [admin_users, admin_tasks, sessions, risks, logs]) and len(risks.json()["items"]) >= 2,
            f"users={admin_users.status_code}, tasks={admin_tasks.status_code}, sessions={sessions.status_code}, risks={len(risks.json().get('items', []))}, logs={logs.status_code}",
        )

    print("case_id,status,evidence")
    for case_id, status, evidence in runner.results:
        print(f"{case_id},{status},{evidence}")
    failed = [row for row in runner.results if row[1] == "FAIL"]
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
