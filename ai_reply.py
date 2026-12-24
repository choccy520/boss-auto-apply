"""
AI 辅助回复 - Qwen 优先，本地 Codex CLI 作为备用 LLM backend

设计原则：
1. 只有高价值意图才走 AI：ask_tech_detail, ask_project, greeting, match_review
2. 超时 20s / 失败 / 空输出 → 返回 None，调用方 fallback 到规则引擎
3. 单次 prompt 自包含：JD + 对话历史 + 简历高亮 + 意图指令
4. 429 限流短退避重试；其他失败/空输出仍快速 fallback 到规则引擎
"""
import subprocess
import os
import json
import time
import tempfile
import urllib.request
import urllib.error
from pathlib import Path
from typing import Optional
from candidate_profile import resume_brief, load_resume

try:
    from local_rag import retrieve_context
except Exception:
    def retrieve_context(*_args, **_kwargs):
        return ""


def _load_local_ps_env() -> None:
    """Load simple $env:NAME = "value" entries from ignored local env files."""
    env_path = os.path.join(os.path.dirname(__file__), ".env.local.ps1")
    if not os.path.exists(env_path):
        return
    try:
        import re
        with open(env_path, "r", encoding="utf-8") as f:
            for line in f:
                match = re.match(r'^\s*\$env:([A-Za-z_][A-Za-z0-9_]*)\s*=\s*["\'](.*)["\']\s*$', line)
                if match and not os.environ.get(match.group(1)):
                    os.environ[match.group(1)] = match.group(2)
    except Exception:
        return


_load_local_ps_env()

ROOT = Path(__file__).resolve().parent
CODEX_BIN = os.environ.get("BOSS_CODEX_BIN", "codex").strip() or "codex"
CODEX_PROFILE = os.environ.get("BOSS_CODEX_PROFILE", "").strip()
CODEX_MODEL = os.environ.get("BOSS_CODEX_MODEL", "").strip()
CODEX_EXTRA_ARGS = os.environ.get("BOSS_CODEX_EXTRA_ARGS", "").strip()

# === 开关：环境变量 BOSS_AI_REPLY=1 启用，默认关闭保守 ===
AI_ENABLED = os.environ.get("BOSS_AI_REPLY", "0") == "1"
AI_PROVIDER = os.environ.get("BOSS_AI_PROVIDER", "codex").strip().lower()


def _ai_env(new_name: str, legacy_name: str, default: str = "") -> str:
    """读新变量名 BOSS_AI_*，旧名 BOSS_QWEN_* 仍兼容。

    历史原因：这套 AI 服务一直用 "Qwen" 命名，但实际接的是智谱 GLM
    （open.bigmodel.cn，OpenAI 兼容协议）。变量名与实际平台对不上，
    排查时容易被带偏去阿里云百炼找 key。新旧名都读，老配置不会失效。
    """
    return (os.environ.get(new_name) or os.environ.get(legacy_name) or default).strip()


AI_BASE_URL = _ai_env("BOSS_AI_BASE_URL", "BOSS_QWEN_BASE_URL").rstrip("/")
AI_API_KEY = _ai_env("BOSS_AI_API_KEY", "BOSS_QWEN_API_KEY")
AI_MODEL = _ai_env("BOSS_AI_MODEL", "BOSS_QWEN_MODEL", "glm-4-flash")
AI_LOG_FILE = os.path.join(os.path.dirname(__file__), "data", "ai_calls.jsonl")
AI_MAX_RETRIES = int(_ai_env("BOSS_AI_MAX_RETRIES", "BOSS_QWEN_MAX_RETRIES", "2") or "2")
AI_RETRY_BASE_DELAY = float(_ai_env("BOSS_AI_RETRY_BASE_DELAY", "BOSS_QWEN_RETRY_BASE_DELAY", "1") or "1")
AI_RETRY_MAX_DELAY = float(_ai_env("BOSS_AI_RETRY_MAX_DELAY", "BOSS_QWEN_RETRY_MAX_DELAY", "12") or "12")
CODEX_MAX_RETRIES = int(os.environ.get("BOSS_CODEX_MAX_RETRIES", "1") or "1")
CODEX_RETRY_BASE_DELAY = float(os.environ.get("BOSS_CODEX_RETRY_BASE_DELAY", "1") or "1")
CODEX_RETRY_MAX_DELAY = float(os.environ.get("BOSS_CODEX_RETRY_MAX_DELAY", "8") or "8")

