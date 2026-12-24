from __future__ import annotations

import json
import urllib.error
import urllib.request
from pathlib import Path
from typing import Optional

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from main import cmd_run
from logger import ApplyLogger
from auth import BossAuth


app = FastAPI(title="BOSS Local Worker Agent", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DATA_DIR.mkdir(exist_ok=True)
AGENT_CONFIG_PATH = DATA_DIR / "local_agent_config.json"


def apply_log_anchor() -> dict:
    path = DATA_DIR / ApplyLogger.LOG_FILE
    try:
        stat = path.stat()
        return {"path": str(path), "size": stat.st_size}
    except FileNotFoundError:
        return {"path": str(path), "size": 0}


def read_apply_log_successes_since(anchor: dict, *, limit: int) -> list[dict]:
    import csv
    import io

    path = DATA_DIR / ApplyLogger.LOG_FILE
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
    rows: list[dict] = []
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


def apply_local_access_headers(request: Request, response: Response) -> Response:
    origin = request.headers.get("origin", "*")
    request_headers = request.headers.get("access-control-request-headers", "Content-Type")
    response.headers["Access-Control-Allow-Origin"] = origin
    response.headers["Access-Control-Allow-Methods"] = "GET,POST,OPTIONS"
    response.headers["Access-Control-Allow-Headers"] = request_headers or "Content-Type"
    response.headers["Access-Control-Allow-Private-Network"] = "true"
    response.headers["Access-Control-Max-Age"] = "600"
    response.headers["Vary"] = "Origin, Access-Control-Request-Headers"
    return response


@app.middleware("http")
async def allow_browser_local_access(request: Request, call_next):
    if request.method == "OPTIONS":
        return apply_local_access_headers(request, Response(status_code=204))
    try:
        response = await call_next(request)
    except HTTPException as exc:
        response = JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
    except Exception as exc:
        response = JSONResponse(status_code=500, content={"detail": f"本机 worker 内部错误: {exc}"})
    return apply_local_access_headers(request, response)


class RunTaskRequest(BaseModel):
    task_id: Optional[int] = None
    target_count: int = 1
    candidate_budget: Optional[int] = None
    config_override: dict


class AgentConfigRequest(BaseModel):
    provider: str = Field(default="openai_compatible")
    base_url: str = Field(min_length=1)
    api_key: str = Field(min_length=1)
    model: str = Field(min_length=1)
    profile_model: Optional[str] = None
    task_model: Optional[str] = None


class ProfileParseRequest(BaseModel):
    raw_text: str = Field(min_length=20)


class ApplyLogReadRequest(BaseModel):
    anchor: dict
    limit: int = Field(default=5, ge=1, le=20)


def get_local_auth() -> BossAuth:
    return BossAuth.get_shared(DATA_DIR)


def load_agent_config() -> dict:
    if not AGENT_CONFIG_PATH.exists():
        return {}
    try:
        return json.loads(AGENT_CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_agent_config(payload: dict) -> None:
    AGENT_CONFIG_PATH.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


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

    years_experience = None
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
        "summary": "；".join(summary_parts)[:180],
        "source": "rule",
    }


def call_openai_compatible(prompt: str, *, model: str, timeout: int = 30) -> str:
    config = load_agent_config()
    base_url = str(config.get("base_url") or "").rstrip("/")
    api_key = str(config.get("api_key") or "")
    if not base_url or not api_key:
        raise RuntimeError("本地 Agent 未配置 base_url 或 api_key")
    url = f"{base_url}/chat/completions"
    body = {
        "model": model,
        "messages": [
            {"role": "system", "content": "You are a precise JSON-only extraction assistant."},
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.2,
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {api_key}",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"模型调用失败: HTTP {exc.code} {detail[:400]}") from exc
    choice = ((payload.get("choices") or [{}])[0].get("message") or {}).get("content", "")
    if not choice:
        raise RuntimeError("模型返回为空")
    return str(choice).strip()


def parse_profile_with_agent(raw_text: str) -> dict:
    fallback = infer_profile_from_resume(raw_text)
    config = load_agent_config()
    model = str(config.get("profile_model") or config.get("model") or "")
    if not model:
        return fallback
    prompt = (
        "从简历中提取画像，只输出JSON。"
        "字段: name,target_titles,skills,years_experience,summary。"
        "target_titles最多4个，skills最多10个，summary最多60字。"
        f"简历:{raw_text[:5000]}"
    )
    output = call_openai_compatible(prompt, model=model)
    import re

    output = re.sub(r"^```(?:json)?\s*|\s*```$", "", output.strip(), flags=re.I | re.S)
    match = re.search(r"\{.*\}", output, re.S)
    payload = json.loads(match.group(0) if match else output)
    if not isinstance(payload, dict):
        raise RuntimeError("画像模型未返回 JSON 对象")
    return {
        "name": str(payload.get("name") or fallback["name"]).strip()[:40],
        "target_titles": [str(item).strip() for item in (payload.get("target_titles") or fallback["target_titles"]) if str(item).strip()][:4],
        "skills": [str(item).strip() for item in (payload.get("skills") or fallback["skills"]) if str(item).strip()][:10],
        "years_experience": payload.get("years_experience", fallback["years_experience"]),
        "summary": str(payload.get("summary") or fallback["summary"]).strip()[:180],
        "source": "local_agent",
    }


@app.get("/health")
def health() -> dict:
    config = load_agent_config()
    return {
        "status": "ok",
        "scope": "user-local-worker",
        "config_ready": bool(config.get("base_url") and config.get("api_key") and config.get("model")),
        "provider": config.get("provider"),
        "model": config.get("model"),
    }


@app.get("/config")
def get_config() -> dict:
    config = load_agent_config()
    return {
        "provider": config.get("provider", "openai_compatible"),
        "base_url": config.get("base_url", ""),
        "api_key": config.get("api_key", ""),
        "model": config.get("model", ""),
        "profile_model": config.get("profile_model", ""),
        "task_model": config.get("task_model", ""),
    }


@app.post("/config")
def set_config(payload: AgentConfigRequest) -> dict:
    save_agent_config(payload.model_dump())
    return {"status": "ok"}


@app.options("/health")
def health_options() -> Response:
    return Response(status_code=204)


@app.options("/run-task")
def run_task_options() -> Response:
    return Response(status_code=204)


@app.options("/config")
def config_options() -> Response:
    return Response(status_code=204)


@app.options("/profile-parse")
def profile_parse_options() -> Response:
    return Response(status_code=204)


@app.options("/boss-login-open")
def boss_login_open_options() -> Response:
    return Response(status_code=204)


@app.options("/boss-login-status")
def boss_login_status_options() -> Response:
    return Response(status_code=204)


@app.options("/apply-log-successes")
def apply_log_successes_options() -> Response:
    return Response(status_code=204)


@app.post("/profile-parse")
def profile_parse(payload: ProfileParseRequest) -> dict:
    try:
        profile = parse_profile_with_agent(payload.raw_text)
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc
    return {"status": "ok", "profile_suggestion": profile}


@app.post("/boss-login-open")
def boss_login_open() -> dict:
    try:
        auth = get_local_auth()
        auth.page.get(BossAuth.LOGIN_URL)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=(
                "本机 worker 已收到请求，但无法打开受控 Chrome。"
                f" 原始错误: {exc}。"
                " 请关闭旧的 BOSS Local Worker Agent 和受控 Chrome 窗口，"
                "确认 8790/9333 端口没有旧进程占用后重新启动 worker。"
            ),
        ) from exc
    return {
        "status": "ok",
        "login_url": auth.page.url or BossAuth.LOGIN_URL,
        "message": "已打开受控 BOSS 登录页，请在这个自动化浏览器窗口中完成扫码登录。",
    }


@app.get("/boss-login-status")
def boss_login_status() -> dict:
    try:
        auth = get_local_auth()
        logged_in = auth.check_current_page_login()
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail=f"无法检查受控 Chrome 登录态: {exc}",
        ) from exc
    return {
        "status": "ok",
        "logged_in": bool(logged_in),
        "current_url": auth.page.url or BossAuth.LOGIN_URL,
    }


@app.post("/apply-log-successes")
def apply_log_successes(payload: ApplyLogReadRequest) -> dict:
    rows = read_apply_log_successes_since(payload.anchor or {}, limit=payload.limit)
    return {"status": "ok", "items": rows}


@app.post("/run-task")
def run_task(payload: RunTaskRequest) -> dict:
    log_anchor = apply_log_anchor()
    try:
        result = cmd_run(
            limit=payload.target_count,
            dry_run=False,
            config_override=payload.config_override,
            candidate_budget=payload.candidate_budget,
        ) or {}
    except Exception as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    run_summary = result.get("run_summary") or {}
    applied_jobs = read_apply_log_successes_since(log_anchor, limit=max(1, int(payload.target_count or 1)))
    applied = len(applied_jobs)
    considered = int(run_summary.get("considered") or run_summary.get("total") or 0)
    if applied <= 0 and considered > 0:
        return {
            "status": "no_match",
            "applied": applied,
            "considered": considered,
            "message": f"本机执行完成，已检查 {considered} 个岗位，暂无符合条件岗位。",
            "applied_jobs": [],
            "raw": result,
        }
    return {
        "status": "completed",
        "applied": applied,
        "considered": considered,
        "applied_jobs": applied_jobs,
        "raw": result,
    }


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("local_worker:app", host="127.0.0.1", port=8790, reload=False)
