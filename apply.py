"""
Auto apply - send greeting message on BOSS zhipin
2025 behavior: clicking 立即沟通 auto-sends greeting and navigates to chat page.
No need to manually type/send a message.
"""
from __future__ import annotations
import time
import random
import re
from anti_detect import random_delay, random_scroll
from candidate_profile import load_resume

# 统一招呼语
# {name} 取自本地画像文件（.env.local.ps1 / 环境变量），不写死在代码里。
_GREETING = (
    "我是{name}，十余年生活用品商贸经历，选品验货、出入库管理、销售跟单、开票对账都能独立完成。"
    "持健康证和C1驾照，熟练使用Word、Excel等办公软件，能手工记账开票。"
    "做事有条理、干净利索，交付前主动复核单据数据，适应坐岗作业，服从安排，可长期稳定任职。"
    "目前在看新机会，期待与您进一步沟通。"
)

_GREETING_OPENERS = [
    "您好，看到贵司{title}岗位，",
    "您好，关注到{company}的{title}职位，",
    "您好！对{title}岗位很感兴趣，",
    "您好，{company}{title}和我背景很匹配，",
    "您好，看到{company}招聘{title}，",
]

def _build_varied_greeting(company: str, title: str) -> str:
    import hashlib, random
    seed = int(hashlib.md5(f"{company}{title}".encode()).hexdigest()[:8], 16)
    opener = _GREETING_OPENERS[seed % len(_GREETING_OPENERS)]
    opener = opener.replace("{company}", company).replace("{title}", title)
    body = _GREETING.replace("{name}", (load_resume().get("name") or "").strip() or "我")
    return opener + body

# AI 生成招呼语（可选），失败 fallback 规则模板
try:
    from ai_reply import ai_generate, should_use_ai, ai_review_match
except Exception:
    def ai_generate(*a, **kw): return None
    def should_use_ai(*a, **kw): return False
    def ai_review_match(*a, **kw): return None

# JD-简历匹配打分，低分skip避免无脑海投
try:
    from jd_matcher import should_apply as jd_should_apply
except Exception:
    def jd_should_apply(*a, **kw): return (True, 100, "matcher unavailable")


class DailyCommunicationLimitReached(RuntimeError):
    """BOSS daily communication quota has been reached."""


def maybe_ai_override_match(job: dict, score: int, reason: str, min_score: int = 55, boundary_min: int = 45):
    """
    规则分略低时让 AI 二次判断是否值得投递。
    硬过滤永远不放行，避免前端/运维/产品等明显不匹配岗位被捞回来。
    """
    if score >= min_score or score < boundary_min:
        return None
    if "HARD_SKIP" in (reason or ""):
        return None
    if not should_use_ai("match_review"):
        return None
    review = ai_review_match(job, score=score, reason=reason, min_score=min_score)
    if not review:
        return None
    ai_reason = review.get("reason") or "AI二次判断"
    if review.get("apply"):
        return True, f"AI_REVIEW_PASS: {ai_reason}"
    return False, f"AI_REVIEW_SKIP: {ai_reason}"