# === 哪些意图值得走 AI ===
AI_INTENTS = {
    "greeting",
    "match_review",
    "unknown",
    "ask_experience",
    "ask_skills",
    "ask_education",
    "ask_available",
    "interview_invite",
    "ask_resume",
    "ask_location",
    "ask_project",
    "ask_age",
    "ask_contact",
    "ask_tech_detail",
    "ask_outsource",
    "ask_overtime",
    "hr_ask_status",
}

# === 简历高亮：由 .env.local.ps1 / 环境变量注入，等待用户简历后填充 ===
RESUME_BRIEF = resume_brief()


def should_use_ai(intent: str) -> bool:
    """判断该意图是否应走 AI"""
    return os.environ.get("BOSS_AI_REPLY", "1" if AI_ENABLED else "0") == "1" and intent in AI_INTENTS


def _log_ai_event(event: dict) -> None:
    """Write AI call telemetry without prompts or secrets."""
    try:
        os.makedirs(os.path.dirname(AI_LOG_FILE), exist_ok=True)
        payload = {
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
            **event,
        }
        with open(AI_LOG_FILE, "a", encoding="utf-8") as f:
            f.write(json.dumps(payload, ensure_ascii=False) + "\n")
    except Exception:
        return


def _retry_after_seconds(headers, fallback: float, max_delay: float) -> float:
    try:
        raw = headers.get("Retry-After") if headers else None
        if raw:
            return min(float(raw), max_delay)
    except Exception:
        pass
    return min(float(fallback), max_delay)


def _looks_rate_limited(text: str) -> bool:
    lowered = (text or "").lower()
    return "429" in lowered or "rate limit" in lowered or "too many requests" in lowered


