from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import shutil
import subprocess
import tempfile
import threading
import time
from base64 import b64decode
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional, Union
from urllib.parse import quote

from fastapi import Depends, FastAPI, File, Header, HTTPException, Request, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, EmailStr, Field

from storage import DB_PATH, connect
from logger import ApplyLogger


ROOT = Path(__file__).resolve().parent
UPLOAD_DIR = ROOT / "data" / "uploads"
WEB_DIR = ROOT / "saas_web"
LOGIN_SCREENSHOT_DIR = ROOT / "data" / "login_screenshots"
SESSION_TTL_HOURS = int(os.environ.get("BOSS_SAAS_SESSION_TTL_HOURS", "168"))
PUBLIC_BASIC_AUTH_USER = os.environ.get("BOSS_PUBLIC_AUTH_USER", "").strip()
PUBLIC_BASIC_AUTH_PASSWORD = os.environ.get("BOSS_PUBLIC_AUTH_PASSWORD", "").strip()

app = FastAPI(title="BOSS SaaS MVP API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
if WEB_DIR.exists():
    app.mount("/app/assets", StaticFiles(directory=WEB_DIR), name="saas_web_assets")
LOGIN_SCREENSHOT_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/app/login-screenshots", StaticFiles(directory=LOGIN_SCREENSHOT_DIR), name="boss_login_screenshots")

TASK_THREADS: dict[int, dict] = {}
LOCAL_EXECUTION_MESSAGE = "已进入待本机执行状态。当前账号是本机登录 BOSS，服务端不会读取你的浏览器 Cookie。"


def boss_account_profile_name(user_id: int, account_id: int) -> str:
    return f"saas_user_{int(user_id)}_boss_{int(account_id)}"


def boss_account_debug_port(account_id: int) -> int:
    return 9400 + (int(account_id) % 1000)


def get_boss_account_auth(user_id: int, account_id: int):
    from auth import BossAuth

    return BossAuth.get_shared(ROOT / "data")


class ProfileGenerationError(RuntimeError):
    """Raised when AI profile generation cannot produce a usable profile."""


class RegisterRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)
    phone: Optional[str] = None


class LoginRequest(BaseModel):
    email: EmailStr
    password: str


class ResumeTextRequest(BaseModel):
    raw_text: str = Field(min_length=1)
    file_type: str = "text"


class ProfileRequest(BaseModel):
    resume_id: Optional[int] = None
    name: Optional[str] = None
    target_titles: list[str] = Field(default_factory=list)
    target_cities: list[str] = Field(default_factory=list)
    expected_salary_min_k: Optional[int] = None
    expected_salary_max_k: Optional[int] = None
    years_experience: Optional[float] = None
    current_status: Optional[str] = None
    arrival_time: Optional[str] = None
    skills: list[str] = Field(default_factory=list)
    projects: list[str] = Field(default_factory=list)
    industry_preferences: list[str] = Field(default_factory=list)
    company_preferences: list[str] = Field(default_factory=list)
    filter_outsource: bool = False
    filter_onsite: bool = False
    filter_big_small_week: bool = False
    filter_sales: bool = False
    blacklist_companies: list[str] = Field(default_factory=list)
    blacklist_keywords: list[str] = Field(default_factory=list)


class BossAccountRequest(BaseModel):
    display_name: str = Field(min_length=1, max_length=120)
    login_status: str = "not_logged_in"
    encrypted_storage_state: Optional[str] = None


class DeliveryTaskRequest(BaseModel):
    boss_account_id: int
    profile_id: int
    mode: str = Field(default="confirm_apply")
    keywords: list[str] = Field(default_factory=list)
    city: Optional[str] = None
    target_apply_count: int = Field(default=20, ge=1, le=500)
    run_until_no_match: bool = False


class JobScanRequest(BaseModel):
    keyword: Optional[str] = None
    city: Optional[str] = None
    dry_run: bool = True


class ThreadRequest(BaseModel):
    boss_account_id: int
    job_snapshot_id: Optional[int] = None
    company: Optional[str] = None
    hr_name: Optional[str] = None
    job_title: Optional[str] = None


class MessageRequest(BaseModel):
    sender_type: str = Field(pattern="^(hr|me|system)$")
    message_text: str = Field(min_length=1)
    raw_message: Optional[dict] = None


class HeartbeatRequest(BaseModel):
    worker_id: Optional[str] = None
    note: Optional[str] = None
    progress: Optional[dict] = None


class AgentCompleteRequest(BaseModel):
    status: str = Field(pattern="^(completed|no_match|failed)$")
    worker_id: Optional[str] = None
    message: Optional[str] = None
    progress: Optional[dict] = None
    applied_jobs: list[dict] = Field(default_factory=list)


def infer_profile_from_resume(raw_text: str) -> dict:
    text = " ".join((raw_text or "").split())
    lowered = text.lower()
    skill_candidates = [
        "Python",
        "Selenium",
        "Playwright",
        "API Test",
        "MySQL",
        "JMeter",
        "自动化测试",
        "接口测试",
        "性能测试",
        "测试开发",
        "金融业务测试",
        "上线验证",
    ]
    skills = [skill for skill in skill_candidates if skill.lower() in lowered or skill in text]
    if not skills:
        skills = ["测试设计", "接口测试", "缺陷跟踪"]

    target_titles: list[str] = []
    if "测试负责人" in text or "qa lead" in lowered:
        target_titles.append("测试负责人")
    if "测试开发" in text or "自动化" in text or "selenium" in lowered or "playwright" in lowered:
        target_titles.append("测试开发")
    if "接口" in text:
        target_titles.append("接口测试")
    if not target_titles:
        target_titles = ["测试开发", "自动化测试"]

    years_experience: Optional[float] = None
    import re

    year_match = re.search(r"(\d+(?:\.\d+)?)\s*年", text)
    if year_match:
        try:
            years_experience = float(year_match.group(1))
        except ValueError:
            years_experience = None

    name = "候选人"
    name_match = re.search(r"(?:姓名|Name)[:：\s]+([\u4e00-\u9fa5A-Za-z ]{2,20})", raw_text or "", re.IGNORECASE)
    if name_match:
        name = name_match.group(1).strip()

    summary_parts = [
        f"{years_experience:g}年经验" if years_experience else "已解析工作经验",
        "、".join(target_titles[:3]),
        "、".join(skills[:5]),
    ]
    return {
        "name": name,
        "target_titles": target_titles[:4],
        "skills": skills[:10],
        "years_experience": years_experience,
        "summary": "；".join(summary_parts),
        "source": "rule",
    }


def normalize_profile(profile: dict, fallback: dict) -> dict:
    def clean_list(value, default):
        if not isinstance(value, list):
            return default
        items = [str(item).strip() for item in value if str(item).strip()]
        return items[:10] or default

    target_titles = clean_list(profile.get("target_titles"), fallback["target_titles"])
    skills = clean_list(profile.get("skills"), fallback["skills"])
    try:
        years_experience = profile.get("years_experience")
        years_experience = float(years_experience) if years_experience not in (None, "") else fallback.get("years_experience")
    except (TypeError, ValueError):
        years_experience = fallback.get("years_experience")

    name = str(profile.get("name") or fallback.get("name") or "候选人").strip()[:40]
    summary = str(profile.get("summary") or "").strip()
    if not summary:
        summary = "；".join(
            [
                f"{years_experience:g}年经验" if years_experience else "已解析工作经验",
                "、".join(target_titles[:3]),
                "、".join(skills[:5]),
            ]
        )
    return {
        "name": name,
        "target_titles": target_titles[:4],
        "skills": skills[:10],
        "years_experience": years_experience,
        "summary": summary[:180],
        "source": profile.get("source") or "ai",
    }


def ai_profile_from_resume(raw_text: str) -> dict:
    text = (raw_text or "").strip()
    if len(text) < 20:
        raise ProfileGenerationError("简历文本太短，无法调用 AI 生成画像。请补充更完整的简历内容。")
    prompt = (
        "从简历中提取画像，只输出JSON。"
        "字段: name,target_titles,skills,years_experience,summary。"
        "target_titles最多4个，skills最多10个，summary最多60字。"
        f"简历:{text[:5000]}"
    )
    try:
        from ai_reply import call_profile_llm

        timeout = int(os.environ.get("BOSS_PROFILE_PARSE_TIMEOUT", "20") or "20")
        output = call_profile_llm(prompt, timeout=timeout)
    except Exception as exc:
        raise ProfileGenerationError(f"AI 画像生成调用异常：{exc}") from exc
    if not output:
        raise ProfileGenerationError(
            "AI 画像生成失败：模型未返回可用内容。请检查 BOSS_AI_PROVIDER、BOSS_QWEN_BASE_URL、"
            "BOSS_QWEN_API_KEY、BOSS_QWEN_MODEL 配置，或查看 data/ai_calls.jsonl。"
        )
    try:
        import re

        output = re.sub(r"^```(?:json)?\s*|\s*```$", "", output.strip(), flags=re.I | re.S)
        match = re.search(r"\{.*\}", output, re.S)
        payload = json.loads(match.group(0) if match else output)
    except Exception as exc:
        raise ProfileGenerationError(f"AI 返回不是合法画像 JSON：{str(exc)}；原始输出：{output[:300]}") from exc
    if not isinstance(payload, dict):
        raise ProfileGenerationError("AI 返回的画像不是 JSON 对象。")
    payload["source"] = "ai"
    return payload


def build_profile_from_resume(raw_text: str) -> dict:
    fallback = infer_profile_from_resume(raw_text)
    try:
        ai_profile = ai_profile_from_resume(raw_text)
        return normalize_profile(ai_profile, fallback)
    except ProfileGenerationError as exc:
        fallback["profile_warning"] = str(exc)
        fallback["source"] = "rule_fallback"
        return fallback


def build_profile_or_http_error(raw_text: str) -> dict:
    return build_profile_from_resume(raw_text)


def capture_login_screenshot(auth, *, session_id: int, user_id: int) -> str:
    name = f"boss_login_{session_id}_{int(time.time())}.png"
    path = LOGIN_SCREENSHOT_DIR / name
    auth.page.get_screenshot(path=str(path))
    return f"/app/login-screenshots/{name}"