class JobApplier:
    def __init__(self, page, config: dict, logger, dry_run: bool = False):
        self.page = page
        self.config = config
        self.logger = logger
        self.dry_run = dry_run

    def apply(self, job: dict) -> bool:
        title = job.get("title", "?")
        company = job.get("company", "?")
        url = job.get("url", "")

        print(f"  -> {company} - {title} ({job.get('salary', '')})")
        self.logger.update_status("OPEN_DETAIL", job=job, dry_run=self.dry_run)

        try:
            # Open job detail page（断线重试）
            for attempt in range(1, 4):
                try:
                    self.page.get(url)
                    break
                except Exception as e:
                    err_msg = str(e)
                    is_disconnect = any(
                        kw in err_msg
                        for kw in ("连接", "Disconnected", "Connection", "连接已断开", "Target closed")
                    )
                    if attempt < 3 and is_disconnect:
                        wait = 5 * attempt
                        print(f"    ⚠ 详情页加载异常(第{attempt}次)，{wait}s后重试: {e}")
                        time.sleep(wait)
                        try:
                            self.page.reconnect()
                        except Exception:
                            pass
                    else:
                        raise
            random_delay(3, 6)

            # Check if redirected to login
            cur_url = self.page.url
            if "login" in cur_url.lower() or "web/user" in cur_url:
                print("    X need login")
                self.logger.log(job, "failed", "need login")
                return False

            # Check for security verification
            if self._check_verify():
                print("    ! security verify triggered, wait 30s...")
                time.sleep(30)
                self.page.get(url)
                random_delay(3, 6)

            # Simulate reading JD
            random_scroll(self.page)
            random_delay(2, 4)

            # 抓 JD 正文（用于 AI 生成招呼语/意图回复；失败不影响主流程）
            try:
                jd_text = ""
                for sel in [
                    "css:.job-sec-text",
                    "css:.job-detail-section .text",
                    "css:.job-detail .job-sec .text",
                    "css:div[class*='job-detail-section']",
                ]:
                    try:
                        el = self.page.ele(sel, timeout=1)
                        if el:
                            t = (el.text or "").strip()
                            if t and len(t) > len(jd_text):
                                jd_text = t
                    except Exception:
                        continue
                if jd_text:
                    job["jd"] = jd_text[:1500]
            except Exception:
                pass

            # 持久化 JD 到 data/jd_cache.json，聊天阶段可回查（即便对话页JD折叠）
            try:
                if job.get("jd"):
                    self._save_jd_cache(job)
            except Exception as _e:
                pass

            # === JD匹配分闸门 === 低分直接skip，避免海投+留坏印象
            try:
                min_score = int(self.config.get("match", {}).get("min_score", 55))
                job["profile"] = self.config.get("profile") or {}
                go, score, reason = jd_should_apply(job, min_score=min_score)
                job["match_score"] = score
                job["match_reason"] = reason
                if not go:
                    ai_decision = maybe_ai_override_match(job, score, reason, min_score=min_score)
                    if ai_decision and ai_decision[0]:
                        go = True
                        reason = f"{reason} | {ai_decision[1]}"
                        job["match_reason"] = reason
                    elif ai_decision and not ai_decision[0]:
                        reason = f"{reason} | {ai_decision[1]}"
                        job["match_reason"] = reason
                    if go:
                        pass
                    else:
                        print(f"    skip (match_score={score}) {reason}")
                        self.logger.update_status("SKIPPED_LOW_MATCH", job=job, score=score, reason=reason, dry_run=self.dry_run)
                        self.logger.log(job, "skipped", f"low_match:{score}|{reason[:80]}")
                        return False
                if go:
                    print(f"    ✓ match_score={score} {reason[:100]}")
                    status = "MATCHED_AI_REVIEW" if "AI_REVIEW_PASS" in reason else "MATCHED"
                    self.logger.update_status(status, job=job, score=score, reason=reason, dry_run=self.dry_run)
            except Exception as _e:
                print(f"    ⚠ matcher error: {_e}, 继续投递")

            greeting = self._build_greeting(job)
            job["greeting_preview"] = greeting
            if self.dry_run:
                print("    [DRY-RUN] 不点击立即沟通，不发送消息/简历")
                print(f"    [DRY-RUN] 招呼语: {greeting}")
                self.logger.update_status("DRY_RUN_READY", job=job, greeting=greeting, dry_run=True)
                self.logger.log(job, "skipped", f"dry_run score={job.get('match_score', '')} greeting={greeting[:80]}")
                return True

            # Find chat button
            chat_btn = self._find_chat_button()
            if chat_btn is None:
                print("    skip (no chat btn / already chatted)")
                self.logger.log(job, "skipped", "no chat button")
                return False

            if chat_btn == "already_chatted":
                print("    skip (already chatted)")
                self.logger.log(job, "skipped", "already chatted")
                return False

            # Click 立即沟通 - BOSS auto-sends default greeting
            # 点击前加 2-5s 随机停顿（模拟真人看完 JD 再点），降低软限流触发概率
            time.sleep(random.uniform(2, 5))
            print("    clicking chat button...")
            chat_btn.click()
            random_delay(5, 8)

            limit_text = self._detect_daily_chat_limit()
            if limit_text:
                msg = f"daily communication limit reached: {limit_text[:80]}"
                print(f"    ⛔ 今日沟通上限已达，停止继续投递: {limit_text[:80]}")
                self.logger.update_status("DAILY_CHAT_LIMIT_REACHED", job=job, reason=limit_text, dry_run=self.dry_run)
                self.logger.log(job, "skipped", msg)
                self._confirm_limit_dialog()
                raise DailyCommunicationLimitReached(msg)

            cur_url = self.page.url
            entered_chat = ("chat" in cur_url or "message" in cur_url)

            if not entered_chat:
                try:
                    dialog = self.page.ele(".dialog-container", timeout=1)
                    if dialog:
                        entered_chat = True
                except:
                    pass

            if not entered_chat:
                print("    ⚠ 点击后未进入聊天页/确认弹窗，不能确认已发送简历")
                self.logger.log(job, "failed", "chat page not entered after click")
                return False

            # 进入了聊天页，发送自定义招呼语（预设已发时追发差异化话术）
            self._last_greeting_mode = None
            self.logger.update_status("CHAT_ENTERED", job=job, dry_run=self.dry_run)
            sent_ok = greeting and self._send_greeting(greeting, job)
            if sent_ok:
                self.logger.update_status("GREETING_SENT", job=job, greeting=greeting, dry_run=self.dry_run)
                mode = getattr(self, "_last_greeting_mode", None)
                if mode == "preset_plus_followup":
                    print(f"    OK! BOSS预设招呼+个性化追发 双发成功")
                elif mode == "preset_only":
                    print(f"    OK! BOSS预设招呼已发送（v3协议）")
                elif mode == "preset_confirmed":
                    print(f"    OK! BOSS 预设招呼语已确认发送")
                else:
                    print(f"    OK! custom greeting sent")

                final_note = greeting
                self.logger.log(job, "success", final_note)
                self.logger.update_status("GREETING_SENT_WAIT_HR", job=job, note=final_note, mode=mode, dry_run=self.dry_run)
                print(f"    📎 简历暂不主动发送，等待HR回复后由聊天监听补发")
            else:
                # custom greeting 失败 — 依赖 BOSS 点击立即沟通时自带的默认招呼语
                # 注意：BOSS 是否真的自动发了默认招呼语取决于版本，可能是无声失败
                print(f"    ⚠ custom greeting FAILED, fallback to BOSS auto-greeting (may be silent fail)")
                self.logger.log(job, "failed", "custom greeting failed")
                return False
            return True

        except DailyCommunicationLimitReached:
            raise
        except Exception as e:
            print(f"    X error: {e}")
            self.logger.log(job, "failed", str(e)[:100])
            return False

    def _detect_daily_chat_limit(self) -> str:
        """Return limit dialog text when BOSS blocks new communication today."""
        limit_markers = ("无法进行沟通", "150位BOSS", "明天再来", "休息一下")
        selectors = ("css:.dialog-container", "css:.boss-dialog", "css:.dialog-wrap")
        for sel in selectors:
            try:
                dialog = self.page.ele(sel, timeout=0.5)
                if not dialog:
                    continue
                text = (dialog.text or "").strip()
                if text and any(marker in text for marker in limit_markers):
                    return " ".join(text.split())
            except Exception:
                continue
        try:
            body_text = (self.page.ele("tag:body", timeout=0.5).text or "").strip()
            if body_text and any(marker in body_text for marker in limit_markers):
                return " ".join(body_text.split())[:200]
        except Exception:
            pass
        return ""

    def _confirm_limit_dialog(self) -> None:
        """Close the quota dialog so the page is ready for chat polling."""
        for sel in ("text:确定", "css:.btn-sure", "css:.dialog-footer .btn"):
            try:
                btn = self.page.ele(sel, timeout=0.5)
                if btn:
                    try:
                        btn.click(by_js=True)
                    except Exception:
                        btn.click()
                    return
            except Exception:
                continue

    def _send_resume_if_possible(self) -> bool:
        """投递成功后尽量发送在线简历；返回是否确认已发/已存在。"""
        try:
            cur_url = self.page.url
            if "chat" not in cur_url and "message" not in cur_url:
                print("    ⚠ 当前不在聊天页，跳过自动发简历")
                return False
            from chat_actions import ChatActions
            actions = ChatActions(self.page)
            return bool(actions.send_online_resume())
        except Exception as _re:
            print(f"    ⚠ 简历推送异常: {_re}")
            return False

    def _find_chat_button(self):
        """Find the chat button. Returns element, 'already_chatted', or None."""
        # Primary: 立即沟通 (new contact)
        try:
            btn = self.page.ele("text:立即沟通", timeout=3)
            if btn:
                print("    found: 立即沟通")
                return btn
        except:
            pass

        # 继续沟通 = already contacted, skip
        try:
            btn = self.page.ele("text:继续沟通", timeout=1)
            if btn:
                print("    found: 继续沟通 (already contacted)")
                return "already_chatted"
        except:
            pass

        # 已沟通 = already contacted, skip
        try:
            btn = self.page.ele("text:已沟通", timeout=1)
            if btn:
                print("    found: 已沟通 (already contacted)")
                return "already_chatted"
        except:
            pass

        # CSS selectors fallback
        selectors = [
            ".btn-startchat",
            ".op-btn-chat",
        ]
        for sel in selectors:
            try:
                btn = self.page.ele(sel, timeout=1)
                if btn:
                    text = btn.text.strip()
                    print(f"    found btn: [{sel}] text='{text}'")
                    if "已" in text:
                        return "already_chatted"
                    return btn
            except:
                continue

        return None

    def _extract_jd_highlights(self, jd: str, tags) -> dict:
        """从 JD 文本+tags 提取关键技术栈+业务方向，用于生成个性化招呼语。"""
        jd_lower = (jd or "").lower()
        tags_str = " ".join(tags or []).lower() if tags else ""
        blob = f"{jd_lower} {tags_str}"

        # 技术栈关键词（按优先级匹配）
        tech_map = [
            ("项目管理", ["项目管理", "项目计划", "项目协调", "项目交付"]),
            ("Scrum/敏捷", ["scrum", "敏捷", "迭代", "冲刺"]),
            ("NPI", ["npi", "导入", "试产", "量产"]),
            ("需求分析", ["需求分析", "需求管理", "需求拆分"]),
            ("Python", ["python"]),
            ("数据分析", ["数据分析", "数据驱动", "sql"]),
            ("MySQL/SQL", ["mysql", "sql"]),
            ("Axure", ["axure"]),
            ("跨团队协作", ["跨团队", "跨部门", "多方协作"]),
            ("Jenkins/CI", ["jenkins", "持续集成", "ci"]),
            ("金融/银行", ["金融", "银行", "支付", "贷款", "信贷", "跨境"]),
            ("产品规划", ["产品规划", "产品设计", "产品迭代"]),
            ("AI/大模型", ["ai agent", "agent", "智能体", "大模型"]),
        ]
        hits = []
        for name, kws in tech_map:
            for kw in kws:
                if kw in blob:
                    hits.append(name)
                    break
            if len(hits) >= 4:
                break

        # 业务方向
        domain = ""
        for d in ["金融", "银行", "跨境", "数字化", "电商", "硬件", "AI", "消费电子"]:
            if d.lower() in blob:
                domain = d
                break

        return {"tech": hits, "domain": domain}

    def _runtime_profile(self) -> dict:
        profile = dict(self.config.get("profile") or {})
        fallback = load_resume()
        skills = profile.get("skills") if isinstance(profile.get("skills"), list) else []
        titles = profile.get("target_titles") if isinstance(profile.get("target_titles"), list) else []
        years = profile.get("years_experience")
        if years not in (None, ""):
            try:
                experience = f"{float(years):g}年"
            except (TypeError, ValueError):
                experience = str(years)
        else:
            experience = fallback.get("experience") or "多年"
        return {
            "experience": experience,
            "skills": skills or fallback.get("skills", []),
            "target_titles": titles or [fallback.get("target_direction", "")],
        }

    def _profile_skill_hits(self, jd: str, tags) -> list[str]:
        profile = self._runtime_profile()
        blob = f"{jd or ''} {' '.join(tags or [])}".lower()
        hits = []
        for skill in profile["skills"]:
            text = str(skill).strip()
            if text and text.lower() in blob:
                hits.append(text)
            if len(hits) >= 3:
                break
        if hits:
            return hits
        return [str(skill).strip() for skill in profile["skills"][:3] if str(skill).strip()]

    def _capability_phrase(self, skills: list[str]) -> str:
        lowered = " ".join(skills).lower()
        # 项目经理画像优先 — 命中即返回，避免被附带的 MySQL/Python 等技能词误判成后端岗
        if re.search(r"项目管理|项目经理|scrum|npi|跨团队|跨部门|交付|产品|axure|需求", lowered):
            return "项目管理、跨团队协同、全流程交付和NPI管控经验"
        if re.search(r"测试|selenium|pytest|postman|jmeter|qa", lowered):
            return "测试开发、接口自动化和质量保障经验"
        # 仅当真正出现后端核心技术词时才用后端话术
        if re.search(r"\bjava\b|spring\s*boot|spring\s*cloud|kafka|rabbitmq", lowered):
            return "Java后端、Spring Boot/Spring Cloud、MySQL/Redis等项目经验"
        return "项目交付、跨团队协同和需求管控经验"

    def _build_priority_greeting(self, company: str, title: str, jd: str) -> str | None:
        """大厂/金融科技定向招呼语，突出 HSBC 背景和跨境金融经验。"""
        jd_lower = (jd or "").lower()
        company_lower = company.lower()

        # 金融科技/银行系：强调 HSBC 合规+跨境
        if any(k in company_lower for k in ["微众", "招银", "汇丰", "hsbc", "htss", "平安"]):
            return _build_varied_greeting(company, title)

        # 大模型/AI原生公司
        if any(k in company_lower for k in ["月之暗面", "moonshot", "商汤", "百度"]):
            return _build_varied_greeting(company, title)

        # 跨境支付/电商
        if any(k in company_lower for k in ["airwallex", "空中云汇", "shopee", "sea", "dhl"]):
            return _build_varied_greeting(company, title)

        # 大厂通用（腾讯/字节/阿里/蚂蚁）
        if any(k in company_lower for k in ["腾讯", "字节", "阿里", "蚂蚁"]):
            if re.search(r"ai|大模型|agent|智能体|llm", jd_lower):
                return _build_varied_greeting(company, title)
            return _build_varied_greeting(company, title)

        return None

    def _build_greeting(self, job: dict) -> str:
        """根据职位信息构建个性化招呼语。
        优先 config 固定招呼语（用户指定原文），AI 仅作补充；再 fallback 硬编码。
        """
        profile = self._runtime_profile()
        title = job.get("title", "测试开发")
        company = job.get("company", "")
        jd = job.get("jd", "") or ""
        tags = job.get("tags", []) or []

        # === 大厂/金融科技优先招呼语 ===
        priority_companies: list[str] = self.config.get("search", {}).get("priority_companies", [])
        is_priority = any(pc and pc in company for pc in priority_companies)
        if is_priority:
            greeting = self._build_priority_greeting(company, title, jd)
            if greeting:
                print(f"    ⭐ 大厂定向招呼: {greeting[:60]}...")
                return greeting

        # === config 固定招呼语优先（用户指定原文，原样发送）===
        templates = self.config.get("greetings", [])
        if not templates:
            single = self.config.get("greeting", "")
            if single:
                templates = [single]
        if templates:
            template = random.choice(templates)
            return template.replace("{job_title}", title).replace("{company}", company)

        # === AI 路径（greeting 意图）===
        if should_use_ai("greeting"):
            try:
                ai_text = ai_generate(
                    "greeting",
                    messages=[],
                    job_info={
                        "title": title,
                        "company": company,
                        "salary": job.get("salary", ""),
                        "jd": jd,
                        "tags": tags,
                    },
                )
                if ai_text and 10 <= len(ai_text) <= 200:
                    print(f"    🤖 AI 招呼语: {ai_text}")
                    return ai_text
            except Exception as e:
                print(f"    ! AI 招呼语失败 fallback 模板: {e}")

        # === JD 驱动的动态模板（AI 不可用/超时时）===
        try:
            hl = self._extract_jd_highlights(jd, tags)
            tech_hits = self._profile_skill_hits(jd, tags) or hl["tech"]
            domain = hl["domain"]

            if tech_hits:
                my_stack = tech_hits[:3]
                stack_str = "、".join(my_stack)
                ability = self._capability_phrase(profile["skills"])
                # 用 job hash 选模板，保证同一职位稳定但不同职位多样
                import hashlib
                seed = int(hashlib.md5(f"{company}{title}".encode()).hexdigest()[:8], 16)
                templates = [
                    _build_varied_greeting(company, title),
                ]
                chosen = templates[0]
                print(f"    📝 JD驱动招呼: [{stack_str}] {chosen[:50]}...")
                return chosen
        except Exception as e:
            print(f"    ! JD驱动模板失败: {e}")

        # 兜底
        target = "、".join([t for t in profile["target_titles"] if t][:2]) or "岗位"
        skills = "、".join([s for s in profile["skills"] if s][:3])
        return _build_varied_greeting(company, title)

    def _send_chat_followup(self, text: str) -> bool:
        """在 chat 页追发一条个性化消息。调用前必须已进入 chat 页面。
        复用 chat_monitor.send_message 的多策略输入逻辑。
        """
        try:
            # 等 chat 页 DOM 稳定
            time.sleep(1.5)

            # 先等聊天消息区出现
            chat_area = None
            for _ in range(6):
                try:
                    chat_area = self.page.ele('.chat-message', timeout=1)
                    if chat_area:
                        break
                except Exception:
                    pass
                time.sleep(0.5)

            if chat_area:
                try:
                    chat_area.scroll.to_bottom()
                    time.sleep(0.3)
                except Exception:
                    pass

            # 找输入框 — chat 页 textarea 主力
            input_el = None
            for _ in range(6):
                try:
                    input_el = self.page.ele("tag:textarea", timeout=1)
                    if input_el:
                        break
                except Exception:
                    pass
                try:
                    input_el = self.page.ele("css:[contenteditable='true']", timeout=1)
                    if input_el:
                        break
                except Exception:
                    pass
                time.sleep(0.5)

            if not input_el:
                print(f"    ! 追发：未找到 chat 输入框")
                return False

            # JS 强制可见+聚焦
            try:
                input_el.run_js("""
                    this.style.display='block';this.style.visibility='visible';this.style.opacity='1';
                    this.scrollIntoView({block:'center'});this.focus();
                """)
                time.sleep(0.3)
            except Exception:
                pass

            # 输入
            try:
                input_el.click(by_js=True)
                time.sleep(0.3)
                try: input_el.clear()
                except Exception: pass
                input_el.input(text)
                time.sleep(0.6)
            except Exception as e1:
                # JS 兜底
                try:
                    escaped = text.replace("\\", "\\\\").replace("`", "\\`").replace("$", "\\$")
                    input_el.run_js(f"""
                        this.focus();this.value=`{escaped}`;
                        this.dispatchEvent(new Event('input',{{bubbles:true}}));
                        this.dispatchEvent(new Event('change',{{bubbles:true}}));
                    """)
                    time.sleep(0.6)
                except Exception as e2:
                    print(f"    ! 追发输入失败: {e1} / {e2}")
                    return False

            # 发送
            # 1) .btn-sure-v2
            try:
                send_btn = self.page.ele('.btn-sure-v2', timeout=2)
                if send_btn and "disabled" not in (send_btn.attr("class") or ""):
                    send_btn.click(by_js=True)
                    time.sleep(1)
                    return True
            except Exception:
                pass
            # 2) Enter
            try:
                from DrissionPage.common import Keys
                input_el.input(Keys.ENTER)
                time.sleep(1)
                return True
            except Exception:
                pass
            # 3) JS Enter
            try:
                input_el.run_js("""
                    this.dispatchEvent(new KeyboardEvent('keydown',{key:'Enter',code:'Enter',keyCode:13,bubbles:true}));
                """)
                time.sleep(1)
                return True
            except Exception as e:
                print(f"    ! 追发发送失败: {e}")
                return False
        except Exception as e:
            print(f"    ! 追发异常: {e}")
            return False

    def _build_followup_greeting(self, job: dict) -> str:
        """构建追发话术：BOSS 预设招呼语发出后，在聊天页追发的第二条差异化定制消息。
        与主招呼语不同：带公司/岗位占位符、按岗位轮换、侧重岗位匹配点。
        config 里 followup_greetings 为空时，回落到主招呼语（保持原行为）。
        """
        templates = self.config.get("followup_greetings", [])
        if not templates:
            return ""
        company = job.get("company", "")
        title = job.get("title", "")
        chosen = random.choice(templates)
        return chosen.replace("{company}", company).replace("{title}", title)

    def _send_greeting(self, text: str, job: dict | None = None) -> bool:
        """在聊天页发送招呼语 — 对齐 chat_monitor.send_message 的成功策略
        预设招呼语已发出时，追发差异化定制话术（_build_followup_greeting）；否则发 text 本身。
        """
        try:
            preset_already_sent = False
            # 等聊天页/弹窗渲染完成（BOSS 点击立即沟通后有时是弹窗，有时是跳转）
            time.sleep(3)

            # ---- BOSS 2026-11 新变体：点击后先弹"选择简历"中间弹窗 ----
            # DOM 特征: .choose-resume-dialog / 含 .resume-item 或 "在线简历" 文案
            # 不选简历就直接找输入框会超时失败（diag: dialog=8 contentEditable=0）
            try:
                for rsel in ["css:.choose-resume-dialog", "css:div[class*='choose-resume']", "css:.dialog-wrap.active"]:
                    try:
                        rd = self.page.ele(rsel, timeout=1)
                        if not rd:
                            continue
                        # 确认是简历选择弹窗（含"简历"文案或 resume-item 列表）
                        rd_txt = (rd.text or "")
                        resume_item = None
                        try:
                            resume_item = rd.ele("css:[class*='resume-item']", timeout=0.8)
                        except Exception:
                            resume_item = None
                        if not (resume_item or ("简历" in rd_txt)):
                            continue
                        print(f"    → 检测到选择简历弹窗 [{rsel}]，默认选第一份简历")
                        click_target = resume_item
                        if not click_target:
                            # 兜底：点"在线简历"文案元素
                            for tsel in ["text:在线简历", "text:默认简历", "css:.dialog-wrap.active [class*='resume']:not([class*='title']):not([class*='head'])"]:
                                try:
                                    click_target = rd.ele(tsel, timeout=0.8)
                                    if click_target:
                                        break
                                except Exception:
                                    continue
                        if click_target:
                            try:
                                click_target.click(by_js=True)
                            except Exception:
                                try:
                                    click_target.click()
                                except Exception:
                                    pass
                            time.sleep(2)  # 等弹窗跳转/加载
                            print("    ✓ 已选择简历，继续后续流程")
                        break
                    except Exception:
                        continue
            except Exception:
                pass

            # ---- BOSS 2026-04 新流程：点"立即沟通"后出现"已向BOSS发送消息"确认弹窗 ----
            # DOM: <div class="dialog-container">
            #        <div class="dialog-title"><h3>已向BOSS发送消息</h3></div>
            #        <div class="dialog-con"><div class="greet-con">[账号预设招呼语]</div></div>
            #        <span class="btn btn-sure" ka="dialog_confirm">继续沟通</span>
            # 这里 BOSS 已经自动发了预设招呼语，但给了"继续沟通"按钮 → 点它进聊天页，追发个性化消息。
            post_send_dialog = None
            try:
                # 多选择器找这个 confirm dialog
                for dsel in ["css:.dialog-container", "css:.greet-pop", "css:.greet-boss-pop"]:
                    try:
                        d = self.page.ele(dsel, timeout=1.2)
                        if d:
                            # 必须含 greet-con（确认弹窗特征），否则是其他 dialog
                            gc = None
                            try:
                                gc = d.ele("css:.greet-con", timeout=0.5)
                            except Exception:
                                gc = None
                            if gc:
                                post_send_dialog = d
                                try:
                                    preset_txt = (gc.text or "").strip()[:80]
                                    if preset_txt:
                                        print(f"    → BOSS 已自动发送预设招呼语: {preset_txt}")
                                        preset_already_sent = True
                                except Exception:
                                    preset_already_sent = True
                                    pass
                                break
                    except Exception:
                        continue

                if post_send_dialog:
                    # 点"继续沟通" → 跳转 chat 页
                    confirm_btn = None
                    for sel in ["css:.btn-sure[ka='dialog_confirm']", "css:.btn-sure", "text:继续沟通"]:
                        try:
                            b = post_send_dialog.ele(sel, timeout=1)
                            if b:
                                confirm_btn = b
                                break
                        except Exception:
                            continue
                    if not confirm_btn:
                        # 兜底全局找
                        try:
                            confirm_btn = self.page.ele("text:继续沟通", timeout=1)
                        except Exception:
                            pass
                    if confirm_btn:
                        try:
                            confirm_btn.click(by_js=True)
                        except Exception:
                            try:
                                confirm_btn.click()
                            except Exception:
                                pass
                        time.sleep(3)  # 等 chat 页加载

                        # [2026-04-19 晚 v4] BOSS 预设发完后，继续追发一条 AI 个性化招呼
                        # 旧 v3 在进入 chat 页直接 return，浪费了生成的 greeting
                        # 现在 fall through 到下方输入框定位+发送逻辑，追发 greeting
                        cur_url = self.page.url
                        if "chat" in cur_url or "message" in cur_url:
                            print(f"    → 已进入聊天页 {cur_url[:80]}，准备追发个性化招呼")
                            # 不 return，继续走下面的输入框查找+发送逻辑
                        else:
                            # 没进聊天页，仅确认预设
                            self._last_greeting_mode = "preset_confirmed"
                            print(f"    OK! 预设招呼语已确认（未进 chat 页）")
                            return True
                    else:
                        print(f"    ! 确认弹窗内未找到「继续沟通」按钮")
            except Exception as ge:
                print(f"    ! 弹窗处理异常: {ge}")
                pass

            # 找输入框 — 选择器从宽到窄，对齐 chat_monitor 里已验证可用的路径
            # DOM 实测: <div contenteditable="true" id="chat-input" class="chat-input">
            input_sel = [
                "css:#chat-input",                               # BOSS 聊天页实测 id
                "css:div.chat-input[contenteditable='true']",    # BOSS 聊天页实测 class
                "tag:textarea",                                  # chat_monitor 主力 selector
                "css:[contenteditable='true']",                  # chat_monitor 兜底 selector
                "css:div.chat-input div[contenteditable='true']",
                "css:div[contenteditable='true'].ql-editor",
                "css:div.input-area div[contenteditable='true']",
                "css:textarea.chat-input",
                "css:textarea[placeholder]",                      # 通用 textarea
            ]
            input_el = None
            matched_sel = None
            for sel in input_sel:
                try:
                    el = self.page.ele(sel, timeout=1.5)
                    if el:
                        input_el = el
                        matched_sel = sel
                        break
                except:
                    continue

            # ---- 弹窗路径：dialog 内部找输入框 ----
            if not input_el:
                dialog_selectors = [
                    ".dialog-container",
                    ".boss-dialog",
                    ".chat-dialog",
                    "[class*='dialog'][class*='chat']",
                    "[class*='start-chat']",
                    "[class*='dialog']",
                ]
                for dlg_sel in dialog_selectors:
                    try:
                        dlg = self.page.ele(dlg_sel, timeout=1)
                        if not dlg:
                            continue
                        print(f"    → 进入弹窗容器 [{dlg_sel}] 找输入框")
                        # 先等弹窗内部渲染
                        time.sleep(1)
                        for sel in input_sel:
                            try:
                                el = dlg.ele(sel, timeout=1.5)
                                if el:
                                    input_el = el
                                    matched_sel = f"{dlg_sel} > {sel}"
                                    break
                            except:
                                continue
                        if input_el:
                            break
                    except:
                        continue

            # ---- JS 兜底：直接查 DOM 最顶层可见 contentEditable ----
            if not input_el:
                try:
                    js_found = self.page.run_js("""
                        var els = document.querySelectorAll('[contenteditable="true"]');
                        for (var i = 0; i < els.length; i++) {
                            var r = els[i].getBoundingClientRect();
                            if (r.width > 0 && r.height > 0) return i;
                        }
                        return -1;
                    """)
                    if js_found is not None and js_found >= 0:
                        all_ce = self.page.eles("css:[contenteditable='true']")
                        if all_ce and int(js_found) < len(all_ce):
                            input_el = all_ce[int(js_found)]
                            matched_sel = f"js-visible-contenteditable[{js_found}]"
                            print(f"    → JS 兜底找到可见 contentEditable[{js_found}]")
                except Exception as je:
                    print(f"    ! JS 兜底失败: {je}")

            # ---- iframe 兜底：BOSS 弹窗聊天框可能嵌在 iframe 里 ----
            frame_input_el = None
            if not input_el:
                try:
                    iframes = self.page.eles("tag:iframe")
                    print(f"    → 主文档无输入框，尝试 iframe 遍历 (共 {len(iframes)} 个 iframe)")
                    for fi, ifr in enumerate(iframes):
                        try:
                            # 切到 iframe 上下文
                            frame = self.page.get_frame(ifr)
                            if not frame:
                                continue
                            for sel in input_sel:
                                try:
                                    el = frame.ele(sel, timeout=1)
                                    if el:
                                        # 可见性检查
                                        try:
                                            r = el.run_js("var r=this.getBoundingClientRect();return r.width>0&&r.height>0;")
                                        except Exception:
                                            r = True
                                        if r:
                                            input_el = el
                                            frame_input_el = frame  # 记下 frame，发送按钮也得在里面找
                                            matched_sel = f"iframe[{fi}] > {sel}"
                                            print(f"    → iframe[{fi}] 命中: {sel}")
                                            break
                                except Exception:
                                    continue
                            if input_el:
                                break
                        except Exception as fe:
                            print(f"    ! iframe[{fi}] 访问失败: {fe}")
                            continue
                except Exception as ife:
                    print(f"    ! iframe 兜底失败: {ife}")

            if not input_el:
                if preset_already_sent:
                    self._last_greeting_mode = "preset_only"
                    print("    → 已有BOSS预设招呼语，未找到输入框，跳过追发")
                    return True
                # 诊断日志：当前 URL + 可见 textarea/contenteditable 数量 + iframe 数
                try:
                    diag = self.page.run_js("""
                        var ta = document.querySelectorAll('textarea').length;
                        var ce = document.querySelectorAll('[contenteditable=\"true\"]').length;
                        var dlg = document.querySelectorAll('.dialog-container, .boss-dialog, [class*=\"dialog\"]').length;
                        var ifr = document.querySelectorAll('iframe').length;
                        return 'url=' + location.pathname + ' textarea=' + ta + ' contentEditable=' + ce + ' dialog=' + dlg + ' iframe=' + ifr;
                    """)
                    print(f"    ! 未找到输入框 [diag: {diag}]")
                    # 首次失败 dump HTML — 留一份方便下次 DOM 变了能肉眼看
                    try:
                        import os as _os, time as _time
                        from pathlib import Path as _P
                        dump_dir = _P(__file__).parent / "data" / "dom_dumps"
                        dump_dir.mkdir(parents=True, exist_ok=True)
                        # 只在目录文件少于 5 个时 dump，避免磁盘爆
                        if len(list(dump_dir.glob("*.html"))) < 5:
                            ts = _time.strftime("%Y%m%d_%H%M%S")
                            html = self.page.html
                            (dump_dir / f"greeting_fail_{ts}.html").write_text(html, encoding="utf-8")
                            print(f"    💾 DOM dump -> data/dom_dumps/greeting_fail_{ts}.html")
                    except Exception as de:
                        print(f"    ! DOM dump 失败: {de}")
                except Exception:
                    print(f"    ! 未找到输入框")
                return False

            # 记录是否在 iframe 上下文，后面发送按钮也得在 frame 里找
            self._greeting_frame = frame_input_el  # None = 主文档

            print(f"    ✓ 输入框命中: {matched_sel}")

            # 策略1: JS 强制可见 + 聚焦（对齐 chat_monitor 策略1）
            try:
                input_el.run_js(
                    "this.style.display='block';this.style.visibility='visible';"
                    "this.style.opacity='1';this.scrollIntoView({block:'center'});this.focus();"
                )
                time.sleep(0.3)
            except:
                pass

            # 点击聚焦
            try:
                input_el.click(by_js=True)
            except Exception:
                pass
            time.sleep(0.4)

            # 清空（contenteditable div 的 clear() 不可靠，用 JS）
            try:
                input_el.run_js(
                    "if(this.value!==undefined){this.value='';}else{this.innerText='';};"
                    "this.dispatchEvent(new Event('input',{bubbles:true}));"
                )
            except Exception:
                try:
                    input_el.clear()
                except Exception:
                    pass

            # 输入
            # 预设招呼语已发出时 → 追发差异化定制话术；否则发 text 本身
            send_text = text
            if preset_already_sent and job is not None:
                followup = self._build_followup_greeting(job)
                if followup:
                    send_text = followup
                    print(f"    → 预设已发，追发差异化话术: {send_text[:60]}...")
            input_el.input(send_text)
            try:
                input_el.run_js("""
                    this.dispatchEvent(new Event('input', {bubbles: true}));
                    this.dispatchEvent(new Event('change', {bubbles: true}));
                """)
            except Exception:
                pass
            # 等待发送按钮从 disabled 变为可用（BOSS 监听 input 事件后才 enable）
            time.sleep(0.8)

            # 发送：优先点击发送按钮。BOSS 的 textarea/contenteditable 在部分页面里
            # Enter 会变成换行/草稿，随后切聊天页会触发"未处理提示框"。
            sent = False
            btn_ctx = getattr(self, "_greeting_frame", None) or self.page
            send_btn = self._find_greeting_send_button(btn_ctx)
            if send_btn:
                try:
                    send_btn.click(by_js=True)
                    sent = self._wait_greeting_sent(input_el, send_text)
                except Exception as e:
                    print(f"    ! 点击发送按钮失败: {e}")

            if not sent:
                try:
                    from DrissionPage.common import Keys
                    input_el.input(Keys.ENTER)
                    sent = self._wait_greeting_sent(input_el, send_text)
                    if not sent:
                        print("    ! Enter 后未确认发送成功，可能仍是草稿")
                except Exception as e:
                    print(f"    ! Enter 发送失败: {e}")

            if not sent:
                self._clear_greeting_draft(input_el)

            if sent:
                print(f"    ✅ 招呼语已发送")
                return True
            if preset_already_sent:
                self._last_greeting_mode = "preset_only"
                print("    → 已有BOSS预设招呼语，追发失败但不阻断投递")
                return True
            return False
        except Exception as e:
            print(f"    ! 发送招呼语失败: {e}")
            if getattr(self, "_last_greeting_mode", None) in ("preset_confirmed", "preset_only"):
                return True
            return False

    def _find_greeting_send_button(self, ctx):
        # DOM 实测: <button type="send" class="btn-v2 btn-sure-v2 btn-send disabled">发送</button>
        # 输入后 BOSS 会移除 disabled class，这里在输入 0.8s 后调用
        selectors = [
            "css:button[type='send']",          # BOSS 聊天页实测 type=send
            "css:.btn-send:not(.disabled)",     # 已激活的发送按钮
            "css:.btn-send",                    # 兜底取 btn-send（含 disabled，点击时再检查）
            "css:.send-message:not(.disable)",
            "css:.send-message",
            "css:.btn-sure-v2:not(.disabled)",
            "css:.btn-sure-v2",
            "css:.btn-sure",
            "css:button.send-btn",
            "css:.btn-send-msg",
            "css:button[class*='send']",
            "css:button[class*='sure']",
            "text:发送",
        ]
        for selector in selectors:
            try:
                btn = ctx.ele(selector, timeout=1)
                if btn:
                    cls = btn.attr("class") or ""
                    # disabled 但是 btn-send 类型的按钮，输入后可能已激活，继续尝试
                    return btn
            except Exception:
                continue
        return None

    def _read_greeting_input(self, input_el) -> str:
        try:
            value = input_el.run_js(
                "return (this.value !== undefined ? this.value : (this.innerText || this.textContent || ''));"
            )
            return (value or "").strip()
        except Exception:
            try:
                return (input_el.text or "").strip()
            except Exception:
                return ""

    def _wait_greeting_sent(self, input_el, text: str, timeout: float = 4.0) -> bool:
        deadline = time.time() + timeout
        probe = (text or "").strip()[:24]
        while time.time() < deadline:
            time.sleep(0.4)
            if not self._read_greeting_input(input_el):
                return True
            if probe:
                try:
                    my_items = self.page.eles("css:li.item-myself", timeout=0.5)
                    for item in my_items[-5:]:
                        if probe in ((item.text or "").strip()):
                            return True
                except Exception:
                    pass
        return False

    def _clear_greeting_draft(self, input_el) -> None:
        try:
            input_el.clear()
            return
        except Exception:
            pass
        try:
            input_el.run_js(
                """
                if (this.value !== undefined) this.value = '';
                this.innerText = '';
                this.textContent = '';
                this.dispatchEvent(new Event('input', {bubbles: true}));
                this.dispatchEvent(new Event('change', {bubbles: true}));
                """
            )
        except Exception:
            pass

    def _check_verify(self) -> bool:
        try:
            verify_selectors = [
                ".verify-wrap",
                "#captcha",
                ".slide-verify",
                "iframe[src*='verify']",
                ".geetest_panel",
                ".nc-container",
            ]
            for sel in verify_selectors:
                if self.page.ele(sel, timeout=0.5):
                    return True
        except:
            pass
        return False

    def _save_jd_cache(self, job: dict):
        """把投递时抓到的 JD 持久化，聊天阶段可回查（company+title 索引）"""
        import json as _json
        from pathlib import Path as _P
        cache_path = _P(__file__).parent / "data" / "jd_cache.json"
        cache_path.parent.mkdir(parents=True, exist_ok=True)
        data = {}
        if cache_path.exists():
            try:
                data = _json.loads(cache_path.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        company = (job.get("company") or "").strip()
        title = (job.get("title") or "").strip()
        if not company or not title:
            return
        key = f"{company}||{title}"
        data[key] = {
            "company": company,
            "title": title,
            "salary": job.get("salary", ""),
            "location": job.get("location", ""),
            "tags": job.get("tags", []),
            "jd": (job.get("jd") or "")[:1500],
            "url": job.get("url", ""),
            "ts": time.strftime("%Y-%m-%d %H:%M:%S"),
        }
        # 控制缓存上限：保留最近 500 条
        if len(data) > 500:
            items = sorted(data.items(), key=lambda kv: kv[1].get("ts", ""), reverse=True)[:500]
            data = dict(items)
        try:
            cache_path.write_text(_json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
        except Exception:
            pass
