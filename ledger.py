"""对话式记账（chat-based ledger）

用法（由 AI 助手在对话中调用，也支持命令行直跑）：
  python ledger.py add 支出 午饭 45 --cat 餐饮 --method 微信
  python ledger.py add 收入 工资 12000 --cat 收入
  python ledger.py list --day 2026-10-30 | --month 2026-10
  python ledger.py edit <id> --cat 餐饮 [--note x --amount 50 --ts ...]
  python ledger.py delete <id>
  python ledger.py report day|week|month [--month 2026-10]
  python ledger.py budget show | set --total 8000 [--cat 餐饮=2000 ...]
  python ledger.py backup [--keep 6]
  python ledger.py doctor

设计要点：
- 数据存 data/ledger.db（独立 SQLite，与求职数据隔离）
- 记账幂等靠 (ts, amount, note) 唯一索引：同秒同额同备注不会重复入库
- 金额统一为正数，方向看 direction；退款记负支出
- 预算按月：budgets 表，未设月份回退 default 档，再回退内置兜底（与 default 档一致）
"""
from __future__ import annotations

import argparse
import json
import sqlite3
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent
DATA_DIR = ROOT / "data"
DB_PATH = DATA_DIR / "ledger.db"

CATEGORIES = ["吃饭", "交通", "租房", "超市水果", "买东西", "娱乐", "医疗",
              "教育", "通讯", "旅行", "人情", "收入", "其他"]

SCHEMA = """
CREATE TABLE IF NOT EXISTS transactions (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  ts TEXT NOT NULL,                      -- ISO 时间，默认当前
  direction TEXT NOT NULL,               -- expense / income
  amount REAL NOT NULL,
  note TEXT NOT NULL,
  category TEXT NOT NULL DEFAULT '其他',
  method TEXT,                           -- 支付方式（可选）
  source TEXT NOT NULL DEFAULT 'chat',   -- chat / screenshot / import
  created_at TEXT NOT NULL,
  UNIQUE(ts, amount, note)
);
CREATE INDEX IF NOT EXISTS idx_txn_ts ON transactions(ts);

CREATE TABLE IF NOT EXISTS budgets (
  month TEXT NOT NULL,                   -- 'YYYY-MM' 或 'default'
  category TEXT NOT NULL DEFAULT '_total',
  amount REAL NOT NULL,
  UNIQUE(month, category)
);
"""