def build_prompt(intent: str, messages: list, job_info: dict) -> str:
    """构造自包含 prompt"""
    # 对话历史（最近 6 条）
    history = ""
    if messages:
        recent = messages[-6:]
        for m in recent:
            role = "HR" if m.get("role") == "hr" else "我"
            history += f"{role}: {m.get('text','').strip()}\n"

    # 职位信息摘要
    job_desc = f"职位：{job_info.get('title','未知')} / 公司：{job_info.get('company','未知')}\n"
    if job_info.get("jd"):
        job_desc += f"JD正文（节选）：{job_info['jd'][:600]}\n"
    if job_info.get("tags"):
        job_desc += f"标签：{', '.join(job_info['tags'])}\n"

    rag_context = retrieve_context(intent, messages or [], job_info or {})

    # 个人信息（年龄/出生年/籍贯）来自本地画像文件，不写死在提示词里
    _resume = load_resume()
    _age = str(_resume.get("age") or "").strip()
    _birth = str(_resume.get("birth_year") or "").strip()
    _hometown = str(_resume.get("hometown") or "").strip()
    _age_desc = f"{_age}岁" if _age else "自己的年龄"
    _birth_desc = f"（{_birth}年）" if _birth else ""
    _hometown_desc = f"，{_hometown}人" if _hometown else ""

    intent_hint = {
        "ask_tech_detail": "HR问岗位相关细节（仓储/家政/组装包装质检等）。像真人聊天一样答，只抓HR问的那个点，1-2句，别堆术语，别像简历。HR问仓储就答仓储，问保洁就答保洁，问质检就答质检。",
        "ask_project": "HR问项目经验。只挑1个最贴岗位的项目，1-2句讲清你做了什么、结果怎样，不要罗列职责。",
        "greeting": (
            "开场白。要求：\n"
            "  ① 从JD正文里挑1-2个原文出现的关键词或场景（如住家/保洁/做饭/照顾老人小孩/组装/包装/质检/理货/出入库/盘点/跟单/开票等），证明认真看了JD\n"
            "  ② 1句话点出我简历里最匹配的经验，从以下选最贴的：\n"
            "     十余年生活用品商贸经历（选品验货/出入库/销售跟单/开票对账全流程） / 家务全能（保洁、收纳、洗衣、家常饭面食） / 持健康证+C1驾照 / 熟练办公软件可手工记账开票 / 做事有条理干净利索可长期稳定\n"
            "  ③ 家政岗强调：可住家可白班可钟点，11月中下旬到岗；厂区岗强调：适应坐岗、长白班、不搬重物\n"
            f"  ④ 总长度50-100字，语气朴实自然，像{_age_desc}务实阿姨，不要华丽辞藻，不要'您好HR您好'叠词\n"
            "  ⑤ 每个职位招呼语必须不同——绝不套模板，根据JD关键词定制\n"
            "  ⑥ 不要出现占位符，不要说'贵公司'\n"
            "示例1（住家保姆）：您好，看到JD里提到住家保洁和做饭，我家务全能，日常保洁、厨卫清洁、衣物收纳、家常饭面食都会，之前自营商贸店面多年，做事干净利索，可住家长期稳定，11月中下旬到岗。\n"
            "示例2（仓库理货）：您好，看到JD里的出入库和盘点，我做过十余年商贸仓储，分类码放、出入库登记、定期盘点、账物核对都熟，还会开票对账，做事有条理，可尽快到岗。\n"
            "示例3（普工组装包装）：您好，看到JD是组装包装坐岗，我手脚麻利、细心不出错，长期做商贸选品验货，眼力好手快，适应长白班坐岗作业，可长期稳定任职。"
        ),
        "unknown": "HR消息意图不明。顺着最后一句自然接话，1句就够，别写成长段。",
        "interview_invite": (
            "HR发面试邀请。规则：\n"
            "  ① HR已给具体时间(如周一上午11点)→直接确认'好的，{时间}没问题，地址/会议链接发我'\n"
            "  ② HR已给地址/链接→不要再问\n"
            "  ③ 时间未定→说工作日时间灵活，请HR定\n"
            "  ④ 还没交换联系方式→结尾加一句'方便加个微信，当天好联系'\n"
            "  ⑤ <=3句，专业利落"
        ),
        "ask_resume": "HR要简历。只回'好，简历发您。' 不要额外带微信、电话、联系方式。",
        "ask_identity_info": "HR要身份证号/证件信息。不要提供证件号，不要给身份证照片。明确说明这类敏感信息只会在确认公司主体和正式流程后，通过官方系统或线下面试安全提供。<=2句。",
        "ask_outsource": "HR问能否接受外包/中介。直接说'我是求职者本人直找，不通过中介'。<=2句，别反问。",
        "hr_ask_status": "HR问当前状态/在看吗/方便聊吗。像聊天一样回，1句到2句，别写成长段。",
        "ask_experience": "HR问年限/经历。说十余年生活用品商贸经历，选品验货、出入库、跟单开票都做过，再补1个最贴岗位的点，最多2句。",
        "ask_skills": "HR问技能/能力。从选品验货、出入库盘点、开票对账、组装包装质检、保洁收纳做饭里选最贴岗位的3-4个点，1-2句，朴实表达别像背清单。",
        "ask_education": f"HR问学历/年龄。如实回答，{_age_desc}{_hometown_desc}，持健康证和C1驾照，<=1句。",
        "ask_available": "HR问是否在看/到岗时间。答在看机会，可尽快到岗，11月中下旬也可以，<=2句。",
        "ask_location": "HR问地点/是否在深圳。直接正常说人在深圳，可面试可到岗，1句到2句。",
        "ask_age": f"HR问年龄。直接答{_age_desc}{_birth_desc}，不展开，<=1句。",
        "ask_contact": "HR要联系方式。不要输出任何微信号、手机号、占位符，留空让上游人工接管。",
        "ask_overtime": "HR问加班/夜班/作息。如实回答适应长白班坐岗，具体安排服从岗位需要，最多2句，别太书面。",
    }.get(intent, "根据HR最近的问题给出专业简洁回复，<=3句。")

    candidate_name = load_resume().get("name", "候选人")
    prompt = f"""你是求职者{candidate_name}在 BOSS 直聘上用的 AI 回复助手。输出将被直接发给 HR。

【我的简历】
{RESUME_BRIEF}

【RAG补充资料】
{rag_context or "无"}

【本次岗位】
{job_desc}
【对话历史】
{history}
【本次任务】
{intent_hint}

输出要求：
- 只输出要发给HR的正文，不要任何前后缀/解释/引号/markdown
- 口语但专业，不要啰嗦，不要用"您好！"开头（除非是greeting意图）
- 不要反问"方便聊聊吗"类废话，结论先行
- 中文
- 最多3句话
"""
    return prompt


