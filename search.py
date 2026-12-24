from __future__ import annotations

"""
BOSS zhipin job search & filter
2025 DOM: ul.rec-job-list > div.card-area > div.job-card-wrap > li (job card)
  Inside each li:
    a.job-name (title + href to detail)
    .job-salary
    .tag-list li (experience, education tags)
    .boss-name (company)
    .company-location
Strategy: find all a.job-name, walk up to parent li for full card context
"""
import time
import random
import re
import json
import unicodedata
from urllib.parse import quote
from anti_detect import random_delay, random_scroll


_BOSS_DIGIT_MAP = str.maketrans({
    "\ue031": "0",
    "\ue032": "1",
    "\ue033": "2",
    "\ue034": "3",
    "\ue035": "4",
    "\ue036": "5",
    "\ue037": "6",
    "\ue038": "7",
    "\ue039": "8",
    "\ue03a": "9",
})


def normalize_salary_text(text: str) -> str:
    return (text or "").translate(_BOSS_DIGIT_MAP)


def parse_salary_range_k(text: str) -> tuple[int, int] | None:
    sal = normalize_salary_text(text)
    m = re.search(r'(\d+)\s*[-~]\s*(\d+)\s*K', sal, re.IGNORECASE)
    if not m:
        return None
    return int(m.group(1)), int(m.group(2))


def compact_match_text(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"[\s/、,，|（）()_\-]+", "", normalized)