def update_login_screenshot(auth, *, session_id: int, user_id: int, last_url: str = "") -> str:
    try:
        screenshot_url = capture_login_screenshot(auth, session_id=session_id, user_id=user_id)
    except Exception:
        return ""
    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.execute(
            """
            UPDATE browser_sessions
            SET last_screenshot_url = ?, last_url = COALESCE(NULLIF(?, ''), last_url), updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (screenshot_url, last_url, ts, session_id, user_id),
        )
        conn.commit()
    return screenshot_url


def run_login_session_worker(*, user_id: int, account_id: int, session_id: int) -> None:
    try:
        from auth import BossAuth

        start_ts = now_iso()
        with connect(DB_PATH) as conn:
            conn.execute(
                "UPDATE browser_sessions SET session_status = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                ("opening_browser", start_ts, session_id, user_id),
            )
            conn.execute(
                "UPDATE boss_accounts SET login_status = ?, last_check_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                ("pending_qr", start_ts, start_ts, account_id, user_id),
            )
            conn.commit()
        auth = get_boss_account_auth(user_id, account_id)
        auth.page.get(BossAuth.LOGIN_URL)
        ready_ts = now_iso()
        screenshot_url = update_login_screenshot(auth, session_id=session_id, user_id=user_id, last_url=auth.page.url or BossAuth.LOGIN_URL)
        with connect(DB_PATH) as conn:
            conn.execute(
                "UPDATE browser_sessions SET session_status = ?, last_url = ?, last_screenshot_url = COALESCE(NULLIF(?, ''), last_screenshot_url), updated_at = ? WHERE id = ? AND user_id = ?",
                ("pending_qr", auth.page.url or BossAuth.LOGIN_URL, screenshot_url, ready_ts, session_id, user_id),
            )
            conn.commit()
        print(" 请用网页弹窗里的 BOSS 二维码扫码登录...")
        success = False
        status = "pending_qr"
        done_ts = now_iso()
        for index in range(120):
            time.sleep(1)
            if auth._is_logged_in_page():
                success = True
                status = "logged_in"
                done_ts = now_iso()
                auth._save_cookies()
                break
            if index % 2 == 0:
                update_login_screenshot(auth, session_id=session_id, user_id=user_id, last_url=auth.page.url or BossAuth.LOGIN_URL)
        last_login_at = done_ts if success else None
        with connect(DB_PATH) as conn:
            conn.execute(
                "UPDATE boss_accounts SET login_status = ?, last_login_at = COALESCE(?, last_login_at), last_check_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (status, last_login_at, done_ts, done_ts, account_id, user_id),
            )
            conn.execute(
                "UPDATE browser_sessions SET session_status = ?, last_url = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (status, auth.page.url or BossAuth.LOGIN_URL, done_ts, session_id, user_id),
            )
            conn.commit()
    except Exception as exc:
        fail_ts = now_iso()
        with connect(DB_PATH) as conn:
            conn.execute(
                "UPDATE browser_sessions SET session_status = ?, last_url = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                ("error", str(exc), fail_ts, session_id, user_id),
            )
            conn.execute(
                "UPDATE boss_accounts SET login_status = ?, last_check_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                ("error", fail_ts, fail_ts, account_id, user_id),
            )
            conn.commit()


def check_public_basic_auth(authorization: str) -> bool:
    if not authorization.startswith("Basic "):
        return False
    try:
        raw = b64decode(authorization.split(" ", 1)[1]).decode("utf-8")
    except Exception:
        return False
    if ":" not in raw:
        return False
    username, password = raw.split(":", 1)
    return hmac.compare_digest(username, PUBLIC_BASIC_AUTH_USER) and hmac.compare_digest(password, PUBLIC_BASIC_AUTH_PASSWORD)


@app.middleware("http")
async def public_auth_guard(request: Request, call_next):
    if not PUBLIC_BASIC_AUTH_USER or not PUBLIC_BASIC_AUTH_PASSWORD:
        return await call_next(request)
    if request.url.path == "/api/health":
        return await call_next(request)
    authorization = request.headers.get("Authorization", "")
    if not check_public_basic_auth(authorization):
        return JSONResponse(
            status_code=401,
            content={"detail": "Public access authentication required"},
            headers={"WWW-Authenticate": 'Basic realm="boss-saas-preview"'},
        )
    return await call_next(request)


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def check_live_boss_login() -> tuple[bool, str]:
    try:
        from auth import BossAuth

        auth = BossAuth.get_shared(ROOT / "data")
        return auth.check_login(), auth.page.url or BossAuth.CHAT_URL
    except Exception as exc:
        return False, str(exc)


def check_current_boss_page_login(user_id: int, account_id: int) -> tuple[bool, str]:
    try:
        from auth import BossAuth

        auth = get_boss_account_auth(user_id, account_id)
        return auth.check_current_page_login(), auth.page.url or BossAuth.LOGIN_URL
    except Exception as exc:
        return False, str(exc)


def open_boss_login_page(user_id: int, account_id: int) -> str:
    from auth import BossAuth

    auth = get_boss_account_auth(user_id, account_id)
    auth.page.get(BossAuth.LOGIN_URL)
    return auth.page.url or BossAuth.LOGIN_URL


def mark_boss_account_login_status(conn, *, account_id: int, user_id: int, logged_in: bool, last_url: str = "") -> dict:
    ts = now_iso()
    current = conn.execute(
        "SELECT login_status FROM boss_accounts WHERE id = ? AND user_id = ?",
        (account_id, user_id),
    ).fetchone()
    current_status = current["login_status"] if hasattr(current, "keys") and current else (current[0] if current else "not_logged_in")
    status = "logged_in" if logged_in else (current_status if current_status in {"opening_browser", "pending_qr", "error"} else "not_logged_in")
    last_login_at = ts if logged_in else None
    conn.execute(
        """
        UPDATE boss_accounts
        SET login_status = ?, last_login_at = COALESCE(?, last_login_at),
            last_check_at = ?, updated_at = ?
        WHERE id = ? AND user_id = ?
        """,
        (status, last_login_at, ts, ts, account_id, user_id),
    )
    if logged_in:
        conn.execute(
            """
            UPDATE browser_sessions
            SET session_status = 'logged_in', last_url = ?, ended_at = COALESCE(ended_at, ?), updated_at = ?
            WHERE boss_account_id = ? AND user_id = ? AND session_status IN ('opening_browser', 'pending_qr')
            """,
            (last_url, ts, ts, account_id, user_id),
        )
    return {"login_status": status, "last_check_at": ts, "last_login_at": last_login_at, "last_url": last_url}


def json_dumps(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False)


def row_to_dict(row) -> dict:
    return dict(row) if row is not None else {}


def parse_json_fields(row: dict, fields: list[str]) -> dict:
    for field in fields:
        value = row.get(field)
        if isinstance(value, str) and value:
            try:
                row[field] = json.loads(value)
            except json.JSONDecodeError:
                pass
    return row


def normalize_local_execution_task(row: dict) -> dict:
    login_status = row.get("login_status")
    old_login_guard_error = row.get("last_error") == "Please finish BOSS login before starting the task."
    if login_status != "local_confirmed" or row.get("status") != "failed" or not old_login_guard_error:
        return row
    progress = row.get("progress_json") or {}
    if not isinstance(progress, dict):
        progress = {}
    progress["stage"] = "pending_local_execution"
    progress["last_note"] = LOCAL_EXECUTION_MESSAGE
    row["status"] = "pending_local_execution"
    row["last_error"] = None
    row["progress_json"] = progress
    return row


def extract_resume_text(path: Path, content_type: str = "") -> tuple[str, str, dict]:
    suffix = path.suffix.lower()
    metadata: dict[str, Any] = {"filename": path.name, "suffix": suffix, "content_type": content_type}
    if suffix in {".txt", ".md"} or content_type.startswith("text/"):
        text = path.read_text(encoding="utf-8", errors="ignore")
        metadata["extractor"] = "text"
        return text.strip(), "parsed" if text.strip() else "parse_failed", metadata
    if suffix == ".pdf":
        try:
            import pdfplumber

            chunks = []
            with pdfplumber.open(path) as pdf:
                metadata["page_count"] = len(pdf.pages)
                for page in pdf.pages:
                    chunks.append(page.extract_text() or "")
            text = "\n".join(chunk for chunk in chunks if chunk).strip()
            metadata["extractor"] = "pdfplumber"
            if text:
                return text, "parsed", metadata
            metadata["error"] = "no extractable text; OCR is required"
            return "", "ocr_required", metadata
        except Exception as exc:
            metadata["error"] = str(exc)
            return "", "parse_failed", metadata
    if suffix == ".docx":
        try:
            from docx import Document

            doc = Document(str(path))
            chunks = [para.text for para in doc.paragraphs if para.text]
            for table in doc.tables:
                for row in table.rows:
                    chunks.append(" ".join(cell.text for cell in row.cells if cell.text))
            text = "\n".join(chunks).strip()
            metadata["extractor"] = "python-docx"
            return text, "parsed" if text else "parse_failed", metadata
        except Exception as exc:
            metadata["error"] = str(exc)
            return "", "parse_failed", metadata
    if suffix == ".doc":
        textutil = shutil.which("textutil")
        if textutil:
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    output_dir = Path(tmp)
                    subprocess.run(
                        [textutil, "-convert", "txt", "-output", str(output_dir / "resume.txt"), str(path)],
                        check=True,
                        capture_output=True,
                        text=True,
                        timeout=20,
                    )
                    text = (output_dir / "resume.txt").read_text(encoding="utf-8", errors="ignore").strip()
                metadata["extractor"] = "textutil"
                return text, "parsed" if text else "parse_failed", metadata
            except Exception as exc:
                metadata["error"] = f"textutil failed: {exc}"
                return "", "parse_failed", metadata
        metadata["error"] = "legacy .doc parsing requires system textutil/libreoffice conversion; upload .docx or PDF"
        return "", "parse_failed", metadata
    metadata["error"] = "unsupported resume file type"
    return "", "unsupported", metadata


def hash_password(password: str, salt: Optional[str] = None) -> str:
    salt = salt or secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), salt.encode("utf-8"), 200_000)
    return f"pbkdf2_sha256${salt}${digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        scheme, salt, digest = stored.split("$", 2)
    except ValueError:
        return False
    if scheme != "pbkdf2_sha256":
        return False
    candidate = hash_password(password, salt).split("$", 2)[2]
    return hmac.compare_digest(candidate, digest)


def log_operation(
    *,
    user_id: Optional[int],
    task_id: Optional[int] = None,
    actor_type: str,
    action: str,
    target_type: Optional[str] = None,
    target_id: Optional[Union[int, str]] = None,
    message: Optional[str] = None,
    metadata: Optional[dict] = None,
) -> None:
    with connect(DB_PATH) as conn:
        conn.execute(
            """
            INSERT INTO operation_logs(user_id, task_id, actor_type, action, target_type, target_id, message, metadata, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user_id,
                task_id,
                actor_type,
                action,
                target_type,
                str(target_id) if target_id is not None else None,
                message,
                json_dumps(metadata or {}),
                now_iso(),
            ),
        )
        conn.commit()