def call_codex(prompt: str, timeout: int = 60, purpose: str = "reply") -> Optional[str]:
    """Call local Codex CLI as the fallback LLM backend."""
    start = time.time()
    print(f"  AI调用开始 provider=codex purpose={purpose} prompt_chars={len(prompt)}", flush=True)
    cmd = [
        CODEX_BIN,
        "exec",
        "--skip-git-repo-check",
        "--ephemeral",
        "-s",
        "read-only",
        "-c",
        "approval_policy=\"never\"",
        "-C",
        str(ROOT),
    ]
    if CODEX_PROFILE:
        cmd.extend(["-p", CODEX_PROFILE])
    if CODEX_MODEL:
        cmd.extend(["-m", CODEX_MODEL])
    if CODEX_EXTRA_ARGS:
        import shlex

        cmd.extend(shlex.split(CODEX_EXTRA_ARGS))

    for attempt in range(CODEX_MAX_RETRIES + 1):
        output_path = ""
        try:
            with tempfile.NamedTemporaryFile(prefix="boss_codex_", suffix=".txt", delete=False) as tmp:
                output_path = tmp.name
            full_cmd = [*cmd, "-o", output_path, prompt]
            result = subprocess.run(
                full_cmd,
                capture_output=True,
                text=True,
                timeout=timeout,
                encoding="utf-8",
                errors="ignore",
            )
            combined_error = f"{result.stdout or ''}\n{result.stderr or ''}"
            if result.returncode != 0 and _looks_rate_limited(combined_error) and attempt < CODEX_MAX_RETRIES:
                delay = min(CODEX_RETRY_BASE_DELAY * (2 ** attempt), CODEX_RETRY_MAX_DELAY)
                print(f"  Codex 触发限流，{delay:.1f}s 后重试 ({attempt + 1}/{CODEX_MAX_RETRIES})", flush=True)
                time.sleep(delay)
                continue
            break
        except subprocess.TimeoutExpired:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI 回复超时 provider=codex purpose={purpose} elapsed_ms={elapsed}，fallback 规则引擎", flush=True)
            _log_ai_event({
                "provider": "codex",
                "purpose": purpose,
                "status": "timeout",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
            })
            return None
        except Exception as e:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI 回复异常 provider=codex purpose={purpose} elapsed_ms={elapsed}: {e}，fallback 规则引擎", flush=True)
            _log_ai_event({
                "provider": "codex",
                "purpose": purpose,
                "status": "exception",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "error": str(e)[:180],
            })
            return None
        finally:
            pass

    try:
        if result.returncode != 0:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI调用失败 provider=codex purpose={purpose} returncode={result.returncode} elapsed_ms={elapsed}", flush=True)
            _log_ai_event({
                "provider": "codex",
                "purpose": purpose,
                "status": "error",
                "returncode": result.returncode,
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "stderr_preview": (result.stderr or "")[:180],
            })
            return None
        raw = ""
        if output_path and os.path.exists(output_path):
            with open(output_path, "r", encoding="utf-8", errors="ignore") as f:
                raw = f.read()
        if not raw.strip():
            raw = result.stdout or ""
        lines = [
            line
            for line in raw.splitlines()
            if line.strip() and not line.startswith(("session_id:", "tokens used", "codex"))
        ]
        out = "\n".join(lines).strip()
        # 去掉可能的引号、markdown fence
        out = out.strip("`'\"")
        if out.startswith("```"):
            out = out.split("```", 2)[1] if "```" in out[3:] else out[3:]
            out = out.strip()
        # 空 或 疑似错误输出
        if not out or len(out) < 2 or len(out) > 1200:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI调用无效 provider=codex purpose={purpose} elapsed_ms={elapsed} output_chars={len(out)}", flush=True)
            _log_ai_event({
                "provider": "codex",
                "purpose": purpose,
                "status": "invalid_output",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "output_chars": len(out),
            })
            return None
        elapsed = int((time.time() - start) * 1000)
        print(f"  AI调用成功 provider=codex purpose={purpose} elapsed_ms={elapsed} output_chars={len(out)}", flush=True)
        _log_ai_event({
            "provider": "codex",
            "purpose": purpose,
            "status": "ok",
            "elapsed_ms": elapsed,
            "prompt_chars": len(prompt),
            "output_chars": len(out),
            "reply_preview": out[:120],
            "reply_text": out,
        })
        return out
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        print(f"  AI 回复异常 provider=codex purpose={purpose} elapsed_ms={elapsed}: {e}，fallback 规则引擎", flush=True)
        _log_ai_event({
            "provider": "codex",
            "purpose": purpose,
            "status": "exception",
            "elapsed_ms": elapsed,
            "prompt_chars": len(prompt),
            "error": str(e)[:180],
        })
        return None
    finally:
        if output_path and os.path.exists(output_path):
            try:
                os.unlink(output_path)
            except Exception:
                pass


