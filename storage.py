import csv
import json
import sqlite3
from pathlib import Path


ROOT = Path(__file__).resolve().parent
DATA = ROOT / "data"
DB_PATH = DATA / "boss_data.db"


SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  email TEXT UNIQUE,
  phone TEXT,
  password_hash TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS auth_sessions (
  token TEXT PRIMARY KEY,
  user_id INTEGER NOT NULL,
  created_at TEXT NOT NULL,
  expires_at TEXT,
  revoked_at TEXT,
  FOREIGN KEY(user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS resumes (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  file_url TEXT,
  file_type TEXT,
  raw_text TEXT,
  parse_status TEXT NOT NULL DEFAULT 'pending',
  parsed_json TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS profiles (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  resume_id INTEGER,
  name TEXT,
  target_titles TEXT,
  target_cities TEXT,
  expected_salary_min_k INTEGER,
  expected_salary_max_k INTEGER,
  years_experience REAL,
  current_status TEXT,
  arrival_time TEXT,
  skills TEXT,
  projects TEXT,
  industry_preferences TEXT,
  company_preferences TEXT,
  filter_outsource INTEGER NOT NULL DEFAULT 0,
  filter_onsite INTEGER NOT NULL DEFAULT 0,
  filter_big_small_week INTEGER NOT NULL DEFAULT 0,
  filter_sales INTEGER NOT NULL DEFAULT 0,
  blacklist_companies TEXT,
  blacklist_keywords TEXT,
  confirmed_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(user_id) REFERENCES users(id),
  FOREIGN KEY(resume_id) REFERENCES resumes(id)
);

CREATE TABLE IF NOT EXISTS boss_accounts (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  display_name TEXT,
  login_status TEXT NOT NULL DEFAULT 'not_logged_in',
  encrypted_storage_state TEXT,
  last_login_at TEXT,
  last_check_at TEXT,
  status TEXT NOT NULL DEFAULT 'active',
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS delivery_tasks (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  boss_account_id INTEGER NOT NULL,
  profile_id INTEGER NOT NULL,
  mode TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'draft',
  keywords TEXT NOT NULL,
  city TEXT,
  target_apply_count INTEGER NOT NULL DEFAULT 0,
  run_until_no_match INTEGER NOT NULL DEFAULT 0,
  progress_json TEXT,
  last_progress_at TEXT,
  last_error TEXT,
  started_at TEXT,
  ended_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(user_id) REFERENCES users(id),
  FOREIGN KEY(boss_account_id) REFERENCES boss_accounts(id),
  FOREIGN KEY(profile_id) REFERENCES profiles(id)
);

CREATE TABLE IF NOT EXISTS browser_sessions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  boss_account_id INTEGER NOT NULL,
  worker_id TEXT,
  session_status TEXT NOT NULL DEFAULT 'prepared',
  last_url TEXT,
  last_screenshot_url TEXT,
  started_at TEXT,
  ended_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(user_id) REFERENCES users(id),
  FOREIGN KEY(boss_account_id) REFERENCES boss_accounts(id)
);

CREATE TABLE IF NOT EXISTS job_snapshots (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  boss_account_id INTEGER NOT NULL,
  source_url TEXT,
  title TEXT,
  company TEXT,
  city TEXT,
  salary_text TEXT,
  salary_min_k INTEGER,
  salary_max_k INTEGER,
  tags TEXT,
  jd_text TEXT,
  raw_snapshot TEXT,
  first_seen_at TEXT NOT NULL,
  created_at TEXT NOT NULL,
  FOREIGN KEY(task_id) REFERENCES delivery_tasks(id),
  FOREIGN KEY(user_id) REFERENCES users(id),
  FOREIGN KEY(boss_account_id) REFERENCES boss_accounts(id)
);

CREATE TABLE IF NOT EXISTS job_match_results (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  job_snapshot_id INTEGER NOT NULL,
  task_id INTEGER NOT NULL,
  profile_id INTEGER NOT NULL,
  score INTEGER NOT NULL,
  decision TEXT NOT NULL,
  reason TEXT,
  hard_skip INTEGER NOT NULL DEFAULT 0,
  ai_review_json TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(job_snapshot_id) REFERENCES job_snapshots(id),
  FOREIGN KEY(task_id) REFERENCES delivery_tasks(id),
  FOREIGN KEY(profile_id) REFERENCES profiles(id)
);

CREATE TABLE IF NOT EXISTS delivery_records (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  task_id INTEGER NOT NULL,
  job_snapshot_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  boss_account_id INTEGER NOT NULL,
  profile_id INTEGER NOT NULL,
  mode TEXT NOT NULL,
  status TEXT NOT NULL,
  greeting_text TEXT,
  error_message TEXT,
  applied_at TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(task_id) REFERENCES delivery_tasks(id),
  FOREIGN KEY(job_snapshot_id) REFERENCES job_snapshots(id),
  FOREIGN KEY(user_id) REFERENCES users(id),
  FOREIGN KEY(boss_account_id) REFERENCES boss_accounts(id),
  FOREIGN KEY(profile_id) REFERENCES profiles(id)
);

CREATE TABLE IF NOT EXISTS conversation_threads (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  boss_account_id INTEGER NOT NULL,
  job_snapshot_id INTEGER,
  company TEXT,
  hr_name TEXT,
  job_title TEXT,
  stage TEXT,
  last_intent TEXT,
  last_message_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(user_id) REFERENCES users(id),
  FOREIGN KEY(boss_account_id) REFERENCES boss_accounts(id),
  FOREIGN KEY(job_snapshot_id) REFERENCES job_snapshots(id)
);

CREATE TABLE IF NOT EXISTS conversation_messages (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  thread_id INTEGER NOT NULL,
  user_id INTEGER NOT NULL,
  sender_type TEXT NOT NULL,
  message_text TEXT NOT NULL,
  message_time TEXT NOT NULL,
  raw_message TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(thread_id) REFERENCES conversation_threads(id),
  FOREIGN KEY(user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS reply_suggestions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  thread_id INTEGER NOT NULL,
  message_id INTEGER NOT NULL,
  task_id INTEGER,
  user_id INTEGER NOT NULL,
  intent TEXT,
  risk_level TEXT NOT NULL,
  suggested_text TEXT,
  send_policy TEXT NOT NULL,
  status TEXT NOT NULL,
  safety_notes TEXT,
  confirmed_by_user_at TEXT,
  sent_at TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL,
  FOREIGN KEY(thread_id) REFERENCES conversation_threads(id),
  FOREIGN KEY(message_id) REFERENCES conversation_messages(id),
  FOREIGN KEY(task_id) REFERENCES delivery_tasks(id),
  FOREIGN KEY(user_id) REFERENCES users(id)
);

CREATE TABLE IF NOT EXISTS risk_events (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER NOT NULL,
  task_id INTEGER,
  boss_account_id INTEGER,
  event_type TEXT NOT NULL,
  risk_level TEXT NOT NULL,
  message TEXT,
  action_taken TEXT,
  screenshot_url TEXT,
  raw_context TEXT,
  created_at TEXT NOT NULL,
  FOREIGN KEY(user_id) REFERENCES users(id),
  FOREIGN KEY(task_id) REFERENCES delivery_tasks(id),
  FOREIGN KEY(boss_account_id) REFERENCES boss_accounts(id)
);

CREATE TABLE IF NOT EXISTS operation_logs (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  user_id INTEGER,
  task_id INTEGER,
  actor_type TEXT NOT NULL,
  action TEXT NOT NULL,
  target_type TEXT,
  target_id TEXT,
  message TEXT,
  metadata TEXT,
  created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS applications (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT,
  company TEXT,
  title TEXT,
  salary TEXT,
  url TEXT,
  status TEXT,
  note TEXT,
  UNIQUE(url, status, ts)
);

CREATE TABLE IF NOT EXISTS conversations (
  chat_key TEXT PRIMARY KEY,
  company TEXT,
  hr_name TEXT,
  job_title TEXT,
  intent TEXT,
  last_hr_text TEXT,
  my_last_reply TEXT,
  resume_status TEXT,
  updated_at TEXT
);

CREATE TABLE IF NOT EXISTS ai_calls (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT,
  provider TEXT,
  model TEXT,
  purpose TEXT,
  status TEXT,
  elapsed_ms INTEGER,
  reply_preview TEXT,
  reply_text TEXT
);

CREATE TABLE IF NOT EXISTS interviews (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  company TEXT,
  job TEXT,
  hr_name TEXT,
  interview_type TEXT,
  time_str TEXT,
  location TEXT,
  raw_msg TEXT,
  created_at TEXT
);
"""


def connect(path: Path = DB_PATH) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.executescript(SCHEMA)
    return conn


def sync_applications(conn: sqlite3.Connection, data_dir: Path = DATA) -> int:
    path = data_dir / "jobs_log.csv"
    if not path.exists():
        return 0
    count = 0
    with path.open("r", encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            conn.execute(
                """
                INSERT OR IGNORE INTO applications(ts, company, title, salary, url, status, note)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    row.get("时间", ""),
                    row.get("公司", ""),
                    row.get("职位", ""),
                    row.get("薪资", ""),
                    row.get("URL", ""),
                    row.get("状态", ""),
                    row.get("备注", ""),
                ),
            )
            count += 1
    return count


def sync_conversations(conn: sqlite3.Connection, data_dir: Path = DATA) -> int:
    path = data_dir / "chat_states.json"
    if not path.exists():
        return 0
    try:
        states = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    count = 0
    for key, state in (states or {}).items():
        extra = state.get("extra") or {}
        conn.execute(
            """
            INSERT INTO conversations(chat_key, company, hr_name, job_title, intent, last_hr_text, my_last_reply, resume_status, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(chat_key) DO UPDATE SET
              company=excluded.company,
              hr_name=excluded.hr_name,
              job_title=excluded.job_title,
              intent=excluded.intent,
              last_hr_text=excluded.last_hr_text,
              my_last_reply=excluded.my_last_reply,
              resume_status=excluded.resume_status,
              updated_at=excluded.updated_at
            """,
            (
                key,
                state.get("company", ""),
                state.get("hr_name", ""),
                state.get("job_title", ""),
                state.get("intent", ""),
                state.get("last_hr_text", ""),
                state.get("my_last_reply", ""),
                extra.get("resume_status", ""),
                state.get("updated_at", extra.get("resume_status_at", "")),
            ),
        )
        count += 1
    return count


def sync_ai_calls(conn: sqlite3.Connection, data_dir: Path = DATA) -> int:
    path = data_dir / "ai_calls.jsonl"
    if not path.exists():
        return 0
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            row = json.loads(line)
        except Exception:
            continue
        conn.execute(
            """
            INSERT OR IGNORE INTO ai_calls(ts, provider, model, purpose, status, elapsed_ms, reply_preview, reply_text)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.get("ts", ""),
                row.get("provider", ""),
                row.get("model", ""),
                row.get("purpose", ""),
                row.get("status", ""),
                row.get("elapsed_ms"),
                row.get("reply_preview", ""),
                row.get("reply_text", ""),
            ),
        )
        count += 1
    return count


def sync_interviews(conn: sqlite3.Connection, data_dir: Path = DATA) -> int:
    path = data_dir / "interviews.json"
    if not path.exists():
        return 0
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return 0
    count = 0
    for row in rows if isinstance(rows, list) else []:
        conn.execute(
            """
            INSERT INTO interviews(company, job, hr_name, interview_type, time_str, location, raw_msg, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row.get("company", ""),
                row.get("job", ""),
                row.get("hr_name", ""),
                row.get("type", row.get("interview_type", "")),
                row.get("time", row.get("time_str", "")),
                row.get("location", ""),
                row.get("raw_msg", ""),
                row.get("created_at", ""),
            ),
        )
        count += 1
    return count


def sync_all(data_dir: Path = DATA, db_path: Path = DB_PATH) -> dict:
    with connect(db_path) as conn:
        result = {
            "applications": sync_applications(conn, data_dir),
            "conversations": sync_conversations(conn, data_dir),
            "ai_calls": sync_ai_calls(conn, data_dir),
            "interviews": sync_interviews(conn, data_dir),
            "db_path": str(db_path),
        }
        conn.commit()
        return result


def main() -> int:
    result = sync_all()
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