def create_session(user_id: int) -> str:
    token = secrets.token_urlsafe(32)
    created_at = now_iso()
    expires_at = (datetime.now(timezone.utc) + timedelta(hours=SESSION_TTL_HOURS)).isoformat(timespec="seconds")
    with connect(DB_PATH) as conn:
        conn.execute(
            "INSERT INTO auth_sessions(token, user_id, created_at, expires_at) VALUES (?, ?, ?, ?)",
            (token, user_id, created_at, expires_at),
        )
        conn.commit()
    return token


def current_user(authorization: Optional[str] = Header(default=None)) -> dict:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing bearer token")
    token = authorization.removeprefix("Bearer ").strip()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        row = conn.execute(
            """
            SELECT users.*
            FROM auth_sessions
            JOIN users ON users.id = auth_sessions.user_id
            WHERE auth_sessions.token = ?
              AND auth_sessions.revoked_at IS NULL
              AND (auth_sessions.expires_at IS NULL OR auth_sessions.expires_at > ?)
            """,
            (token, now_iso()),
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=401, detail="Invalid or expired token")
    return row_to_dict(row)


def public_user(row: dict) -> dict:
    return {
        "id": row["id"],
        "email": row["email"],
        "phone": row.get("phone"),
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


@app.get("/api/health")
def health() -> dict:
    return {"status": "ok", "db_path": str(DB_PATH)}


@app.get("/")
def index() -> FileResponse:
    response = FileResponse(WEB_DIR / "index.html")
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.get("/app")
def app_index() -> FileResponse:
    response = FileResponse(WEB_DIR / "index.html")
    response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
    response.headers["Pragma"] = "no-cache"
    response.headers["Expires"] = "0"
    return response


@app.middleware("http")
async def no_store_web_assets(request: Request, call_next):
    response: Response = await call_next(request)
    if request.url.path == "/app" or request.url.path == "/" or request.url.path.startswith("/app/assets/"):
        response.headers["Cache-Control"] = "no-store, no-cache, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


@app.post("/api/auth/register")
def register(payload: RegisterRequest) -> dict:
    ts = now_iso()
    try:
        with connect(DB_PATH) as conn:
            conn.row_factory = __import__("sqlite3").Row
            cur = conn.execute(
                """
                INSERT INTO users(email, phone, password_hash, status, created_at, updated_at)
                VALUES (?, ?, ?, 'active', ?, ?)
                """,
                (payload.email.lower(), payload.phone, hash_password(payload.password), ts, ts),
            )
            user_id = int(cur.lastrowid)
            user = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
            conn.commit()
    except Exception as exc:
        if "UNIQUE constraint failed" in str(exc):
            raise HTTPException(status_code=409, detail="Email already registered") from exc
        raise
    token = create_session(user_id)
    log_operation(user_id=user_id, actor_type="user", action="auth.register", target_type="user", target_id=user_id)
    return {"token": token, "user": public_user(row_to_dict(user))}


@app.post("/api/auth/login")
def login(payload: LoginRequest) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        row = conn.execute("SELECT * FROM users WHERE email = ?", (payload.email.lower(),)).fetchone()
    if row is None or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(status_code=401, detail="Invalid email or password")
    token = create_session(int(row["id"]))
    log_operation(user_id=int(row["id"]), actor_type="user", action="auth.login", target_type="user", target_id=row["id"])
    return {"token": token, "user": public_user(row_to_dict(row))}


@app.get("/api/auth/me")
def me(user: dict = Depends(current_user)) -> dict:
    return {"user": public_user(user)}


@app.post("/api/resumes/text")
def create_resume_text(payload: ResumeTextRequest, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    profile = build_profile_or_http_error(payload.raw_text)
    with connect(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO resumes(user_id, file_url, file_type, raw_text, parse_status, parsed_json, created_at, updated_at)
            VALUES (?, NULL, ?, ?, 'parsed', ?, ?, ?)
            """,
            (
                user["id"],
                payload.file_type,
                payload.raw_text,
                json_dumps({"source": "text", "length": len(payload.raw_text), "profile": profile}),
                ts,
                ts,
            ),
        )
        resume_id = int(cur.lastrowid)
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="resume.text.create", target_type="resume", target_id=resume_id)
    return {
        "id": resume_id,
        "parse_status": "parsed",
        "profile_suggestion": profile,
        "profile_warning": profile.get("profile_warning"),
    }


@app.post("/api/resumes/upload")
async def upload_resume(file: UploadFile = File(...), user: dict = Depends(current_user)) -> dict:
    UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
    content = await file.read()
    if not content:
        raise HTTPException(status_code=400, detail="Empty file")
    safe_name = f"{user['id']}_{secrets.token_hex(8)}_{Path(file.filename or 'resume').name}"
    path = UPLOAD_DIR / safe_name
    path.write_bytes(content)
    raw_text, parse_status, parsed_json = extract_resume_text(path, file.content_type or "")
    if parse_status != "parsed":
        detail = parsed_json.get("error") or "简历文本解析失败，无法调用 AI 生成画像。"
        raise HTTPException(status_code=422, detail=detail)
    parsed_json["profile"] = build_profile_or_http_error(raw_text)
    parsed_json["size"] = len(content)
    parsed_json["original_filename"] = file.filename
    ts = now_iso()
    with connect(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO resumes(user_id, file_url, file_type, raw_text, parse_status, parsed_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user["id"],
                str(path.relative_to(ROOT)),
                path.suffix.lower().lstrip(".") or (file.content_type or "binary"),
                raw_text,
                parse_status,
                json_dumps(parsed_json),
                ts,
                ts,
            ),
        )
        resume_id = int(cur.lastrowid)
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="resume.upload", target_type="resume", target_id=resume_id)
    return {
        "id": resume_id,
        "file_url": str(path.relative_to(ROOT)),
        "parse_status": parse_status,
        "raw_text_preview": raw_text[:1200],
        "profile_suggestion": parsed_json["profile"],
        "profile_warning": parsed_json["profile"].get("profile_warning"),
    }


@app.get("/api/resumes")
def list_resumes(user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            "SELECT id, file_url, file_type, parse_status, created_at, updated_at FROM resumes WHERE user_id = ? ORDER BY id DESC",
            (user["id"],),
        ).fetchall()
    return {"items": [row_to_dict(row) for row in rows]}


@app.get("/api/resumes/{resume_id}")
def get_resume(resume_id: int, user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        row = conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user["id"])).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Resume not found")
    return parse_json_fields(row_to_dict(row), ["parsed_json"])


@app.post("/api/resumes/{resume_id}/parse")
def parse_resume(resume_id: int, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        row = conn.execute("SELECT * FROM resumes WHERE id = ? AND user_id = ?", (resume_id, user["id"])).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Resume not found")
        file_url = row["file_url"]
        if not file_url:
            raw_text = row["raw_text"] or ""
            parse_status = "parsed" if raw_text.strip() else "parse_failed"
            parsed_json = {"source": "text", "length": len(raw_text), "profile": build_profile_or_http_error(raw_text)}
        else:
            path = ROOT / file_url
            if not path.exists():
                raise HTTPException(status_code=404, detail="Resume file not found")
            raw_text, parse_status, parsed_json = extract_resume_text(path, row["file_type"] or "")
            if parse_status != "parsed":
                detail = parsed_json.get("error") or "简历文本解析失败，无法调用 AI 生成画像。"
                raise HTTPException(status_code=422, detail=detail)
            parsed_json["profile"] = build_profile_or_http_error(raw_text)
        conn.execute(
            """
            UPDATE resumes
            SET raw_text = ?, parse_status = ?, parsed_json = ?, updated_at = ?
            WHERE id = ?
            """,
            (raw_text, parse_status, json_dumps(parsed_json), ts, resume_id),
        )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="resume.parse", target_type="resume", target_id=resume_id)
    return {
        "id": resume_id,
        "parse_status": parse_status,
        "raw_text_preview": raw_text[:1200],
        "parsed_json": parsed_json,
        "profile_suggestion": parsed_json.get("profile"),
        "profile_warning": (parsed_json.get("profile") or {}).get("profile_warning"),
    }


@app.post("/api/profiles")
def create_profile(payload: ProfileRequest, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO profiles(
              user_id, resume_id, name, target_titles, target_cities,
              expected_salary_min_k, expected_salary_max_k, years_experience,
              current_status, arrival_time, skills, projects, industry_preferences,
              company_preferences, filter_outsource, filter_onsite, filter_big_small_week,
              filter_sales, blacklist_companies, blacklist_keywords, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                user["id"],
                payload.resume_id,
                payload.name,
                json_dumps(payload.target_titles),
                json_dumps(payload.target_cities),
                payload.expected_salary_min_k,
                payload.expected_salary_max_k,
                payload.years_experience,
                payload.current_status,
                payload.arrival_time,
                json_dumps(payload.skills),
                json_dumps(payload.projects),
                json_dumps(payload.industry_preferences),
                json_dumps(payload.company_preferences),
                int(payload.filter_outsource),
                int(payload.filter_onsite),
                int(payload.filter_big_small_week),
                int(payload.filter_sales),
                json_dumps(payload.blacklist_companies),
                json_dumps(payload.blacklist_keywords),
                ts,
                ts,
            ),
        )
        profile_id = int(cur.lastrowid)
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="profile.create", target_type="profile", target_id=profile_id)
    return {"id": profile_id, "status": "draft"}


@app.get("/api/profiles")
def list_profiles(user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute("SELECT * FROM profiles WHERE user_id = ? ORDER BY id DESC", (user["id"],)).fetchall()
    fields = [
        "target_titles",
        "target_cities",
        "skills",
        "projects",
        "industry_preferences",
        "company_preferences",
        "blacklist_companies",
        "blacklist_keywords",
    ]
    return {"items": [parse_json_fields(row_to_dict(row), fields) for row in rows]}


@app.post("/api/profiles/{profile_id}/confirm")
def confirm_profile(profile_id: int, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        row = conn.execute(
            "SELECT id, confirmed_at FROM profiles WHERE id = ? AND user_id = ?",
            (profile_id, user["id"]),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Profile not found")
        confirmed_at = row["confirmed_at"] or ts
        conn.execute(
            "UPDATE profiles SET confirmed_at = ?, updated_at = ? WHERE id = ?",
            (confirmed_at, ts, profile_id),
        )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="profile.confirm", target_type="profile", target_id=profile_id)
    return {"id": profile_id, "status": "confirmed", "confirmed_at": confirmed_at}


@app.post("/api/boss-accounts")
def create_boss_account(payload: BossAccountRequest, user: dict = Depends(current_user)) -> dict:
    allowed_login_status = {"not_logged_in", "pending_qr", "logged_in", "expired"}
    if payload.login_status not in allowed_login_status:
        raise HTTPException(status_code=400, detail="Invalid login_status")
    ts = now_iso()
    with connect(DB_PATH) as conn:
        cur = conn.execute(
            """
            INSERT INTO boss_accounts(
              user_id, display_name, login_status, encrypted_storage_state,
              last_login_at, last_check_at, status, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, NULL, ?, 'active', ?, ?)
            """,
            (user["id"], payload.display_name, payload.login_status, payload.encrypted_storage_state, ts, ts, ts),
        )
        account_id = int(cur.lastrowid)
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="boss_account.create", target_type="boss_account", target_id=account_id)
    return {"id": account_id, "status": "active", "login_status": payload.login_status}


@app.get("/api/boss-accounts")
def list_boss_accounts(user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            """
            SELECT id, display_name, login_status, last_login_at, last_check_at, status, created_at, updated_at
            FROM boss_accounts
            WHERE user_id = ?
            ORDER BY id DESC
            """,
            (user["id"],),
        ).fetchall()
    return {"items": [row_to_dict(row) for row in rows]}


def assert_owned_record(conn, table: str, record_id: int, user_id: int) -> None:
    row = conn.execute(f"SELECT id FROM {table} WHERE id = ? AND user_id = ?", (record_id, user_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail=f"{table} record not found")


def salary_range_k(text: str) -> tuple[Optional[int], Optional[int]]:
    import re

    match = re.search(r"(\d+)\s*[-~]\s*(\d+)\s*K", text or "", re.IGNORECASE)
    if not match:
        return None, None
    return int(match.group(1)), int(match.group(2))


def build_dry_run_job(keyword: str, city: Optional[str], task_id: int) -> dict:
    city_name = city or "深圳"
    title = f"{keyword}工程师" if "测试" in keyword or "QA" in keyword.upper() else keyword
    company = "SaaS Worker Dry Run"
    url = f"https://www.zhipin.com/web/geek/job?query={quote(keyword)}&city={quote(city_name)}&dryRunTask={task_id}"
    return {
        "source_url": url,
        "title": title,
        "company": company,
        "city": city_name,
        "salary_text": "20-30K",
        "tags": ["Python", "自动化测试", "接口测试"],
        "jd_text": "负责自动化测试、接口测试、质量保障和上线验证，熟悉 Python、Selenium、MySQL。",
        "raw_snapshot": {"dry_run": True, "keyword": keyword, "task_id": task_id},
    }


def parse_json_list(value: Any) -> list:
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except Exception:
            parsed = [value]
        if isinstance(parsed, list):
            return [str(item).strip() for item in parsed if str(item).strip()]
        if parsed:
            return [str(parsed).strip()]
    return []


def profile_config_from_row(profile: dict) -> dict:
    target_titles = parse_json_list(profile.get("target_titles"))
    skills = parse_json_list(profile.get("skills"))
    blacklist_companies = parse_json_list(profile.get("blacklist_companies"))
    blacklist_keywords = parse_json_list(profile.get("blacklist_keywords"))
    salary_min = profile.get("expected_salary_min_k")
    salary_max = profile.get("expected_salary_max_k")
    try:
        years_experience = float(profile.get("years_experience")) if profile.get("years_experience") not in (None, "") else None
    except (TypeError, ValueError):
        years_experience = None
    return {
        "id": profile.get("id"),
        "name": profile.get("name") or "候选人",
        "target_titles": target_titles,
        "skills": skills,
        "years_experience": years_experience,
        "expected_salary_min_k": salary_min,
        "expected_salary_max_k": salary_max,
        "blacklist_companies": blacklist_companies,
        "blacklist_keywords": blacklist_keywords,
    }


def salary_text_from_profile(profile_config: dict, fallback: str = "20-30K") -> str:
    min_k = profile_config.get("expected_salary_min_k")
    max_k = profile_config.get("expected_salary_max_k")
    if min_k and max_k:
        return f"{min_k}-{max_k}K" if min_k != max_k else f"{min_k}K"
    return fallback


def profile_greeting_template(profile_config: dict) -> str:
    skills = [s for s in profile_config.get("skills", []) if s]
    titles = [t for t in profile_config.get("target_titles", []) if t]
    years = profile_config.get("years_experience")
    experience = f"{years:g}年" if isinstance(years, (int, float)) and years else "多年"
    skill_text = "、".join(skills[:3]) if skills else "相关技能"
    target_text = "、".join(titles[:2]) if titles else "{job_title}"
    return (
        "您好，看到{job_title}在招。"
        f"我有{experience}{target_text}相关经验，熟悉{skill_text}，"
        "方向比较匹配；方便了解下岗位职责吗？"
    )


def insert_job_snapshots(conn, *, task: dict, user_id: int, jobs: list[dict], ts: str) -> list[int]:
    snapshot_ids = []
    for job in jobs:
        salary_min = job.get("salary_min_k")
        salary_max = job.get("salary_max_k")
        if salary_min is None or salary_max is None:
            salary_min, salary_max = salary_range_k(job.get("salary_text") or "")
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
                task["id"],
                user_id,
                task["boss_account_id"],
                job.get("source_url"),
                job.get("title"),
                job.get("company"),
                job.get("city"),
                job.get("salary_text"),
                salary_min,
                salary_max,
                json_dumps(job.get("tags") or []),
                job.get("jd_text") or "",
                json_dumps(job.get("raw_snapshot") or job),
                ts,
                ts,
            ),
        )
        snapshot_ids.append(int(cur.lastrowid))
    return snapshot_ids


def run_real_scan_for_task(conn, *, task: dict, user_id: int, keyword: Optional[str], city: Optional[str], ts: str) -> list[int]:
    keywords = json.loads(task["keywords"] or "[]")
    selected_keyword = keyword or (keywords[0] if keywords else "")
    if not selected_keyword:
        raise HTTPException(status_code=400, detail="No keyword available for scan")
    try:
        from saas_worker import scan_jobs

        jobs = scan_jobs(
            selected_keyword,
            city or task["city"],
            limit=min(int(task["target_apply_count"] or 10), 20),
            user_id=user_id,
            account_id=int(task["boss_account_id"]),
        )
    except Exception as exc:
        detail = str(exc)
        if "无法找到浏览器可执行文件路径" in detail:
            detail = "当前服务运行在容器/无浏览器环境，无法验证宿主机 BOSS 登录态。请在宿主机模式运行真实任务，或只在这里完成简历与任务配置。"
        conn.execute(
            "UPDATE delivery_tasks SET status = 'draft', last_error = ?, last_progress_at = ?, updated_at = ? WHERE id = ?",
            (detail, ts, ts, task["id"]),
        )
        conn.commit()
        raise HTTPException(status_code=503, detail=detail) from exc
    if not jobs:
        conn.execute(
            "UPDATE delivery_tasks SET status = 'draft', last_error = ?, last_progress_at = ?, updated_at = ? WHERE id = ?",
            ("real scan returned no jobs", ts, ts, task["id"]),
        )
        conn.commit()
        raise HTTPException(status_code=404, detail="Real scan returned no jobs")
    snapshot_ids = insert_job_snapshots(conn, task=task, user_id=user_id, jobs=jobs, ts=ts)
    progress = json.loads(task["progress_json"] or "{}")
    progress["scanned"] = int(progress.get("scanned") or 0) + len(snapshot_ids)
    conn.execute(
        """
        UPDATE delivery_tasks
        SET status = 'running', progress_json = ?, started_at = COALESCE(started_at, ?),
            last_error = NULL, last_progress_at = ?, updated_at = ?
        WHERE id = ?
        """,
        (json_dumps(progress), ts, ts, ts, task["id"]),
    )
    return snapshot_ids


def should_stop_task(task_id: int, user_id: int) -> bool:
    with connect(DB_PATH) as conn:
        row = conn.execute(
            "SELECT status FROM delivery_tasks WHERE id = ? AND user_id = ?",
            (task_id, user_id),
        ).fetchone()
    return not row or row[0] == "cancelled"


def run_delivery_task_worker(task_id: int, user_id: int) -> None:
    ts = now_iso()
    previous_env = {
        "BOSS_FAST_MODE": os.environ.get("BOSS_FAST_MODE"),
        "BOSS_AI_REPLY": os.environ.get("BOSS_AI_REPLY"),
        "BOSS_RAG_ENABLE": os.environ.get("BOSS_RAG_ENABLE"),
        "BOSS_PROFILE_NAME": os.environ.get("BOSS_PROFILE_NAME"),
        "BOSS_CHROME_PORT": os.environ.get("BOSS_CHROME_PORT"),
    }
    try:
        os.environ["BOSS_FAST_MODE"] = "1"
        os.environ["BOSS_AI_REPLY"] = "0"
        os.environ["BOSS_RAG_ENABLE"] = "0"
        with connect(DB_PATH) as conn:
            conn.row_factory = __import__("sqlite3").Row
            task = conn.execute(
                "SELECT * FROM delivery_tasks WHERE id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchone()
            if task is None:
                return
            boss = conn.execute(
                "SELECT * FROM boss_accounts WHERE id = ? AND user_id = ?",
                (task["boss_account_id"], user_id),
            ).fetchone()
            profile = conn.execute(
                "SELECT * FROM profiles WHERE id = ? AND user_id = ?",
                (task["profile_id"], user_id),
            ).fetchone()
            boss_status = row_to_dict(boss).get("login_status") if boss is not None else ""
            if boss is None or boss_status not in {"logged_in", "local_confirmed"}:
                conn.execute(
                    "UPDATE delivery_tasks SET status = 'failed', last_error = ?, last_progress_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                    ("Please finish BOSS login before starting the task.", ts, ts, task_id, user_id),
                )
                conn.commit()
                return
            if profile is None:
                conn.execute(
                    "UPDATE delivery_tasks SET status = 'failed', last_error = ?, last_progress_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                    ("Profile not found for delivery task.", ts, ts, task_id, user_id),
                )
                conn.commit()
                return
            profile_config = profile_config_from_row(row_to_dict(profile))
            task_log_anchor = json.loads(task["progress_json"] or "{}").get("log_anchor") or {}
            keywords = json.loads(task["keywords"] or "[]")
            if not keywords:
                keywords = profile_config.get("target_titles") or ["测试开发"]
            target_count = max(1, min(int(task["target_apply_count"] or 2), 20))
            candidate_budget = max(target_count * 12, 20)
            progress = json.loads(task["progress_json"] or "{}")
            progress["fast_mode"] = True
            progress["candidate_budget"] = candidate_budget
            progress["stage"] = "fast_scan_match_apply"
            progress["profile_config"] = {
                "target_titles": profile_config.get("target_titles") or [],
                "skills": profile_config.get("skills") or [],
                "years_experience": profile_config.get("years_experience"),
            }
            progress["keywords"] = keywords
            conn.execute(
                "UPDATE delivery_tasks SET progress_json = ?, last_progress_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (json_dumps(progress), ts, ts, task_id, user_id),
            )
            conn.commit()
            config_override = {
                "profile": profile_config,
                "search": {
                    "keywords": keywords,
                    "city": task["city"] or "深圳",
                    "salary_range": salary_text_from_profile(profile_config),
                    "salary_target_min_k": profile_config.get("expected_salary_min_k") or 0,
                    "salary_target_max_k": profile_config.get("expected_salary_max_k") or 0,
                    "experience": f"{profile_config.get('years_experience') or 3}-10年",
                },
                "greetings": [
                    profile_greeting_template(profile_config),
                ],
                "limits": {
                    "daily_max": target_count,
                    "interval_min": 0,
                    "interval_max": 1,
                    "max_pages": max(1, min(int(os.environ.get("BOSS_SAAS_SCAN_MAX_PAGES", "1") or "1"), 3)),
                },
                "blacklist": {
                    "companies": profile_config.get("blacklist_companies") or [],
                    "title_keywords": ["实习", "应届", "助理"] + (profile_config.get("blacklist_keywords") or []),
                    "exclude_hr_title": [],
                },
                "match": {
                    "min_score": 55,
                },
            }
        from auth import BossAuth
        from main import cmd_run

        auth = get_boss_account_auth(user_id, int(task["boss_account_id"]))
        result = cmd_run(
            limit=target_count,
            dry_run=False,
            auth=auth,
            config_override=config_override,
            should_stop=lambda: should_stop_task(task_id, user_id),
            candidate_budget=candidate_budget,
        ) or {}
        applied_rows = read_apply_log_successes_since(task_log_anchor, limit=target_count)
        done_ts = now_iso()
        final_status = "cancelled" if should_stop_task(task_id, user_id) else "completed"
        with connect(DB_PATH) as conn:
            progress = json.loads(task["progress_json"] or "{}")
            run_summary = result.get("run_summary") or {}
            progress["applied"] = len(applied_rows)
            progress["matched"] = len(applied_rows)
            progress["skipped"] = int(run_summary.get("skipped") or 0)
            progress["considered"] = int(run_summary.get("considered") or run_summary.get("total") or 0)
            progress["stop_reason"] = result.get("stop_reason") or run_summary.get("stop_reason")
            progress["applied_jobs"] = applied_rows
            if not applied_rows and progress["considered"]:
                progress["last_note"] = f"本轮已检查 {progress['considered']} 个岗位，均未达到画像匹配/可沟通条件。"
                final_status = "no_match"
            conn.execute(
                """
                UPDATE delivery_tasks
                SET status = ?, progress_json = ?, started_at = COALESCE(started_at, ?),
                    ended_at = ?, last_error = NULL, last_progress_at = ?, updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                (final_status, json_dumps(progress), ts, done_ts, done_ts, done_ts, task_id, user_id),
            )
            conn.commit()
        log_operation(user_id=user_id, actor_type="user", action="delivery_task.start", target_type="delivery_task", target_id=task_id)
    except Exception as exc:
        fail_ts = now_iso()
        with connect(DB_PATH) as conn:
            conn.execute(
                "UPDATE delivery_tasks SET status = 'failed', last_error = ?, last_progress_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
                (str(exc), fail_ts, fail_ts, task_id, user_id),
            )
            conn.commit()
    finally:
        for key, value in previous_env.items():
            if value is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = value
        TASK_THREADS.pop(task_id, None)


def profile_greeting(profile: dict, job: dict) -> str:
    skills = parse_json_list(profile.get("skills"))
    titles = parse_json_list(profile.get("target_titles"))
    skill_text = "、".join(skills[:3]) if skills else "自动化测试和质量保障"
    title_text = "、".join(titles[:2]) if titles else "岗位"
    years = profile.get("years_experience")
    try:
        experience = f"{float(years):g}年" if years not in (None, "") else "多年"
    except (TypeError, ValueError):
        experience = "多年"
    return (
        f"您好，看到贵司{job.get('title') or '岗位'}在招。"
        f"我关注{title_text}方向，有{experience}相关经验，熟悉{skill_text}，方便了解下团队技术栈和岗位职责吗？"
    )


def apply_log_anchor() -> dict:
    path = ROOT / "data" / ApplyLogger.LOG_FILE
    try:
        stat = path.stat()
        return {"path": str(path), "size": stat.st_size}
    except FileNotFoundError:
        return {"path": str(path), "size": 0}


def read_apply_log_successes_since(anchor: dict, *, limit: int) -> list[dict]:
    import csv
    import io

    path = ROOT / "data" / ApplyLogger.LOG_FILE
    if not path.exists():
        return []
    try:
        start = max(0, int((anchor or {}).get("size") or 0))
    except Exception:
        start = 0
    with path.open("r", encoding="utf-8", newline="") as handle:
        handle.seek(start)
        text = handle.read()
    if not text:
        return []
    rows = []
    for row in csv.reader(io.StringIO(text)):
        if len(row) < 7 or row[0] == "时间" or row[5] != "success":
            continue
        rows.append(
            {
                "time": row[0],
                "company": row[1],
                "title": row[2],
                "salary_text": row[3],
                "source_url": row[4],
                "chat_message": row[6],
            }
        )
    return rows[: max(1, min(limit, 20))]


def classify_risk(intent: str, text: str) -> str:
    high = {"ask_identity_info"}
    medium = {"interview_invite", "ask_contact", "ask_outsource", "ask_overtime", "ask_project", "ask_tech_detail"}
    if intent in high:
        return "high"
    if intent in medium:
        return "medium"
    if any(word in (text or "") for word in ["最终", "保证", "银行卡", "社保", "合同", "背调", "身份证"]):
        return "high"
    return "low"


def send_policy_for(mode: str, risk_level: str) -> str:
    if mode == "managed" and risk_level == "low":
        return "auto_send"
    return "require_confirm"


@app.post("/api/delivery-tasks")
def create_delivery_task(payload: DeliveryTaskRequest, user: dict = Depends(current_user)) -> dict:
    allowed_modes = {"manual", "confirm_apply", "auto_apply", "recommend_only"}
    if payload.mode not in allowed_modes:
        raise HTTPException(status_code=400, detail="Invalid delivery task mode")
    if not payload.keywords:
        raise HTTPException(status_code=400, detail="At least one keyword is required")
    ts = now_iso()
    progress = {
        "scanned": 0,
        "matched": 0,
        "applied": 0,
        "skipped": 0,
        "mode": payload.mode,
    }
    with connect(DB_PATH) as conn:
        assert_owned_record(conn, "boss_accounts", payload.boss_account_id, user["id"])
        assert_owned_record(conn, "profiles", payload.profile_id, user["id"])
        cur = conn.execute(
            """
            INSERT INTO delivery_tasks(
              user_id, boss_account_id, profile_id, mode, status, keywords, city,
              target_apply_count, run_until_no_match, progress_json, last_progress_at,
              last_error, started_at, ended_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, 'draft', ?, ?, ?, ?, ?, ?, NULL, NULL, NULL, ?, ?)
            """,
            (
                user["id"],
                payload.boss_account_id,
                payload.profile_id,
                payload.mode,
                json_dumps(payload.keywords),
                payload.city,
                payload.target_apply_count,
                int(payload.run_until_no_match),
                json_dumps(progress),
                ts,
                ts,
                ts,
            ),
        )
        task_id = int(cur.lastrowid)
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="delivery_task.create", target_type="delivery_task", target_id=task_id)
    return {"id": task_id, "status": "draft", "mode": payload.mode, "progress": progress}


@app.get("/api/delivery-tasks")
def list_delivery_tasks(user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            """
            SELECT delivery_tasks.*,
                   boss_accounts.display_name AS boss_account_name,
                   profiles.name AS profile_name
            FROM delivery_tasks
            JOIN boss_accounts ON boss_accounts.id = delivery_tasks.boss_account_id
            JOIN profiles ON profiles.id = delivery_tasks.profile_id
            WHERE delivery_tasks.user_id = ?
            ORDER BY delivery_tasks.id DESC
            """,
            (user["id"],),
        ).fetchall()
    items = []
    for row in rows:
        item = parse_json_fields(row_to_dict(row), ["keywords", "progress_json"])
        items.append(normalize_local_execution_task(item))
    return {"items": items}


@app.post("/api/boss-accounts/{account_id}/login-session")
def prepare_login_session(account_id: int, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    login_url = "https://www.zhipin.com/web/user/"
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        assert_owned_record(conn, "boss_accounts", account_id, user["id"])
        worker_id = f"worker-{secrets.token_hex(6)}"
        cur = conn.execute(
            """
            INSERT INTO browser_sessions(
              user_id, boss_account_id, worker_id, session_status,
              last_url, last_screenshot_url, started_at, ended_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, NULL, ?, NULL, ?, ?)
            """,
            (user["id"], account_id, worker_id, "pending_user_login", login_url, ts, ts, ts),
        )
        session_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE boss_accounts SET login_status = 'local_confirmed', last_check_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, account_id),
        )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="boss.login.prepare", target_type="browser_session", target_id=session_id)
    return {
        "login_session_id": session_id,
        "worker_id": worker_id,
        "login_status": "local_confirmed",
        "login_url_or_qr_state": login_url,
        "reused": False,
        "already_logged_in": True,
        "reused_account_id": account_id,
        "reused_user_id": user["id"],
    }