def call_hermes(prompt: str, timeout: int = 60, purpose: str = "reply") -> Optional[str]:
    """Backward-compatible alias: Hermes has been replaced by local Codex CLI."""
    return call_codex(prompt, timeout=timeout, purpose=purpose)


def call_openai_compatible(prompt: str, timeout: int = 60, purpose: str = "reply") -> Optional[str]:
    """调用 OpenAI-compatible chat/completions 后端，如阿里云百炼/Qwen。"""
    if not AI_BASE_URL or not AI_API_KEY or not AI_MODEL:
        print(f"  AI跳过 provider=qwen purpose={purpose} reason=missing_config", flush=True)
        _log_ai_event({
            "provider": "qwen",
            "model": AI_MODEL,
            "purpose": purpose,
            "status": "missing_config",
            "base_url_set": bool(AI_BASE_URL),
            "api_key_set": bool(AI_API_KEY),
            "prompt_chars": len(prompt),
        })
        return None
    url = f"{AI_BASE_URL}/chat/completions"
    payload = {
        "model": AI_MODEL,
        "messages": [
            {
                "role": "system",
                "content": "你是求职自动回复助手，只输出最终要发给HR的中文短回复，不要解释。",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.4,
        "max_tokens": 220,
    }
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {AI_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    start = time.time()
    print(f"  AI调用开始 provider=qwen model={AI_MODEL} purpose={purpose} prompt_chars={len(prompt)}", flush=True)
    for attempt in range(AI_MAX_RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")[:200]
            if e.code == 429 and attempt < AI_MAX_RETRIES:
                delay = _retry_after_seconds(e.headers, AI_RETRY_BASE_DELAY * (2 ** attempt), AI_RETRY_MAX_DELAY)
                print(f"  AI 触发限流，{delay:.1f}s 后重试 ({attempt + 1}/{AI_MAX_RETRIES})", flush=True)
                time.sleep(delay)
                continue
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI HTTP异常 model={AI_MODEL} purpose={purpose} code={e.code} elapsed_ms={elapsed}: {detail}，fallback 规则引擎", flush=True)
            _log_ai_event({
                "provider": "qwen",
                "model": AI_MODEL,
                "purpose": purpose,
                "status": "http_error",
                "http_code": e.code,
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "error_preview": detail,
            })
            return None
        except Exception as e:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI 调用异常 model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed}: {e}，fallback 规则引擎", flush=True)
            _log_ai_event({
                "provider": "qwen",
                "model": AI_MODEL,
                "purpose": purpose,
                "status": "exception",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "error": str(e)[:180],
            })
            return None
    try:
        result = json.loads(body)
        choices = result.get("choices") or []
        if not choices:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI调用无结果 provider=qwen model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed}", flush=True)
            _log_ai_event({
                "provider": "qwen",
                "model": AI_MODEL,
                "purpose": purpose,
                "status": "empty_choices",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
            })
            return None
        message = choices[0].get("message") or {}
        out = (message.get("content") or "").strip().strip("`'\"")
        if out.startswith("```"):
            out = out.split("```", 2)[1] if "```" in out[3:] else out[3:]
            out = out.strip()
        if not out or len(out) < 2 or len(out) > 400:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI调用无效 provider=qwen model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed} output_chars={len(out)}", flush=True)
            _log_ai_event({
                "provider": "qwen",
                "model": AI_MODEL,
                "purpose": purpose,
                "status": "invalid_output",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "output_chars": len(out),
            })
            return None
        elapsed = int((time.time() - start) * 1000)
        print(f"  AI调用成功 provider=qwen model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed} output_chars={len(out)}", flush=True)
        _log_ai_event({
            "provider": "qwen",
            "model": AI_MODEL,
            "purpose": purpose,
            "status": "ok",
            "elapsed_ms": elapsed,
            "prompt_chars": len(prompt),
            "output_chars": len(out),
            "reply_preview": out[:120],
            "reply_text": out,
        })
        return out
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        print(f"  AI 调用异常 model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed}: {e}，fallback 规则引擎", flush=True)
        _log_ai_event({
            "provider": "qwen",
            "model": AI_MODEL,
            "purpose": purpose,
            "status": "exception",
            "elapsed_ms": elapsed,
            "prompt_chars": len(prompt),
            "error": str(e)[:180],
        })
        return None


def call_profile_llm(prompt: str, timeout: int = 20) -> Optional[str]:
    """专用于简历画像解析，避免复用 HR 自动回复 system prompt。"""
    if AI_PROVIDER in {"qwen", "openai", "openai_compatible"}:
        try:
            return call_openai_compatible_chat(
                prompt,
                system_prompt="你是招聘画像解析助手。只输出合法 JSON，不要解释，不要 markdown。",
                timeout=timeout,
                purpose="profile_parse",
                max_tokens=420,
                temperature=0.2,
            )
        except Exception as exc:
            print(f"  Qwen 画像生成失败，改用本地 Codex 兜底: {exc}", flush=True)
            codex_reply = call_codex(prompt, timeout=timeout, purpose="profile_parse_fallback")
            if codex_reply:
                return codex_reply
            raise
    return call_codex(prompt, timeout=timeout, purpose="profile_parse")


def call_openai_compatible_chat(
    prompt: str,
    *,
    system_prompt: str,
    timeout: int,
    purpose: str,
    max_tokens: int,
    temperature: float,
) -> Optional[str]:
    """OpenAI-compatible chat/completions with caller-specific system prompt."""
    def fail(message: str) -> None:
        if purpose == "profile_parse":
            raise RuntimeError(message)

    if not AI_BASE_URL or not AI_API_KEY or not AI_MODEL:
        print(f"  AI跳过 provider=qwen purpose={purpose} reason=missing_config", flush=True)
        _log_ai_event({
            "provider": "qwen",
            "model": AI_MODEL,
            "purpose": purpose,
            "status": "missing_config",
            "base_url_set": bool(AI_BASE_URL),
            "api_key_set": bool(AI_API_KEY),
            "prompt_chars": len(prompt),
        })
        fail(
            "Qwen 配置缺失：请检查 BOSS_AI_BASE_URL、BOSS_AI_API_KEY、BOSS_AI_MODEL。"
        )
        return None
    url = f"{AI_BASE_URL}/chat/completions"
    payload = {
        "model": AI_MODEL,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
    }
    if purpose == "profile_parse":
        payload["enable_thinking"] = False
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=data,
        headers={
            "Authorization": f"Bearer {AI_API_KEY}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    start = time.time()
    print(f"  AI调用开始 provider=qwen model={AI_MODEL} purpose={purpose} prompt_chars={len(prompt)}", flush=True)
    for attempt in range(AI_MAX_RETRIES + 1):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                body = resp.read().decode("utf-8", errors="ignore")
            break
        except urllib.error.HTTPError as e:
            detail = e.read().decode("utf-8", errors="ignore")[:200]
            if e.code == 429 and attempt < AI_MAX_RETRIES:
                delay = _retry_after_seconds(e.headers, AI_RETRY_BASE_DELAY * (2 ** attempt), AI_RETRY_MAX_DELAY)
                print(f"  AI 触发限流，{delay:.1f}s 后重试 ({attempt + 1}/{AI_MAX_RETRIES})", flush=True)
                time.sleep(delay)
                continue
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI HTTP异常 model={AI_MODEL} purpose={purpose} code={e.code} elapsed_ms={elapsed}: {detail}，fallback 规则引擎", flush=True)
            _log_ai_event({
                "provider": "qwen",
                "model": AI_MODEL,
                "purpose": purpose,
                "status": "http_error",
                "http_code": e.code,
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "error_preview": detail,
            })
            fail(f"Qwen HTTP {e.code}：{detail}")
            return None
        except Exception as e:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI 调用异常 model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed}: {e}，fallback 规则引擎", flush=True)
            _log_ai_event({
                "provider": "qwen",
                "model": AI_MODEL,
                "purpose": purpose,
                "status": "exception",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "error": str(e)[:180],
            })
            fail(f"AI 调用异常：{e}")
            return None
    try:
        result = json.loads(body)
        choices = result.get("choices") or []
        if not choices:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI调用无结果 provider=qwen model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed}", flush=True)
            _log_ai_event({
                "provider": "qwen",
                "model": AI_MODEL,
                "purpose": purpose,
                "status": "empty_choices",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
            })
            fail("Qwen 返回成功但 choices 为空。")
            return None
        message = choices[0].get("message") or {}
        out = (message.get("content") or "").strip().strip("`'\"")
        if out.startswith("json\n"):
            out = out[5:].strip()
        if not out or len(out) < 2 or len(out) > 1200:
            elapsed = int((time.time() - start) * 1000)
            print(f"  AI调用无效 provider=qwen model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed} output_chars={len(out)}", flush=True)
            _log_ai_event({
                "provider": "qwen",
                "model": AI_MODEL,
                "purpose": purpose,
                "status": "invalid_output",
                "elapsed_ms": elapsed,
                "prompt_chars": len(prompt),
                "output_chars": len(out),
            })
            fail(f"Qwen 返回内容无效：output_chars={len(out)}。")
            return None
        elapsed = int((time.time() - start) * 1000)
        print(f"  AI调用成功 provider=qwen model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed} output_chars={len(out)}", flush=True)
        _log_ai_event({
            "provider": "qwen",
            "model": AI_MODEL,
            "purpose": purpose,
            "status": "ok",
            "elapsed_ms": elapsed,
            "prompt_chars": len(prompt),
            "output_chars": len(out),
            "reply_preview": out[:120],
            "reply_text": out,
        })
        return out
    except Exception as e:
        elapsed = int((time.time() - start) * 1000)
        print(f"  AI 调用异常 model={AI_MODEL} purpose={purpose} elapsed_ms={elapsed}: {e}，fallback 规则引擎", flush=True)
        _log_ai_event({
            "provider": "qwen",
            "model": AI_MODEL,
            "purpose": purpose,
            "status": "exception",
            "elapsed_ms": elapsed,
            "prompt_chars": len(prompt),
            "error": str(e)[:180],
        })
        fail(f"Qwen 响应解析异常：{e}")
        return None