class JobSearcher:
    SEARCH_URL = "https://www.zhipin.com/web/geek/job?query={keyword}&city=101280600&sortType=3"

    def __init__(self, page, config: dict):
        self.page = page
        self.config = config
        self.max_pages = config["limits"]["max_pages"]
        self.blacklist_companies = config.get("blacklist", {}).get("companies", [])
        self.blacklist_titles = config.get("blacklist", {}).get("title_keywords", [])
        self.salary_min_k = config.get("search", {}).get("salary_min_k", 0)
        self.salary_max_min_k = config.get("search", {}).get("salary_max_min_k", 0)
        self.salary_target_min_k = config.get("search", {}).get("salary_target_min_k", 0)
        self.salary_target_max_k = config.get("search", {}).get("salary_target_max_k", 0)
        self.priority_companies: list[str] = config.get("search", {}).get("priority_companies", [])
        self.priority_salary_max_k: int = config.get("search", {}).get("priority_salary_max_k", 35)
        self.profile = config.get("profile") or {}
        self.direction_hints = self._build_direction_hints()

    def _profile_list(self, key: str) -> list[str]:
        value = self.profile.get(key)
        if isinstance(value, str):
            try:
                value = json.loads(value)
            except Exception:
                value = [value]
        if not isinstance(value, list):
            return []
        return [str(item).strip().lower() for item in value if str(item).strip()]

    def _build_direction_hints(self) -> tuple[str, ...]:
        hints: list[str] = []
        for item in self._profile_list("target_titles") + self._profile_list("skills"):
            hints.append(compact_match_text(item))
            hints.extend(token for token in re.split(r"[\s/、,，|]+", item) if len(token) >= 2)
        blob = " ".join(hints)
        if re.search(r"java|后端|spring|服务端", blob):
            hints.extend(["java", "后端", "服务端", "spring", "spring boot", "spring cloud", "微服务"])
        if re.search(r"项目|产品|scrum|npi|交付|商业分析", blob):
            hints.extend([
                "项目", "产品", "项目管理", "产品规划", "scrum", "npi",
                "交付", "商业分析", "需求分析", "跨团队",
            ])
        if re.search(r"硬件", blob):
            hints.extend(["硬件", "电子", "消费电子", "智能硬件", "iot", "npi"])
        if re.search(r"ai|大模型|agent|智能体", blob):
            hints.extend(["ai", "大模型", "agent", "智能体"])
        if not hints:
            hints = [
                "项目", "产品", "项目管理", "产品规划", "scrum", "npi",
                "交付", "商业分析", "需求分析", "跨团队", "pm",
                "金融", "跨境", "数字化",
            ]
        return tuple(dict.fromkeys(hints))

    def search(self, keyword: str) -> list:
        jobs = []
        url = self.SEARCH_URL.format(keyword=quote(keyword))

        # 断线重试：最多3次，间隔递增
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
                    print(f"    ⚠ 页面加载异常(第{attempt}次)，{wait}s后重试: {e}")
                    time.sleep(wait)
                    try:
                        self.page.reconnect()
                    except Exception:
                        pass
                else:
                    raise

        random_delay(3, 6)

        for page_num in range(1, self.max_pages + 1):
            print(f"  Page {page_num}...", flush=True)

            page_jobs = self._parse_job_list()
            if not page_jobs:
                print(f"  Page {page_num} empty, stop.", flush=True)
                break

            filtered = [j for j in page_jobs if self._filter_job(j)]
            jobs.extend(filtered)
            print(f"    Found {len(page_jobs)}, after filter {len(filtered)}", flush=True)

            if not self._next_page():
                break

            random_delay(3, 8)
            random_scroll(self.page)

        return jobs

    def _parse_job_list(self) -> list:
        jobs = []
        try:
            # Find all job-name elements (a tags with job title + URL)
            # 加超时，避免冷门关键词列表加载卡死
            name_els = self.page.eles(".job-name", timeout=8)
            if not name_els:
                return jobs

            for name_el in name_els:
                try:
                    job = self._extract_from_name_el(name_el)
                    if job:
                        jobs.append(job)
                except Exception:
                    continue
        except Exception as e:
            print(f"    Parse error: {e}", flush=True)

        return jobs

    def _extract_from_name_el(self, name_el) -> dict:
        """Extract job info starting from the .job-name element"""
        try:
            title = name_el.text.strip()
            href = name_el.attr("href") or ""
            if href and not href.startswith("http"):
                href = "https://www.zhipin.com" + href

            if not title or not href:
                return None

            # Walk up to find the card container (li tag)
            card = name_el
            for _ in range(6):
                card = card.parent()
                if card.tag == "li":
                    break

            # Extract other fields from the card
            salary = ""
            salary_el = card.ele(".job-salary", timeout=0.2)
            if salary_el:
                salary = normalize_salary_text(salary_el.text.strip())

            company = ""
            company_el = card.ele(".boss-name", timeout=0.2)
            if not company_el:
                company_el = card.ele(".company-name", timeout=0.2)
            if company_el:
                company = company_el.text.strip()

            location = ""
            loc_el = card.ele(".company-location", timeout=0.2)
            if loc_el:
                location = loc_el.text.strip()

            # Tags
            tags = []
            tag_list = card.ele(".tag-list", timeout=0.2)
            tag_lis = card.eles(".tag-list li", timeout=0.2) if tag_list else []
            if not tag_lis:
                # DrissionPage may not support chained selector, try another way
                if tag_list:
                    tag_lis = tag_list.eles("tag:li", timeout=0.2)
            for tl in tag_lis:
                tags.append(tl.text.strip())

            # Company scale info
            company_scale = ""
            try:
                scale_el = card.ele(".company-tag-list li", timeout=0.2)
                if not scale_el:
                    scale_el = card.ele(".scales", timeout=0.2)
                if not scale_el:
                    scale_els = card.eles(".company-tag-list li", timeout=0.2)
                    if scale_els:
                        scale_el = scale_els[-1]
                if scale_el:
                    company_scale = scale_el.text.strip()
            except Exception:
                pass

            return {
                "title": title,
                "salary": salary,
                "company": company,
                "url": href,
                "location": location,
                "tags": tags,
                "info": " ".join(tags) + " " + location,
                "company_scale": company_scale,
            }
        except:
            return None

    def _filter_job(self, job: dict) -> bool:
        for bc in self.blacklist_companies:
            if bc and bc in job.get("company", ""):
                return False

        title = job.get("title", "")
        for bk in self.blacklist_titles:
            if bk and bk.lower() in title.lower():
                return False

        title_l = compact_match_text(title)
        info_l = compact_match_text(job.get("info", ""))
        direction_text = f"{title_l} {info_l}"
        if not any(hint in direction_text for hint in self.direction_hints):
            print(f"    ⊘ 方向不匹配跳过: {job.get('company','')} {title}", flush=True)
            return False

        # 过滤无效URL
        url = job.get("url", "")
        if not url or "zhipin.com" not in url:
            return False

        # 薪资过滤：salary 形如 "15-25K" / "15-30K·13薪" / "面议"。
        # BOSS 会把数字渲染成私有字符，前面已 normalize 成普通数字。
        sal = job.get("salary", "") or ""
        salary_range = parse_salary_range_k(sal)
        company = job.get("company", "")
        is_priority = any(pc and pc in company for pc in self.priority_companies)

        if salary_range:
            job_min, job_max = salary_range
            job["salary_min_k"] = job_min
            job["salary_max_k"] = job_max
            if is_priority:
                # 大厂：只要薪资上限不低于 13K 即可，上限放宽到 priority_salary_max_k
                if job_max < self.salary_target_min_k:
                    print(f"    ⊘ 大厂薪资上限过低跳过: {company} {title} {sal}", flush=True)
                    return False
                if job_min > self.priority_salary_max_k:
                    print(f"    ⊘ 大厂薪资起步过高跳过: {company} {title} {sal}", flush=True)
                    return False
            else:
                if self.salary_max_min_k > 0 and job_max < self.salary_max_min_k:
                    print(f"    ⊘ 薪资上限不超过20K跳过: {company} {title} {sal}", flush=True)
                    return False
                if self.salary_min_k > 0 and job_min < self.salary_min_k:
                    print(f"    ⊘ 薪资低于{self.salary_min_k}K跳过: {company} {title} {sal}", flush=True)
                    return False
                if self.salary_target_min_k > 0 and self.salary_target_max_k > 0:
                    overlaps_target = job_max >= self.salary_target_min_k and job_min <= self.salary_target_max_k
                    if not overlaps_target:
                        print(
                            f"    ⊘ 薪资不覆盖{self.salary_target_min_k}-{self.salary_target_max_k}K跳过: "
                            f"{company} {title} {sal}",
                            flush=True,
                        )
                        return False
        elif self.salary_max_min_k > 0 or self.salary_min_k > 0:
            if not is_priority:
                print(f"    ⊘ 薪资无法确认跳过: {company} {title} {sal}", flush=True)
                return False

        return True

    def _next_page(self) -> bool:
        try:
            next_btn = self.page.ele("a.ui-icon-arrow-right", timeout=0.5)
            if not next_btn:
                all_a = self.page.eles(".options-pages a", timeout=0.5)
                for a in all_a:
                    if ">" in a.text or "下" in a.text:
                        next_btn = a
                        break

            if next_btn:
                cls = next_btn.attr("class") or ""
                if "disabled" in cls:
                    return False
                next_btn.click()
                random_delay(2, 4)
                return True
        except:
            pass
        return False