@app.post("/api/boss-accounts/{account_id}/local-login-confirm")
def confirm_local_boss_login(account_id: int, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        assert_owned_record(conn, "boss_accounts", account_id, user["id"])
        session = conn.execute(
            """
            SELECT id
            FROM browser_sessions
            WHERE user_id = ? AND boss_account_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (user["id"], account_id),
        ).fetchone()
        conn.execute(
            """
            UPDATE boss_accounts
            SET login_status = 'local_confirmed', last_login_at = ?, last_check_at = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (ts, ts, ts, account_id, user["id"]),
        )
        if session is not None:
            conn.execute(
                """
                UPDATE browser_sessions
                SET session_status = 'local_confirmed', last_url = ?, ended_at = COALESCE(ended_at, ?), updated_at = ?
                WHERE id = ? AND user_id = ?
                """,
                ("https://www.zhipin.com/web/user/", ts, ts, session["id"], user["id"]),
            )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="boss.login.local_confirm", target_type="boss_account", target_id=account_id)
    return {"id": account_id, "login_status": "local_confirmed", "last_login_at": ts, "last_url": "https://www.zhipin.com/web/user/"}


@app.get("/api/boss-accounts/{account_id}/login-status")
def boss_login_status(account_id: int, user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        row = conn.execute(
            """
            SELECT id, display_name, login_status, last_login_at, last_check_at, status
            FROM boss_accounts
            WHERE id = ? AND user_id = ?
            """,
            (account_id, user["id"]),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="BOSS account not found")
        session = conn.execute(
            """
            SELECT id, session_status, last_url, last_screenshot_url, updated_at
            FROM browser_sessions
            WHERE user_id = ? AND boss_account_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (user["id"], account_id),
        ).fetchone()
        payload = row_to_dict(row)
        if session is not None:
            payload["login_session_id"] = session["id"]
            payload["login_status"] = session["session_status"]
            payload["last_url"] = session["last_url"]
            payload["last_screenshot_url"] = session["last_screenshot_url"]
            payload["last_check_at"] = session["updated_at"]
        return payload


@app.post("/api/delivery-tasks/{task_id}/start")
def start_delivery_task(task_id: int, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        assert_owned_record(conn, "delivery_tasks", task_id, user["id"])
        task = conn.execute(
            """
            SELECT delivery_tasks.*, boss_accounts.login_status, profiles.name AS profile_name,
                   profiles.target_titles, profiles.target_cities, profiles.expected_salary_min_k,
                   profiles.expected_salary_max_k, profiles.years_experience, profiles.skills,
                   profiles.blacklist_companies, profiles.blacklist_keywords
            FROM delivery_tasks
            JOIN boss_accounts ON boss_accounts.id = delivery_tasks.boss_account_id
            JOIN profiles ON profiles.id = delivery_tasks.profile_id
            WHERE delivery_tasks.id = ? AND delivery_tasks.user_id = ?
            """,
            (task_id, user["id"]),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Delivery task not found")
        task_dict = row_to_dict(task)
        profile_config = profile_config_from_row(
            {
                "id": task_dict.get("profile_id"),
                "name": task_dict.get("profile_name"),
                "target_titles": task_dict.get("target_titles"),
                "skills": task_dict.get("skills"),
                "years_experience": task_dict.get("years_experience"),
                "expected_salary_min_k": task_dict.get("expected_salary_min_k"),
                "expected_salary_max_k": task_dict.get("expected_salary_max_k"),
                "blacklist_companies": task_dict.get("blacklist_companies"),
                "blacklist_keywords": task_dict.get("blacklist_keywords"),
            }
        )
        keywords = json.loads(task_dict.get("keywords") or "[]")
        if not keywords:
            keywords = profile_config.get("target_titles") or ["测试开发"]
        target_count = max(1, min(int(task_dict.get("target_apply_count") or 2), 20))
        candidate_budget = max(target_count * 12, 20)
        progress = json.loads(task_dict.get("progress_json") or "{}")
        progress["log_anchor"] = apply_log_anchor()
        progress["applied_jobs"] = []
        progress["applied"] = 0
        progress["matched"] = 0
        progress["skipped"] = 0
        progress["stage"] = "waiting_client_worker"
        worker_payload = {
            "task_id": task_id,
            "target_count": target_count,
            "candidate_budget": candidate_budget,
            "config_override": {
                "profile": profile_config,
                "search": {
                    "keywords": keywords,
                    "city": task_dict.get("city") or "深圳",
                    "salary_range": salary_text_from_profile(profile_config),
                    "salary_target_min_k": profile_config.get("expected_salary_min_k") or 0,
                    "salary_target_max_k": profile_config.get("expected_salary_max_k") or 0,
                    "experience": f"{profile_config.get('years_experience') or 3}-10年",
                },
                "greetings": [profile_greeting_template(profile_config)],
                "limits": {
                    "daily_max": target_count,
                    "interval_min": 0,
                    "interval_max": 1,
                    "max_pages": max(1, min(int(os.environ.get("BOSS_SAAS_SCAN_MAX_PAGES", "1") or "1"), 3)),
                },
                "blacklist": {
                    "companies": profile_config.get("blacklist_companies") or [],
                    "title_keywords": ["实习", "应届", "助理"] + (profile_config.get("blacklist_keywords") or []),
                    "exclude_hr_title": [],
                },
                "match": {"min_score": 55},
            },
        }
        conn.execute(
            "UPDATE delivery_tasks SET status = 'waiting_client_worker', progress_json = ?, started_at = ?, ended_at = NULL, last_error = NULL, last_progress_at = ?, updated_at = ? WHERE id = ? AND user_id = ?",
            (json_dumps(progress), ts, ts, ts, task_id, user["id"]),
        )
        conn.commit()
    return {"id": task_id, "status": "waiting_client_worker", "worker_payload": worker_payload}


@app.post("/api/delivery-tasks/{task_id}/scan")
def scan_delivery_task(task_id: int, payload: JobScanRequest, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        task = conn.execute(
            "SELECT * FROM delivery_tasks WHERE id = ? AND user_id = ?",
            (task_id, user["id"]),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Delivery task not found")
        keywords = json.loads(task["keywords"] or "[]")
        keyword = payload.keyword or (keywords[0] if keywords else "")
        if not keyword:
            raise HTTPException(status_code=400, detail="No keyword available for scan")
        if payload.dry_run:
            jobs = [build_dry_run_job(keyword, payload.city or task["city"], task_id)]
            snapshot_ids = insert_job_snapshots(conn, task=row_to_dict(task), user_id=user["id"], jobs=jobs, ts=ts)
            progress = json.loads(task["progress_json"] or "{}")
            progress["scanned"] = int(progress.get("scanned") or 0) + len(snapshot_ids)
            conn.execute(
                """
                UPDATE delivery_tasks
                SET progress_json = ?, last_progress_at = ?, updated_at = ?
                WHERE id = ?
                """,
                (json_dumps(progress), ts, ts, task_id),
            )
        else:
            snapshot_ids = run_real_scan_for_task(
                conn,
                task=row_to_dict(task),
                user_id=user["id"],
                keyword=payload.keyword,
                city=payload.city,
                ts=ts,
            )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="worker", action="job.scan", target_type="job_snapshot", target_id=",".join(map(str, snapshot_ids)))
    return {"task_id": task_id, "job_snapshot_ids": snapshot_ids, "scanned": len(snapshot_ids), "dry_run": payload.dry_run}


@app.get("/api/delivery-tasks/{task_id}/jobs")
def list_task_jobs(task_id: int, user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        assert_owned_record(conn, "delivery_tasks", task_id, user["id"])
        rows = conn.execute(
            "SELECT * FROM job_snapshots WHERE task_id = ? AND user_id = ? ORDER BY id DESC",
            (task_id, user["id"]),
        ).fetchall()
    return {"items": [parse_json_fields(row_to_dict(row), ["tags", "raw_snapshot"]) for row in rows]}


@app.get("/api/delivery-tasks/{task_id}/applied-jobs")
def list_applied_jobs(task_id: int, user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        assert_owned_record(conn, "delivery_tasks", task_id, user["id"])
        task = conn.execute(
            "SELECT city, target_apply_count, progress_json FROM delivery_tasks WHERE id = ? AND user_id = ?",
            (task_id, user["id"]),
        ).fetchone()
    progress = json.loads(task["progress_json"] or "{}") if task else {}
    rows = progress.get("applied_jobs") if isinstance(progress.get("applied_jobs"), list) else []
    city = task["city"] if task else ""
    items = [
        {
            "title": row.get("title") or "-",
            "company": row.get("company") or "-",
            "salary_text": row.get("salary_text") or "-",
            "city": city,
            "chat_message": row.get("chat_message") or "-",
        }
        for row in rows
    ]
    return {"items": items}


@app.post("/api/jobs/{job_id}/match")
def match_job(job_id: int, user: dict = Depends(current_user)) -> dict:
    from jd_matcher import score_job

    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        job = conn.execute(
            """
            SELECT job_snapshots.*, delivery_tasks.profile_id,
                   profiles.target_titles, profiles.skills, profiles.years_experience,
                   profiles.expected_salary_min_k, profiles.expected_salary_max_k
            FROM job_snapshots
            JOIN delivery_tasks ON delivery_tasks.id = job_snapshots.task_id
            JOIN profiles ON profiles.id = delivery_tasks.profile_id
            WHERE job_snapshots.id = ? AND job_snapshots.user_id = ?
            """,
            (job_id, user["id"]),
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="Job snapshot not found")
        job_payload = {
            "title": job["title"],
            "company": job["company"],
            "salary": job["salary_text"],
            "jd": job["jd_text"],
            "url": job["source_url"],
            "profile": profile_config_from_row(row_to_dict(job)),
        }
        score, reasons, hard_skip = score_job(job_payload, job_payload["profile"])
        decision = "skip" if hard_skip or score < 60 else "apply"
        cur = conn.execute(
            """
            INSERT INTO job_match_results(
              job_snapshot_id, task_id, profile_id, score, decision, reason, hard_skip, ai_review_json, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, NULL, ?)
            """,
            (job_id, job["task_id"], job["profile_id"], score, decision, " | ".join(reasons), int(hard_skip), ts),
        )
        match_id = int(cur.lastrowid)
        task = conn.execute("SELECT progress_json FROM delivery_tasks WHERE id = ?", (job["task_id"],)).fetchone()
        progress = json.loads(task["progress_json"] or "{}")
        if decision == "apply":
            progress["matched"] = int(progress.get("matched") or 0) + 1
        else:
            progress["skipped"] = int(progress.get("skipped") or 0) + 1
        conn.execute(
            "UPDATE delivery_tasks SET progress_json = ?, last_progress_at = ?, updated_at = ? WHERE id = ?",
            (json_dumps(progress), ts, ts, job["task_id"]),
        )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="worker", action="job.match", target_type="job_match_result", target_id=match_id)
    return {"id": match_id, "job_snapshot_id": job_id, "score": score, "decision": decision, "reason": " | ".join(reasons)}


@app.post("/api/jobs/{job_id}/confirm-apply")
def confirm_apply_job(job_id: int, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        job = conn.execute(
            """
            SELECT job_snapshots.*, delivery_tasks.mode, delivery_tasks.profile_id,
                   profiles.target_titles, profiles.skills, profiles.years_experience,
                   profiles.expected_salary_min_k, profiles.expected_salary_max_k
            FROM job_snapshots
            JOIN delivery_tasks ON delivery_tasks.id = job_snapshots.task_id
            JOIN profiles ON profiles.id = delivery_tasks.profile_id
            WHERE job_snapshots.id = ? AND job_snapshots.user_id = ?
            """,
            (job_id, user["id"]),
        ).fetchone()
        if job is None:
            raise HTTPException(status_code=404, detail="Job snapshot not found")
        latest_match = conn.execute(
            """
            SELECT decision, score FROM job_match_results
            WHERE job_snapshot_id = ?
            ORDER BY id DESC
            LIMIT 1
            """,
            (job_id,),
        ).fetchone()
        if latest_match is not None and latest_match["decision"] == "skip":
            raise HTTPException(status_code=409, detail="Job match decision is skip")
        greeting = profile_greeting(row_to_dict(job), row_to_dict(job))
        status = "pending_user_confirm" if job["mode"] == "confirm_apply" else "applied"
        applied_at = None if status == "pending_user_confirm" else ts
        cur = conn.execute(
            """
            INSERT INTO delivery_records(
              task_id, job_snapshot_id, user_id, boss_account_id, profile_id, mode,
              status, greeting_text, error_message, applied_at, created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?)
            """,
            (
                job["task_id"],
                job_id,
                user["id"],
                job["boss_account_id"],
                job["profile_id"],
                job["mode"],
                status,
                greeting,
                applied_at,
                ts,
            ),
        )
        record_id = int(cur.lastrowid)
        task = conn.execute("SELECT progress_json FROM delivery_tasks WHERE id = ?", (job["task_id"],)).fetchone()
        progress = json.loads(task["progress_json"] or "{}")
        if status == "applied":
            progress["applied"] = int(progress.get("applied") or 0) + 1
        conn.execute(
            "UPDATE delivery_tasks SET progress_json = ?, last_progress_at = ?, updated_at = ? WHERE id = ?",
            (json_dumps(progress), ts, ts, job["task_id"]),
        )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action="job.apply", target_type="delivery_record", target_id=record_id)
    return {"id": record_id, "status": status, "greeting_text": greeting}


@app.get("/api/delivery-tasks/{task_id}/delivery-records")
def list_delivery_records(task_id: int, user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        assert_owned_record(conn, "delivery_tasks", task_id, user["id"])
        rows = conn.execute(
            """
            SELECT delivery_records.*, job_snapshots.title, job_snapshots.company
            FROM delivery_records
            JOIN job_snapshots ON job_snapshots.id = delivery_records.job_snapshot_id
            WHERE delivery_records.task_id = ? AND delivery_records.user_id = ?
            ORDER BY delivery_records.id DESC
            """,
            (task_id, user["id"]),
        ).fetchall()
    return {"items": [row_to_dict(row) for row in rows]}


@app.post("/api/messages/threads")
def create_thread(payload: ThreadRequest, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        assert_owned_record(conn, "boss_accounts", payload.boss_account_id, user["id"])
        if payload.job_snapshot_id is not None:
            assert_owned_record(conn, "job_snapshots", payload.job_snapshot_id, user["id"])
        cur = conn.execute(
            """
            INSERT INTO conversation_threads(
              user_id, boss_account_id, job_snapshot_id, company, hr_name, job_title,
              stage, last_intent, last_message_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, 'open', NULL, NULL, ?, ?)
            """,
            (
                user["id"],
                payload.boss_account_id,
                payload.job_snapshot_id,
                payload.company,
                payload.hr_name,
                payload.job_title,
                ts,
                ts,
            ),
        )
        thread_id = int(cur.lastrowid)
        conn.commit()
    log_operation(user_id=user["id"], actor_type="worker", action="chat.thread.create", target_type="conversation_thread", target_id=thread_id)
    return {"id": thread_id, "stage": "open"}


@app.post("/api/messages/threads/{thread_id}/messages")
def append_message(thread_id: int, payload: MessageRequest, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        assert_owned_record(conn, "conversation_threads", thread_id, user["id"])
        cur = conn.execute(
            """
            INSERT INTO conversation_messages(thread_id, user_id, sender_type, message_text, message_time, raw_message, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (thread_id, user["id"], payload.sender_type, payload.message_text, ts, json_dumps(payload.raw_message or {}), ts),
        )
        message_id = int(cur.lastrowid)
        conn.execute(
            "UPDATE conversation_threads SET last_message_at = ?, updated_at = ? WHERE id = ?",
            (ts, ts, thread_id),
        )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="worker", action="chat.message.create", target_type="conversation_message", target_id=message_id)
    return {"id": message_id, "thread_id": thread_id}


@app.get("/api/messages/threads")
def list_threads(user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            "SELECT * FROM conversation_threads WHERE user_id = ? ORDER BY updated_at DESC, id DESC",
            (user["id"],),
        ).fetchall()
    return {"items": [row_to_dict(row) for row in rows]}


@app.post("/api/messages/threads/{thread_id}/reply-suggestions")
def generate_reply_suggestion(thread_id: int, user: dict = Depends(current_user)) -> dict:
    from reply_engine import MessageClassifier, ReplyGenerator
    from reply_guard import sanitize_reply

    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        thread = conn.execute(
            "SELECT * FROM conversation_threads WHERE id = ? AND user_id = ?",
            (thread_id, user["id"]),
        ).fetchone()
        if thread is None:
            raise HTTPException(status_code=404, detail="Conversation thread not found")
        rows = conn.execute(
            "SELECT * FROM conversation_messages WHERE thread_id = ? AND user_id = ? ORDER BY id ASC",
            (thread_id, user["id"]),
        ).fetchall()
        if not rows:
            raise HTTPException(status_code=400, detail="No messages in thread")
        messages = [{"role": row["sender_type"], "text": row["message_text"]} for row in rows if row["sender_type"] in {"hr", "me"}]
        latest_message = rows[-1]
        intent = MessageClassifier.classify(messages)
        raw_reply = ReplyGenerator.generate(intent, messages, row_to_dict(thread))
        suggested_text, notes = sanitize_reply(raw_reply, intent=intent)
        risk_level = classify_risk(intent, latest_message["message_text"])
        task = conn.execute(
            """
            SELECT delivery_tasks.id, delivery_tasks.mode
            FROM delivery_tasks
            JOIN job_snapshots ON job_snapshots.task_id = delivery_tasks.id
            WHERE job_snapshots.id = ? AND delivery_tasks.user_id = ?
            ORDER BY delivery_tasks.id DESC
            LIMIT 1
            """,
            (thread["job_snapshot_id"], user["id"]),
        ).fetchone() if thread["job_snapshot_id"] else None
        task_id = task["id"] if task else None
        mode = task["mode"] if task else "recommend_only"
        send_policy = send_policy_for(mode, risk_level)
        status = "sent" if send_policy == "auto_send" and suggested_text else "pending_confirm"
        sent_at = ts if status == "sent" else None
        cur = conn.execute(
            """
            INSERT INTO reply_suggestions(
              thread_id, message_id, task_id, user_id, intent, risk_level, suggested_text,
              send_policy, status, safety_notes, confirmed_by_user_at, sent_at, created_at, updated_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL, ?, ?, ?)
            """,
            (
                thread_id,
                latest_message["id"],
                task_id,
                user["id"],
                intent,
                risk_level,
                suggested_text,
                send_policy,
                status,
                json_dumps(notes),
                sent_at,
                ts,
                ts,
            ),
        )
        suggestion_id = int(cur.lastrowid)
        if risk_level in {"medium", "high"}:
            conn.execute(
                """
                INSERT INTO risk_events(
                  user_id, task_id, boss_account_id, event_type, risk_level,
                  message, action_taken, screenshot_url, raw_context, created_at
                )
                VALUES (?, ?, ?, 'reply_requires_confirmation', ?, ?, 'created_pending_confirmation', NULL, ?, ?)
                """,
                (
                    user["id"],
                    task_id,
                    thread["boss_account_id"],
                    risk_level,
                    latest_message["message_text"],
                    json_dumps({"thread_id": thread_id, "reply_suggestion_id": suggestion_id, "intent": intent}),
                    ts,
                ),
            )
        conn.execute(
            "UPDATE conversation_threads SET last_intent = ?, updated_at = ? WHERE id = ?",
            (intent, ts, thread_id),
        )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="worker", action="reply.generate", target_type="reply_suggestion", target_id=suggestion_id)
    return {
        "id": suggestion_id,
        "intent": intent,
        "risk_level": risk_level,
        "send_policy": send_policy,
        "status": status,
        "suggested_text": suggested_text,
        "safety_notes": notes,
    }