def call_llm(prompt: str, timeout: int = 60, purpose: str = "reply") -> Optional[str]:
    """统一 LLM 入口。默认 Codex；配置 BOSS_AI_PROVIDER=qwen 时走 OpenAI-compatible。"""
    if AI_PROVIDER in {"qwen", "openai", "openai_compatible"}:
        reply = call_openai_compatible(prompt, timeout=timeout, purpose=purpose)
        if reply:
            return reply
    return call_codex(prompt, timeout=timeout, purpose=purpose)


def ai_generate(intent: str, messages: list, job_info: dict) -> Optional[str]:
    """主入口：成功返回回复字符串，失败返回 None（调用方用规则引擎 fallback）"""
    if not should_use_ai(intent):
        return None
    prompt = build_prompt(intent, messages, job_info or {})
    reply = call_llm(prompt, purpose=f"reply:{intent}")
    if reply:
        print(f"  AI 生成回复({intent}): {reply}", flush=True)
    return reply


def ai_review_match(job_info: dict, score: int, reason: str, min_score: int = 55) -> Optional[dict]:
    """
    边界分岗位二次判断。
    返回 {"apply": bool, "reason": str}；失败/关闭时返回 None，由规则分继续兜底。
    """
    if not should_use_ai("match_review"):
        return None

    prompt = f"""你是 BOSS 直聘 测试开发/测试负责人 岗位投递筛选助手。判断这个岗位是否值得突破规则分数继续投递。

【我的定位】
{RESUME_BRIEF}

【岗位】
公司：{job_info.get('company','未知')}
职位：{job_info.get('title','未知')}
标签：{', '.join(job_info.get('tags', []) or [])}
JD节选：{(job_info.get('jd') or '')[:900]}

【规则打分】
score={score}, min_score={min_score}
规则原因：{reason}

判断标准：
- 只在 测试开发 / 测试负责人 / 自动化测试 / 接口测试 / 数据迁移测试 / AI Agent测试 方向值得放行。
- 明显前端、产品、运维、算法、大数据、DBA、纯销售、非技术岗位，不要放行。
- 如果是银行/金融/跨境/大模型测试/质量平台 相关，即使规则分略低也可以放行。
- 输出必须是 JSON，不要 markdown，不要解释。

JSON格式：
{{"apply": true 或 false, "reason": "20字以内中文原因"}}
"""
    out = call_llm(prompt, timeout=45, purpose="match_review")
    if not out:
        return None
    try:
        import re as _re
        m = _re.search(r"\{.*\}", out, _re.S)
        payload = json.loads(m.group(0) if m else out)
        apply = bool(payload.get("apply"))
        review_reason = str(payload.get("reason") or "").strip()
        if not review_reason:
            review_reason = "AI二次判断放行" if apply else "AI二次判断不放行"
        return {"apply": apply, "reason": review_reason[:80]}
    except Exception:
        text = out.strip().lower()
        if text.startswith(("true", "yes", "apply", "投", "放行")):
            return {"apply": True, "reason": out.strip()[:80]}
        if text.startswith(("false", "no", "skip", "不投", "跳过")):
            return {"apply": False, "reason": out.strip()[:80]}
    return None


