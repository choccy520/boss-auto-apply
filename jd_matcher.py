from __future__ import annotations

"""
JD-简历匹配打分器

策略：
1. 硬过滤（立即pass=0，不投）：
   - title/JD 含明显不匹配词
   - JD要求年限明显高于当前经验
   - 岗位地点明确在外地（非深圳/远程）
2. 关键词加权打分（满分100）：
   - 岗位方向匹配（项目经理/产品经理/NPI等）：+18
   - 技能匹配（项目管理/Scrum/NPI/数据分析等）：+10
   - 业务领域（金融/跨境/数字化）：+10
   - 加分项（需求评审/敏捷/跨团队等）：+5
   - 减分项（纯手工/短期/外包）：-15
3. 返回 (score, reasons) 方便日志+调试

不走LLM，纯规则。
"""

import json
import re
import unicodedata
from typing import Tuple, List, Dict

from candidate_profile import load_resume


# === 核心技能（命中+8分） ===
CORE_TECH = [
    r"保洁", r"收纳", r"洗衣", r"做饭", r"家务", r"家政", r"住家", r"做饭",
    r"照顾老人", r"陪护", r"养老", r"照护", r"康复理疗", r"助浴", r"护理员",
    r"看家", r"管家", r"涉外", r"高端家政",
    r"理货", r"出入库", r"盘点", r"分拣", r"码放", r"上架",
    r"仓管", r"仓库管理", r"台账",
    r"选品", r"验货", r"跟单", r"开票", r"对账",
    r"质检", r"检验", r"巡检", r"首件",
    r"健康证", r"上岗证", r"护理证",
    r"excel", r"wps", r"办公软件",
]

# === 业务领域匹配（命中+10分） ===
DOMAIN_MATCH = [
    r"家政", r"保姆", r"住家", r"保洁", r"管家", r"母婴",
    r"养老", r"康养", r"护理", r"陪护",
    r"仓储", r"仓库", r"物流", r"商贸", r"批发", r"零售",
    r"超市", r"商超", r"百货", r"日用品", r"家居",
]

# === 强偏好（命中+18分） ===
PREFERRED_PM_SENIOR = [
    r"(住家|白班|钟点).{0,10}(保姆|保洁|阿姨|管家)",
    r"(组装|包装|质检|理货).{0,10}(工|员)",
    r"(仓库|仓储).{0,10}(理货|文员|管理|跟单)",
    r"经验不限", r"长白班", r"包吃包住", r"可住家",
]

# === 加分项（命中+5分） ===
BONUS = [
    r"包吃", r"包住", r"五险", r"社保", r"稳定", r"长期",
    r"双休", r"月休", r"带薪假", r"节日福利",
    r"干净利索", r"有条理", r"细心", r"责任心", r"吃苦耐劳",
    r"急招", r"急聘", r"紧急招聘", r"urgent", r"immediate",
]

# === 减分项（命中-15分） ===
PENALTY = [
    r"夜班", r"两班倒", r"三班倒", r"重体力", r"搬运工",
    r"中介费", r"培训费", r"押金",
    r"学徒", r"小时工", r"日结",
    r"焊工", r"电工", r"叉车", r"司机", r"厨师",
]

# === 产品经理仅投初级：无初级标记且JD年限>2则跳过 ===
_PM_JUNIOR_MARKERS = [r"初级", r"助理", r"专员", r"junior", r"entry", r"培训生"]

# === 硬过滤：岗位类型不匹配 ===
HARD_EXCLUDE_TITLE = [
    r"焊工", r"电工", r"叉车", r"司机", r"厨师", r"美容师",
    r"月嫂", r"育儿嫂", r"催乳", r"产后康复",
    r"保安", r"快递", r"外卖", r"骑手",
    r"程序员", r"开发工程师", r"算法", r"会计", r"出纳",
    r"销售经理", r"电销", r"保险",
    r"夜班", r"搬运工", r"学徒",
]