@app.get("/api/reply-suggestions")
def list_reply_suggestions(user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            "SELECT * FROM reply_suggestions WHERE user_id = ? ORDER BY id DESC",
            (user["id"],),
        ).fetchall()
    return {"items": [parse_json_fields(row_to_dict(row), ["safety_notes"]) for row in rows]}


def update_task_status(task_id: int, status: str, user: dict) -> dict:
    ts = now_iso()
    ended_at = ts if status in {"cancelled", "completed", "no_match"} else None
    with connect(DB_PATH) as conn:
        assert_owned_record(conn, "delivery_tasks", task_id, user["id"])
        conn.execute(
            """
            UPDATE delivery_tasks
            SET status = ?, ended_at = COALESCE(?, ended_at), last_progress_at = ?, updated_at = ?
            WHERE id = ?
            """,
            (status, ended_at, ts, ts, task_id),
        )
        conn.commit()
    log_operation(user_id=user["id"], actor_type="user", action=f"delivery_task.{status}", target_type="delivery_task", target_id=task_id)
    return {"id": task_id, "status": status}


@app.post("/api/delivery-tasks/{task_id}/pause")
def pause_delivery_task(task_id: int, user: dict = Depends(current_user)) -> dict:
    return update_task_status(task_id, "paused", user)