def _conn() -> sqlite3.Connection:
    DATA_DIR.mkdir(exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


# ---------- 记账 ----------

def add_txn(direction: str, amount: float, note: str, *,
            ts: str | None = None, category: str | None = None,
            method: str | None = None, source: str = "chat") -> dict:
    """记一笔。category 缺省时按关键词粗分。返回入库行（含 id）。"""
    direction = {"支出": "expense", "收入": "income",
                 "expense": "expense", "income": "income"}[direction]
    ts = ts or _now()
    category = category or _guess_category(note, direction)
    conn = _conn()
    try:
        cur = conn.execute(
            "INSERT INTO transactions (ts, direction, amount, note, category,"
            " method, source, created_at) VALUES (?,?,?,?,?,?,?,?)",
            (ts, direction, amount, note, category, method, source, _now()))
        conn.commit()
        row = conn.execute("SELECT * FROM transactions WHERE id=?",
                           (cur.lastrowid,)).fetchone()
        return dict(row)
    finally:
        conn.close()


def _guess_category(note: str, direction: str) -> str:
    if direction == "income":
        return "收入"
    rules = [
        ("吃饭", ["饭", "餐", "外卖", "咖啡", "奶茶", "肯德基", "麦当劳", "星巴克",
                "瑞幸", "美团", "饿了么", "面", "粉", "早餐", "午餐", "晚餐", "宵夜"]),
        ("交通", ["打车", "滴滴", "地铁", "公交", "加油", "停车", "高铁", "机票", "12306"]),
        ("买东西", ["京东", "淘宝", "拼多多", "衣服", "鞋", "化妆品", "电子产品"]),
        ("超市水果", ["山姆", "盒马", "超市", "水果", "菜", "生鲜"]),
        ("租房", ["房租", "物业", "水电", "燃气", "宽带", "电费", "水费"]),
        ("娱乐", ["电影", "游戏", "会员", "网易云", "腾讯视频", "爱奇艺", "Steam"]),
        ("医疗", ["医院", "药", "挂号", "体检"]),
        ("教育", ["课程", "培训", "书", "学费"]),
        ("通讯", ["话费", "流量", "移动", "联通", "电信"]),
        ("旅行", ["酒店", "民宿", "门票", "签证", "首尔", "韩国"]),
    ]
    for cat, kws in rules:
        if any(k in note for k in kws):
            return cat
    return "其他"


def delete_txn(txn_id: int) -> bool:
    conn = _conn()
    try:
        cur = conn.execute("DELETE FROM transactions WHERE id=?", (txn_id,))
        conn.commit()
        return cur.rowcount > 0
    finally:
        conn.close()


def edit_txn(txn_id: int, *, category: str | None = None,
             note: str | None = None, amount: float | None = None,
             ts: str | None = None) -> dict | None:
    """改一笔。只更新给出的字段；返回改后的行，id 不存在返回 None。"""
    conn = _conn()
    try:
        row = conn.execute("SELECT * FROM transactions WHERE id=?",
                           (txn_id,)).fetchone()
        if row is None:
            return None
        fields = {}
        if category is not None:
            fields["category"] = category
        if note is not None:
            fields["note"] = note
        if amount is not None:
            fields["amount"] = float(amount)
        if ts is not None:
            fields["ts"] = ts
        if not fields:
            return dict(row)
        sets = ", ".join(f"{k}=?" for k in fields)
        try:
            conn.execute(f"UPDATE transactions SET {sets} WHERE id=?",
                         (*fields.values(), txn_id))
            conn.commit()
        except sqlite3.IntegrityError as e:
            raise ValueError(f"修改后与现有流水冲突（ts+amount+note 需唯一）：{e}") from e
        return dict(conn.execute("SELECT * FROM transactions WHERE id=?",
                                 (txn_id,)).fetchone())
    finally:
        conn.close()


def backup_db(keep: int = 6) -> Path:
    """备份 ledger.db 到 data/backups/，保留最近 keep 份。返回备份文件路径。"""
    if not DB_PATH.exists():
        raise FileNotFoundError(f"找不到账本数据库：{DB_PATH}")
    bdir = DATA_DIR / "backups"
    bdir.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = bdir / f"ledger-{stamp}.db"
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(dest)
    try:
        src.backup(dst)  # SQLite 在线备份 API，避免拷贝到写入中间态
    finally:
        dst.close()
        src.close()
    baks = sorted(bdir.glob("ledger-*.db"))
    for old in baks[:-keep]:
        old.unlink()
    return dest


def list_txn(*, day: str | None = None, month: str | None = None,
             limit: int = 30) -> list[dict]:
    conn = _conn()
    try:
        if day:
            rows = conn.execute(
                "SELECT * FROM transactions WHERE substr(ts,1,10)=? ORDER BY ts",
                (day,)).fetchall()
        elif month:
            rows = conn.execute(
                "SELECT * FROM transactions WHERE substr(ts,1,7)=? ORDER BY ts",
                (month,)).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM transactions ORDER BY ts DESC LIMIT ?",
                (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


# ---------- 预算 ----------

# 预算兜底：DB budgets 表读不到时使用。
# 这里只放占位值——真实预算属于个人财务信息，不进版本库；
# 实际预算用 `ledger.py budget set --total X --cat 分类=金额` 写进 DB。
DEFAULT_BUDGET = {
    "monthly_total": 0.0,
    "categories": {},
}


def set_budget(month: str, category: str, amount: float) -> None:
    conn = _conn()
    try:
        conn.execute(
            "INSERT INTO budgets(month, category, amount) VALUES(?,?,?)"
            " ON CONFLICT(month, category) DO UPDATE SET amount=excluded.amount",
            (month, category, amount))
        conn.commit()
    finally:
        conn.close()


def get_budget(month: str) -> dict:
    """返回 {'_total': x, '<分类>': y}。优先级：当月 DB > default DB > 内置兜底。"""
    conn = _conn()
    try:
        rows = conn.execute("SELECT month, category, amount FROM budgets"
                            " WHERE month IN (?, 'default')", (month,)).fetchall()
    finally:
        conn.close()
    out = {"_total": float(DEFAULT_BUDGET["monthly_total"]),
           **{k: float(v) for k, v in DEFAULT_BUDGET["categories"].items()}}
    # DB 优先级：当月 > default > 内置兜底
    for r in sorted(rows, key=lambda x: 0 if x["month"] == month else 1):
        out[r["category"]] = float(r["amount"])
        if r["category"] == "_total":
            out["_total"] = float(r["amount"])
    return out


# ---------- 统计与报表 ----------

def _sum_by(rows: list[dict], key: str) -> dict:
    out: dict[str, float] = {}
    for r in rows:
        out[r[key]] = out.get(r[key], 0.0) + r["amount"]
    return out


def _month_days(m: str) -> int:
    y, mm = int(m[:4]), int(m[5:7])
    nxt = date(y + (mm == 12), (mm % 12) + 1, 1)
    return (nxt - date(y, mm, 1)).days


def month_stats(month: str) -> dict:
    conn = _conn()
    try:
        rows = [dict(r) for r in conn.execute(
            "SELECT * FROM transactions WHERE substr(ts,1,7)=?", (month,)).fetchall()]
    finally:
        conn.close()
    exp = [r for r in rows if r["direction"] == "expense" and r["amount"] > 0]
    ref = [r for r in rows if r["direction"] == "expense" and r["amount"] < 0]  # 退款
    inc = [r for r in rows if r["direction"] == "income"]
    return {
        "rows": rows,
        "expense": sum(r["amount"] for r in exp) - sum(-r["amount"] for r in ref),
        "income": sum(r["amount"] for r in inc),
        "by_cat": _sum_by(exp, "category"),
        "count": len(exp),
        "refund": sum(-r["amount"] for r in ref),
    }


def _fmt(n: float) -> str:
    return f"{n:,.2f}".rstrip("0").rstrip(".")


def _progress_bar(pct: float, width: int = 10) -> str:
    filled = max(0, min(width, round(pct * width)))
    return "█" * filled + "░" * (width - filled)


def report(kind: str, month: str | None = None) -> str:
    today = date.today()
    month = month or today.isoformat()[:7]
    st = month_stats(month)
    bud = get_budget(month)

    if kind == "day":
        day = today.isoformat()
        today_rows = [r for r in st["rows"] if r["ts"][:10] == day]
        t_exp = sum(r["amount"] for r in today_rows
                    if r["direction"] == "expense" and r["amount"] > 0)
        t_inc = sum(r["amount"] for r in today_rows if r["direction"] == "income")
        cats = _sum_by([r for r in today_rows if r["direction"] == "expense"
                        and r["amount"] > 0], "category")
        cat_str = " | ".join(f"{c} ¥{_fmt(v)}({sum(1 for r in today_rows if r['category']==c and r['direction']=='expense' and r['amount']>0)}笔)"
                             for c, v in sorted(cats.items(), key=lambda x: -x[1]))
        lines = [
            f"📒 记账日报 | {day}",
            f"今日支出 ¥{_fmt(t_exp)} · 收入 ¥{_fmt(t_inc)}",
        ]
        if cat_str:
            lines.append(f"  {cat_str}")
        biggest = max((r for r in today_rows if r["direction"] == "expense"
                       and r["amount"] > 0), key=lambda r: r["amount"], default=None)
        if biggest:
            lines.append(f"最大一笔：¥{_fmt(biggest['amount'])} {biggest['note']}")
        m_exp, m_total = st["expense"], bud["_total"]
        if m_total > 0:
            pct, used = m_exp / m_total, True
            day_prog = today.day / _month_days(month)
            status = ("🔴 已超支" if pct >= 1 else
                      "🟠 消费偏快" if pct - day_prog > 0.15 else "🟢 正常")
            forecast = m_exp / today.day * _month_days(month) if today.day else 0
            lines += ["──────",
                      f"本月累计 ¥{_fmt(m_exp)} / 预算 ¥{_fmt(m_total)}"
                      f"（{pct:.0%}，时间进度 {day_prog:.0%}）{status}",
                      f"月末预测：¥{_fmt(forecast)}"]
        return "\n".join(lines)

    if kind == "week":
        end = today
        start = end - timedelta(days=6)
        wk = [r for r in st["rows"]
              if start.isoformat() <= r["ts"][:10] <= end.isoformat()]
        w_exp = sum(r["amount"] for r in wk
                    if r["direction"] == "expense" and r["amount"] > 0)
        w_inc = sum(r["amount"] for r in wk if r["direction"] == "income")
        cats = _sum_by([r for r in wk if r["direction"] == "expense"
                        and r["amount"] > 0], "category")
        top = " | ".join(f"{c} ¥{_fmt(v)}" for c, v in
                         sorted(cats.items(), key=lambda x: -x[1])[:3])
        prev = month_stats((end - timedelta(days=13)).isoformat()[:7])
        p_rows = [r for r in prev["rows"]
                  if (end - timedelta(days=13)).isoformat() <= r["ts"][:10] < start.isoformat()]
        p_exp = sum(r["amount"] for r in p_rows
                    if r["direction"] == "expense" and r["amount"] > 0)
        mom = f"（环比 {(w_exp-p_exp)/p_exp:+.0%}）" if p_exp else ""
        lines = [f"📒 记账周报 | {start.isoformat()}–{end.isoformat()}",
                 f"本周支出 ¥{_fmt(w_exp)}{mom} · 收入 ¥{_fmt(w_inc)}"]
        if top:
            lines.append(f"分类 Top3：{top}")
        m_exp, m_total = st["expense"], bud["_total"]
        if m_total > 0:
            pct = m_exp / m_total
            lines.append("──────")
            lines.append(f"月度进度：¥{_fmt(m_exp)}/¥{_fmt(m_total)}（{pct:.0%}）"
                         + ("🔴 已超支" if pct >= 1 else "🟢 进行中"))
            for c, v in sorted(cats.items(), key=lambda x: -x[1])[:3]:
                if c in bud and bud[c]:
                    lines.append(f"{c}分项：¥{_fmt(v)}/¥{_fmt(bud[c])}"
                                 f"（{v/bud[c]:.0%}）"
                                 + ("🟠 接近上限" if v / bud[c] >= 0.8 else ""))
        return "\n".join(lines)

    if kind == "month":
        m_total = bud["_total"]
        if m_total > 0:
            budget_line = (f"总支出 ¥{_fmt(st['expense'])} / 预算 ¥{_fmt(m_total)}"
                            + (f" ✅ 结余 ¥{_fmt(m_total - st['expense'])}"
                               if st["expense"] <= m_total else f" 🔴 超支 ¥{_fmt(st['expense'] - m_total)}"))
        else:
            # 没设预算时只报支出，不编造预算数字
            budget_line = f"总支出 ¥{_fmt(st['expense'])} / 未设置预算"
        lines = [f"📒 记账月报 | {month}", budget_line]
        if st["refund"]:
            lines.append(f"本月退款冲抵：¥{_fmt(st['refund'])}")
        if st["income"]:
            lines.append(f"本月收入：¥{_fmt(st['income'])}")
        parts = []
        for c, v in sorted(st["by_cat"].items(), key=lambda x: -x[1]):
            s = f"{c} ¥{_fmt(v)}"
            if c in bud and bud[c]:
                s += f"（{v/bud[c]:.0%}）"
            parts.append(s)
        if parts:
            lines.append("分类：" + " · ".join(parts))
        if st["count"]:
            biggest = max((r for r in st["rows"]
                           if r["direction"] == "expense" and r["amount"] > 0),
                          key=lambda r: r["amount"], default=None)
            lines.append(f"笔数 {st['count']} · 单笔均值 ¥{_fmt(st['expense']/st['count'])}"
                         + (f" · 最大单笔 ¥{_fmt(biggest['amount'])}（{biggest['note']}）" if biggest else ""))
        return "\n".join(lines)

    raise ValueError(f"未知报表类型: {kind}")


def budget_alerts() -> list[str]:
    """预算告警（80%/100%），按 (month, category) 去重由调用方负责。"""
    month = date.today().isoformat()[:7]
    st = month_stats(month)
    bud = get_budget(month)
    alerts = []
    for cat, used in st["by_cat"].items():
        limit = bud.get(cat)
        if limit and used / limit >= 1:
            alerts.append(f"🔴 {cat}预算已超：¥{_fmt(used)}/¥{_fmt(limit)}")
        elif limit and used / limit >= 0.8:
            alerts.append(f"🟠 {cat}预算已用 {used/limit:.0%}：¥{_fmt(used)}/¥{_fmt(limit)}")
    total, limit = st["expense"], bud["_total"]
    if limit and total / limit >= 1:
        alerts.append(f"🔴 本月总预算已超：¥{_fmt(total)}/¥{_fmt(limit)}")
    elif limit and total / limit >= 0.8:
        alerts.append(f"🟠 本月总预算已用 {total/limit:.0%}：¥{_fmt(total)}/¥{_fmt(limit)}")
    return alerts


# ---------- CLI ----------

def main(argv: list[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="对话式记账")
    sub = p.add_subparsers(dest="cmd", required=True)

    a = sub.add_parser("add")
    a.add_argument("direction", choices=["支出", "收入", "expense", "income"])
    a.add_argument("note")
    a.add_argument("amount", type=float)
    a.add_argument("--cat", default=None)
    a.add_argument("--method", default=None)
    a.add_argument("--ts", default=None)

    l = sub.add_parser("list")
    l.add_argument("--day"); l.add_argument("--month"); l.add_argument("--limit", type=int, default=30)

    d = sub.add_parser("delete"); d.add_argument("id", type=int)

    e = sub.add_parser("edit")
    e.add_argument("id", type=int)
    e.add_argument("--cat", default=None)
    e.add_argument("--note", default=None)
    e.add_argument("--amount", type=float, default=None)
    e.add_argument("--ts", default=None)

    b = sub.add_parser("backup")
    b.add_argument("--keep", type=int, default=6, help="保留最近几份备份")

    r = sub.add_parser("report")
    r.add_argument("kind", choices=["day", "week", "month"])
    r.add_argument("--month", default=None)

    b = sub.add_parser("budget")
    b.add_argument("action", choices=["show", "set"])
    b.add_argument("--total", type=float)
    b.add_argument("--cat", action="append", default=[],
                   help="分类=金额，如 --cat 餐饮=2000")
    b.add_argument("--month", default="default")

    sub.add_parser("doctor")

    args = p.parse_args(argv)

    if args.cmd == "add":
        row = add_txn(args.direction, args.amount, args.note,
                      ts=args.ts, category=args.cat, method=args.method)
        print(f"✅ 已记：{'支出' if row['direction']=='expense' else '收入'}"
              f" ¥{_fmt(row['amount'])} {row['note']} [{row['category']}] (id={row['id']})")
        alerts = budget_alerts()
        for a_ in alerts:
            print(f"⚠ {a_}")
    elif args.cmd == "list":
        for row in list_txn(day=args.day, month=args.month, limit=args.limit):
            sign = "+" if row["direction"] == "income" else "-"
            print(f"{row['id']:>4} {row['ts'][:16]} {sign}¥{_fmt(row['amount']):>10}"
                  f" [{row['category']}] {row['note']}")
    elif args.cmd == "delete":
        print("✅ 已删除" if delete_txn(args.id) else "❌ 未找到该 id")
    elif args.cmd == "edit":
        try:
            row = edit_txn(args.id, category=args.cat, note=args.note,
                           amount=args.amount, ts=args.ts)
        except ValueError as err:
            print(f"❌ {err}")
            return 1
        if row is None:
            print("❌ 未找到该 id")
            return 1
        sign = "+" if row["direction"] == "income" else "-"
        print(f"✅ 已修改 id={row['id']}：{row['ts'][:16]} {sign}¥{_fmt(row['amount'])}"
              f" [{row['category']}] {row['note']}")
    elif args.cmd == "backup":
        dest = backup_db(keep=args.keep)
        n = len(list((DATA_DIR / "backups").glob("ledger-*.db")))
        print(f"✅ 已备份到 {dest}（当前保留 {n} 份）")
    elif args.cmd == "report":
        print(report(args.kind, args.month))
    elif args.cmd == "budget":
        if args.action == "show":
            bud = get_budget(date.today().isoformat()[:7])
            for k, v in bud.items():
                if not k.startswith("_"):
                    print(f"  {k}: ¥{_fmt(v)}")
            print(f"  月总预算: ¥{_fmt(bud['_total'])}")
        else:
            if args.total:
                set_budget(args.month, "_total", args.total)
            for c in args.cat:
                name, _, amt = c.partition("=")
                set_budget(args.month, name.strip(), float(amt))
            print("✅ 预算已更新")
    elif args.cmd == "doctor":
        conn = _conn()
        n = conn.execute("SELECT COUNT(*) c FROM transactions").fetchone()["c"]
        conn.close()
        bud = get_budget("default")
        print(f"✅ ledger.db 正常，共 {n} 笔流水；月总预算 ¥{_fmt(bud['_total'])}（default 档）")
    return 0


if __name__ == "__main__":
    sys.exit(main())