# === 年限过滤 ===
YEARS_REGEX = re.compile(r"(\d+)\s*年(?!薪|龄)|经验\s*(\d+)\s*年|(\d+)\s*-\s*\d+\s*年")
MY_YEARS = 10
MAX_EXTRA_YEARS = 30  # 蓝领岗位一般不限年限，不因年限拦截

# === 年龄过滤 ===
# 候选人年龄属于个人信息，只从本地画像文件读取（.env.local.ps1 / 环境变量），
# 不写死在代码里；未配置时不启用年龄硬过滤。
def _candidate_age() -> int:
    try:
        return int(str(load_resume().get("age") or "").strip() or 0)
    except (TypeError, ValueError):
        return 0


MY_AGE = _candidate_age()


def _extract_age_upper(text: str) -> int:
    """从岗位描述中提取年龄上限。找不到明确上限返回 0。
    只提取明确的年龄上限（如“18-45岁”“45岁以下”），
    避免把“50岁以上”等误判为上限。
    """
    if not text:
        return 0
    # 1) 明确“X岁以下/X岁以内/X周岁以内”
    m = re.search(r"(\d{2})\s*(?:周岁)?\s*岁?\s*(?:以下|以内)", text)
    if m:
        return int(m.group(1))
    # 2) “年龄限X岁”“年龄X岁”
    m = re.search(r"年龄(?:限|要求)?\s*(\d{2})\s*岁", text)
    if m:
        return int(m.group(1))
    # 3) “X-Y岁”区间，取上限Y（Y必须是2位数字且>=X）
    m = re.search(r"(\d{2})\s*-\s*(\d{2})\s*岁", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if hi > lo:
            return hi
    # 4) “18-45周岁”等变体
    m = re.search(r"(\d{2})\s*[-~至]\s*(\d{2})\s*周岁", text)
    if m:
        lo, hi = int(m.group(1)), int(m.group(2))
        if hi > lo:
            return hi
    return 0


def _lower(text: str) -> str:
    return (text or "").lower()


def _compact(text: str) -> str:
    normalized = unicodedata.normalize("NFKC", str(text or "")).lower()
    return re.sub(r"[\s/、,，|（）()_\-]+", "", normalized)


def _hit_count(text: str, patterns: List[str]) -> Tuple[int, List[str]]:
    hits = []
    for p in patterns:
        if re.search(p, text, re.IGNORECASE):
            hits.append(p.replace("\\s*", "").replace("\\b", ""))
    return len(hits), hits


def _profile_list(profile: Dict | None, key: str) -> List[str]:
    if not profile:
        return []
    value = profile.get(key)
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except Exception:
            value = [value]
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _literal_patterns(items: List[str]) -> List[str]:
    return [re.escape(item.lower()) for item in items if item]


def _compact_patterns(items: List[str]) -> List[str]:
    return [re.escape(_compact(item)) for item in items if _compact(item)]


def _contains_any(text: str, patterns: List[str]) -> bool:
    return any(re.search(pat, text, re.IGNORECASE) for pat in patterns)


def _profile_years(profile: Dict | None) -> int:
    if not profile:
        return MY_YEARS
    try:
        years = float(profile.get("years_experience") or 0)
    except (TypeError, ValueError):
        years = 0
    return int(years) if years > 0 else MY_YEARS


def _profile_title_hint_patterns(profile: Dict | None) -> List[str]:
    titles = _profile_list(profile, "target_titles")
    if not titles:
        return [r"项目", r"产品", r"scrum", r"npi", r"交付", r"商业分析"]
    hints: List[str] = []
    for title in titles:
        normalized = title.strip().lower()
        hints.append(re.escape(normalized))
        for token in re.split(r"[\s/、,，|]+", normalized):
            token = token.strip()
            if len(token) >= 2:
                hints.append(re.escape(token))
        if "管家" in title:
            hints.extend([r"管家", r"家政", r"保姆", r"阿姨", r"家务", r"住家"])
        if "陪护" in title or "照护" in title or "护理" in title:
            hints.extend([r"陪护", r"照护", r"护理", r"养老", r"照顾", r"护工", r"阿姨"])
        if "保姆" in title or "阿姨" in title:
            hints.extend([r"保姆", r"阿姨", r"家政", r"家务", r"住家", r"管家", r"保洁"])
        if "仓管" in title or "仓库" in title:
            hints.extend([r"仓管", r"仓库", r"仓储", r"库管", r"理货", r"跟单"])
        if "普工" in title or "厂普" in title:
            hints.extend([r"普工", r"厂", r"车间", r"长白班", r"操作工", r"女工", r"包吃住"])
        if "项目" in title:
            hints.extend([r"项目", r"pm\b", r"项目管理", r"初级", r"助理", r"专员", r"协调"])
        if "产品" in title:
            hints.extend([r"产品", r"pm\b", r"产品规划"])
        if "scrum" in normalized:
            hints.extend([r"scrum", r"敏捷"])
        if "npi" in normalized:
            hints.extend([r"npi", r"导入", r"试产"])
    return list(dict.fromkeys(hints))


def _extract_required_years(jd_text: str) -> int:
    if not jd_text:
        return 0
    m = YEARS_REGEX.search(jd_text)
    if not m:
        return 0
    for g in m.groups():
        if g:
            try:
                return int(g)
            except ValueError:
                continue
    return 0


def score_job(job: Dict, profile: Dict | None = None) -> Tuple[int, List[str], bool]:
    title = _lower(job.get("title", ""))
    jd = _lower(job.get("jd", ""))
    combined = f"{title}\n{jd}"
    compact_title = _compact(title)
    compact_combined = _compact(combined)
    reasons: List[str] = []
    profile_titles = _profile_list(profile, "target_titles")
    profile_skills = _profile_list(profile, "skills")
    profile_years = _profile_years(profile)
    profile_blob = " ".join(profile_titles + profile_skills).lower()
    skill_patterns = _compact_patterns(profile_skills)
    profile_skill_hit = _contains_any(compact_combined, skill_patterns) if skill_patterns else False
    title_exact_patterns = _compact_patterns(profile_titles)
    profile_title_hit = _contains_any(compact_title, title_exact_patterns) if title_exact_patterns else False

    # === 硬过滤：title含排除词 ===
    for pat in HARD_EXCLUDE_TITLE:
        if re.search(pat, title):
            return 0, [f"HARD_SKIP: title命中排除词 {pat}"], True

    # === title必须包含画像方向关键词 ===
    title_hints = _profile_title_hint_patterns(profile)
    if title and not any(re.search(pat, title, re.IGNORECASE) for pat in title_hints):
        label = " / ".join(profile_titles[:3]) if profile_titles else "项目经理/产品经理方向"
        return 0, [f"HARD_SKIP: title不含画像岗位方向词({label})"], True

    # === 未命中任何画像技能或岗位方向 ===
    if profile_titles or profile_skills:
        if not profile_skill_hit and not profile_title_hit:
            return 0, ["HARD_SKIP: 未命中画像技能或精确岗位方向"], True

    # === 硬过滤：年限要求过高 ===
    req_years = _extract_required_years(jd)
    if req_years and req_years > profile_years + MAX_EXTRA_YEARS:
        return 0, [f"HARD_SKIP: JD要求{req_years}年，超过画像{profile_years}+{MAX_EXTRA_YEARS}年上限"], True

    # === 硬过滤：年龄上限低于候选人 ===
    age_upper = _extract_age_upper(f"{title}\n{jd}")
    if age_upper and age_upper < MY_AGE:
        return 0, [f"HARD_SKIP: 岗位年龄上限{age_upper}岁，低于候选人{MY_AGE}岁"], True

    # === 产品经理仅投初级 ===
    # === 蓝领/家政岗：产品经理专项过滤不适用，直接跳过该逻辑 ===

    # === 优先投递低年限岗位 ===
    # 要求1-3年的加分，要求越低加分越高
    years_bonus = 0
    if req_years and req_years <= 1:
        years_bonus = 20
    elif req_years and req_years <= 2:
        years_bonus = 15
    elif req_years and req_years <= 3:
        years_bonus = 10
    elif req_years and req_years >= 6:
        years_bonus = -10  # 高年限降权

    # === 评分 ===
    if not jd:
        reasons.append("JD正文为空，给中性分65")
        score = 65
    else:
        score = 40

    if profile_titles:
        title_n, title_hits = _hit_count(combined, title_exact_patterns)
        score += title_n * 18
        if title_n:
            reasons.append(f"画像岗位方向+{title_n*18}({','.join(title_hits[:4])})")

    if profile_skills:
        skill_n, skill_hits = _hit_count(combined, skill_patterns)
        score += skill_n * 10
        if skill_n:
            reasons.append(f"画像技能+{skill_n*10}({','.join(skill_hits[:6])})")

    core_n, core_hits = _hit_count(combined, CORE_TECH)
    score += core_n * 8
    if core_n:
        reasons.append(f"核心技能+{core_n*8}({','.join(core_hits[:5])})")

    preferred_n, preferred_hits = _hit_count(combined, PREFERRED_PM_SENIOR)
    score += preferred_n * 18
    if preferred_n:
        reasons.append(f"项目/产品管理强匹配+{preferred_n*18}({','.join(preferred_hits[:2])})")

    domain_n, domain_hits = _hit_count(combined, DOMAIN_MATCH)
    score += domain_n * 10
    if domain_n:
        reasons.append(f"业务领域+{domain_n*10}({','.join(domain_hits[:5])})")

    bonus_n, bonus_hits = _hit_count(combined, BONUS)
    score += bonus_n * 5
    if bonus_n:
        reasons.append(f"加分项+{bonus_n*5}({','.join(bonus_hits[:3])})")

    penalty_n, penalty_hits = _hit_count(combined, PENALTY)
    score -= penalty_n * 15
    if penalty_n:
        reasons.append(f"减分项-{penalty_n*15}({','.join(penalty_hits[:3])})")

    # === 年限偏好（蓝领岗不敏感，仅保留基础逻辑） ===
    if years_bonus:
        score += years_bonus

    # === 公司规模加分（蓝领岗：小型家庭/门店反而更合适，弱化规模权重） ===
    company_info = _lower(job.get("info", "") + " " + job.get("company_scale", ""))

    # clamp 0-100
    score = max(0, min(100, score))
    return score, reasons, False


def should_apply(job: Dict, min_score: int = 50) -> Tuple[bool, int, str]:
    score, reasons, hard_skip = score_job(job, job.get("profile"))
    reason_str = " | ".join(reasons) if reasons else "无关键词命中"
    if hard_skip:
        return False, score, reason_str
    if score < min_score:
        return False, score, f"score={score}<{min_score} | {reason_str}"
    return True, score, f"score={score} | {reason_str}"


# === 自测 ===
if __name__ == "__main__":
    test_jobs = [
        {"title": "项目经理", "jd": "负责项目管理，跨团队协调，3年以上经验，金融行业优先"},
        {"title": "硬件项目经理", "jd": "NPI导入，试产到量产全流程，BOM管理，供应商协调"},
        {"title": "软件项目经理", "jd": "敏捷开发，Scrum，需求分析，产品迭代"},
        {"title": "Web前端工程师", "jd": "Vue React 前端开发"},
        {"title": "产品经理", "jd": "产品规划，用户调研，竞品分析，数据分析"},
        {"title": "高级项目经理", "jd": "10年以上经验，大型项目管理体系建设"},
        {"title": "Scrum Master", "jd": "敏捷教练，迭代管理，跨团队协调"},
        {"title": "商业分析师", "jd": "商业分析，数据驱动，需求分析"},
    ]
    for j in test_jobs:
        go, s, r = should_apply(j)
        print(f"[{'投' if go else '跳'}] {s:3d} {j['title'][:20]:20s} | {r}")