@app.post("/api/delivery-tasks/{task_id}/resume")
def resume_delivery_task(task_id: int, user: dict = Depends(current_user)) -> dict:
    return update_task_status(task_id, "running", user)


@app.post("/api/delivery-tasks/{task_id}/cancel")
def cancel_delivery_task(task_id: int, user: dict = Depends(current_user)) -> dict:
    return update_task_status(task_id, "cancelled", user)


@app.get("/api/delivery-tasks/{task_id}/progress")
def task_progress(task_id: int, user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        row = conn.execute(
            """
            SELECT delivery_tasks.id, delivery_tasks.status, delivery_tasks.progress_json,
                   delivery_tasks.last_progress_at, delivery_tasks.last_error,
                   boss_accounts.login_status
            FROM delivery_tasks
            JOIN boss_accounts ON boss_accounts.id = delivery_tasks.boss_account_id
            WHERE delivery_tasks.id = ? AND delivery_tasks.user_id = ?
            """,
            (task_id, user["id"]),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Delivery task not found")
    payload = row_to_dict(row)
    payload = parse_json_fields(payload, ["progress_json"])
    return normalize_local_execution_task(payload)


@app.post("/api/delivery-tasks/{task_id}/heartbeat")
def task_heartbeat(task_id: int, payload: HeartbeatRequest, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        task = conn.execute(
            "SELECT progress_json FROM delivery_tasks WHERE id = ? AND user_id = ?",
            (task_id, user["id"]),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Delivery task not found")
        progress = json.loads(task["progress_json"] or "{}")
        if payload.progress:
            progress.update(payload.progress)
        progress["last_heartbeat_at"] = ts
        progress["worker_id"] = payload.worker_id or progress.get("worker_id")
        conn.execute(
            "UPDATE delivery_tasks SET progress_json = ?, last_progress_at = ?, updated_at = ? WHERE id = ?",
            (json_dumps(progress), ts, ts, task_id),
        )
        conn.commit()
    log_operation(
        user_id=user["id"],
        task_id=task_id,
        actor_type="worker",
        action="delivery_task.heartbeat",
        target_type="delivery_task",
        target_id=task_id,
        message=payload.note,
        metadata={"worker_id": payload.worker_id, "progress": payload.progress or {}},
    )
    return {"id": task_id, "status": "heartbeat", "last_heartbeat_at": ts, "progress": progress}


@app.post("/api/delivery-tasks/{task_id}/agent-complete")
def task_agent_complete(task_id: int, payload: AgentCompleteRequest, user: dict = Depends(current_user)) -> dict:
    ts = now_iso()
    final_status = payload.status
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        task = conn.execute(
            "SELECT progress_json FROM delivery_tasks WHERE id = ? AND user_id = ?",
            (task_id, user["id"]),
        ).fetchone()
        if task is None:
            raise HTTPException(status_code=404, detail="Delivery task not found")
        progress = json.loads(task["progress_json"] or "{}")
        if payload.progress:
            progress.update(payload.progress)
        applied_jobs = payload.applied_jobs or progress.get("applied_jobs") or []
        progress["applied_jobs"] = applied_jobs
        progress["applied"] = int(progress.get("applied") or len(applied_jobs))
        progress["considered"] = int(progress.get("considered") or progress.get("scanned") or 0)
        progress["stage"] = f"agent_{final_status}"
        progress["last_note"] = payload.message or progress.get("last_note")
        progress["last_heartbeat_at"] = ts
        progress["worker_id"] = payload.worker_id or progress.get("worker_id")
        if final_status == "completed" and progress["applied"] <= 0:
            final_status = "no_match"
        conn.execute(
            """
            UPDATE delivery_tasks
            SET status = ?, progress_json = ?, ended_at = ?, last_error = ?, last_progress_at = ?, updated_at = ?
            WHERE id = ? AND user_id = ?
            """,
            (
                final_status,
                json_dumps(progress),
                ts,
                payload.message if final_status == "failed" else None,
                ts,
                ts,
                task_id,
                user["id"],
            ),
        )
        conn.commit()
    log_operation(
        user_id=user["id"],
        task_id=task_id,
        actor_type="worker",
        action=f"delivery_task.agent_{final_status}",
        target_type="delivery_task",
        target_id=task_id,
        message=payload.message,
        metadata={"worker_id": payload.worker_id, "progress": payload.progress or {}, "applied_jobs": applied_jobs},
    )
    return {"id": task_id, "status": final_status, "progress": progress}


@app.get("/api/delivery-tasks/{task_id}/events")
def task_events(task_id: int, user: dict = Depends(current_user)) -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        assert_owned_record(conn, "delivery_tasks", task_id, user["id"])
        rows = conn.execute(
            """
            SELECT * FROM operation_logs
            WHERE user_id = ? AND (
              (target_type = 'delivery_task' AND target_id = ?)
              OR task_id = ?
            )
            ORDER BY id DESC
            """,
            (user["id"], str(task_id), task_id),
        ).fetchall()
    return {"items": [parse_json_fields(row_to_dict(row), ["metadata"]) for row in rows]}


@app.get("/api/admin/tasks")
def admin_tasks() -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            """
            SELECT delivery_tasks.*, users.email AS user_email, boss_accounts.display_name AS boss_account_name
            FROM delivery_tasks
            JOIN users ON users.id = delivery_tasks.user_id
            JOIN boss_accounts ON boss_accounts.id = delivery_tasks.boss_account_id
            ORDER BY delivery_tasks.id DESC
            """
        ).fetchall()
    return {"items": [parse_json_fields(row_to_dict(row), ["keywords", "progress_json"]) for row in rows]}


@app.get("/api/admin/browser-sessions")
def admin_browser_sessions() -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            """
            SELECT browser_sessions.*, users.email AS user_email, boss_accounts.display_name AS boss_account_name
            FROM browser_sessions
            JOIN users ON users.id = browser_sessions.user_id
            JOIN boss_accounts ON boss_accounts.id = browser_sessions.boss_account_id
            ORDER BY browser_sessions.id DESC
            """
        ).fetchall()
    return {"items": [row_to_dict(row) for row in rows]}


@app.get("/api/admin/risk-events")
def admin_risk_events() -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            """
            SELECT risk_events.*, users.email AS user_email
            FROM risk_events
            JOIN users ON users.id = risk_events.user_id
            ORDER BY risk_events.id DESC
            """
        ).fetchall()
    return {"items": [parse_json_fields(row_to_dict(row), ["raw_context"]) for row in rows]}


@app.get("/api/admin/users")
def admin_users() -> dict:
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute(
            """
            SELECT users.id, users.email, users.phone, users.status, users.created_at, users.updated_at,
                   COUNT(resumes.id) AS resume_count,
                   COUNT(profiles.id) AS profile_count
            FROM users
            LEFT JOIN resumes ON resumes.user_id = users.id
            LEFT JOIN profiles ON profiles.user_id = users.id
            GROUP BY users.id
            ORDER BY users.id DESC
            """
        ).fetchall()
    return {"items": [row_to_dict(row) for row in rows]}


@app.get("/api/admin/operation-logs")
def admin_operation_logs(limit: int = 100) -> dict:
    limit = max(1, min(limit, 500))
    with connect(DB_PATH) as conn:
        conn.row_factory = __import__("sqlite3").Row
        rows = conn.execute("SELECT * FROM operation_logs ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
    return {"items": [row_to_dict(row) for row in rows]}


@app.exception_handler(HTTPException)
async def http_exception_handler(_, exc: HTTPException):
    return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