# === AI 分类器：unknown意图时兜底，让LLM判断真实意图 ===
VALID_INTENTS = [
    "greeting", "ask_experience", "ask_skills", "ask_education",
    "ask_available", "interview_invite", "ask_resume", "ask_location",
    "ask_project", "rejection", "ask_age", "ask_contact", "ask_tech_detail",
    "ask_outsource", "ask_overtime", "hr_confirm", "hr_ask_status",
    "system_noise", "scam_recruit", "od_outsource", "unknown",
]


def ai_classify(messages: list) -> Optional[str]:
    """
    unknown 兜底分类。把最近对话喂给 LLM，让它从固定列表里选一个意图标签。
    返回意图字符串或 None（失败时调用方继续按 unknown 处理）。
    """
    if not AI_ENABLED:
        return None
    if not messages:
        return None

    # 只看最近 6 条，重点是 HR 最后一条
    recent = messages[-6:]
    history = ""
    for m in recent:
        role = "HR" if m.get("role") == "hr" else "我"
        history += f"{role}: {m.get('text','').strip()}\n"

    intents_str = ", ".join(VALID_INTENTS)
    prompt = f"""你是BOSS直聘聊天意图分类器。根据对话判断HR最后一条消息的意图，从下列标签里严格选一个：

可选标签：{intents_str}

标签含义速查：
- interview_invite: HR约面试/发时间地点/发会议链接
- ask_resume: HR要简历/附件/联系方式
- ask_tech_detail: HR问具体技术（Redis/Kafka/Spring/分布式...）
- ask_project: HR问做过什么项目/业务
- ask_outsource: HR问能否接受外包/驻场/OD
- ask_overtime: HR问加班/996/工作强度
- hr_ask_status: HR问"在看机会吗/方便聊吗/还在找吗"
- hr_confirm: HR只说"好的/收到/明白"等确认词
- rejection: 公司拒了/岗位不合适/这次不合适
- scam_recruit: 电话销售/网络推广/招商/美业销售等诈骗/骗业务岗
- system_noise: 系统自动提示/通知/招呼语冷启动
- od_outsource: 明确说外包/外派/驻场大厂
- unknown: 实在归不到任何类

【对话】
{history}

输出要求：只输出一个标签词，纯字母下划线，不要任何引号/解释/标点。
"""
    result = call_llm(prompt, timeout=30, purpose="classify")
    if not result:
        return None
    # 清理：取第一个 token
    result = result.strip().split()[0] if result.strip() else ""
    # 只保留字母下划线
    import re as _re
    result = _re.sub(r"[^a-z_]", "", result.lower())
    if result in VALID_INTENTS:
        print(f"  AI分类结果: {result}", flush=True)
        return result
    return None
