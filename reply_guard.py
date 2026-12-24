from __future__ import annotations

import re
from candidate_profile import load_resume


MANUAL_CONTACT_PATTERNS = [
    r"\[?\s*微信号\s*\]?",
    r"微信\s*[:：]",
    r"微信同号",
    r"加.*微信",
    r"手机\s*\d",
    r"电话\s*\d",
    r"手机号",
    r"联系方式",
]


BLOCK_PATTERNS = [
    r"我是AI",
    r"作为AI",
    r"无法提供",
    r"不方便透露",
    r"随时都可以入职",
    r"保证",
    r"百分百",
]

SALARY_PATTERNS = [
    r"薪资", r"薪酬", r"工资", r"待遇", r"月薪", r"年薪", r"底薪",
    r"税前", r"税后", r"到手", r"预算", r"总包", r"package",
    r"\d+\s*[-~到]\s*\d+\s*[KkＫ万]", r"\d+\s*[KkＫ]",
]


def sanitize_reply(reply: str, *, intent: str = "", fallback: str = "") -> tuple[str, list[str]]:
    """Final safety pass before sending a message to HR."""
    text = " ".join((reply or "").strip().split())
    notes: list[str] = []
    if not text:
        return "", ["empty"]

    for pattern in MANUAL_CONTACT_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            notes.append("manual_contact_info")
            return "", notes

    for pattern in SALARY_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            notes.append("salary_content_removed")
            return "", notes

    for pattern in BLOCK_PATTERNS:
        if re.search(pattern, text, re.IGNORECASE):
            notes.append(f"blocked:{pattern}")
            text = fallback or _fallback_for_intent(intent)
            break

    if len(text) > 180:
        notes.append("trimmed")
        text = text[:177].rstrip("，。；、 ") + "。"

    if text.count("\n") >= 2 or text.count("：") >= 2 or text.count(":") >= 2:
        notes.append("too_structured")
        first_sentence = re.split(r"[。！？!?]", text, maxsplit=1)[0].strip()
        text = (first_sentence or text[:60]).strip("，,；; ") + "。"

    question_marks = text.count("？") + text.count("?")
    if question_marks >= 2:
        notes.append("too_many_questions")
        parts = re.split(r"[？?]", text)
        text = (parts[0] + "。").strip()

    if intent in {"ask_available", "ask_contact", "ask_resume"} and "方便聊" in text:
        notes.append("removed_generic_chat_prompt")
        text = text.replace("方便聊聊吗", "").replace("方便聊下吗", "").replace("方便聊", "").strip("，。 ")
        if text:
            text += "。"

    return text, notes


def _fallback_for_intent(intent: str) -> str:
    if intent == "ask_resume":
        return "好，简历发您。"
    if intent == "ask_contact":
        phone = load_resume().get("phone", "").strip()
        return f"手机{phone}，微信同号。" if phone else "电话和微信可以发您，稍后我补充联系方式。"
    if intent == "ask_available":
        return "我目前在职看机会，合适的话可以尽快推进面试。"
    # 兜底话术：从本地画像取经历，不写死具体人设（避免与实际画像不符）
    experience = str(load_resume().get("experience") or "").strip()
    if experience:
        return f"收到，我这边有{experience}相关经验，具体方向和岗位要求可以再对一下，方便的话您说说岗位的主要安排？"
    return "收到，具体情况我可以细说，方便的话您先说说岗位的主要安排？"
