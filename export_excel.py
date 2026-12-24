"""Export daily applied jobs to Excel for Vera."""
from __future__ import annotations

import csv
from datetime import date, datetime
from pathlib import Path
from openpyxl import Workbook
from openpyxl.styles import Font, Alignment, Border, Side, PatternFill
from openpyxl.utils import get_column_letter


EXPORT_DIR = Path(__file__).parent / "Vera 投递公司汇总"


def _style_header(ws, col_count: int):
    header_font = Font(bold=True, size=11, color="FFFFFF")
    header_fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )
    for col in range(1, col_count + 1):
        cell = ws.cell(row=1, column=col)
        cell.font = header_font
        cell.fill = header_fill
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = thin_border


def _style_data(ws, row_count: int, col_count: int):
    thin_border = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin"),
    )
    success_fill = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid")
    skipped_fill = PatternFill(start_color="FFF2CC", end_color="FFF2CC", fill_type="solid")
    failed_fill = PatternFill(start_color="FCE4EC", end_color="FCE4EC", fill_type="solid")

    for row in range(2, row_count + 1):
        status_cell = ws.cell(row=row, column=6)
        status_val = status_cell.value or ""
        if status_val == "success":
            fill = success_fill
        elif status_val == "skipped":
            fill = skipped_fill
        elif status_val == "failed":
            fill = failed_fill
        else:
            fill = None
        for col in range(1, col_count + 1):
            cell = ws.cell(row=row, column=col)
            cell.border = thin_border
            cell.alignment = Alignment(vertical="center", wrap_text=True)
            if fill:
                cell.fill = fill


def _auto_width(ws, col_count: int):
    for col in range(1, col_count + 1):
        max_len = 0
        for row in ws.iter_rows(min_col=col, max_col=col, values_only=False):
            for cell in row:
                val = str(cell.value or "")
                max_len = max(max_len, min(len(val), 50))
        ws.column_dimensions[get_column_letter(col)].width = max(max_len + 4, 12)


def export_daily(target_date: str | None = None) -> Path | None:
    """Export one day's log to Excel. target_date = 'YYYY-MM-DD', defaults to today."""
    csv_path = Path(__file__).parent / "data" / "jobs_log.csv"
    if not csv_path.exists():
        return None

    target = target_date or date.today().strftime("%Y-%m-%d")

    rows: list[list[str]] = []
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)
        for row in reader:
            if not row or not row[0].startswith(target):
                continue
            rows.append(row)

    if not rows:
        return None

    EXPORT_DIR.mkdir(parents=True, exist_ok=True)
    out_path = EXPORT_DIR / f"投递记录_{target}.xlsx"

    wb = Workbook()
    ws = wb.active
    ws.title = f"{target} 投递"

    headers = ["序号", "时间", "公司", "职位", "薪资", "状态", "备注", "链接"]
    ws.append(headers)

    for idx, row in enumerate(rows, 1):
        time_val = row[0] if len(row) > 0 else ""
        company = row[1] if len(row) > 1 else ""
        title = row[2] if len(row) > 2 else ""
        salary = row[3] if len(row) > 3 else ""
        status = row[5] if len(row) > 5 else ""
        note = row[6] if len(row) > 6 else ""
        url = row[4] if len(row) > 4 else ""
        ws.append([idx, time_val, company, title, salary, status, note, url])

    row_count = len(rows) + 1
    col_count = len(headers)
    _style_header(ws, col_count)
    _style_data(ws, row_count, col_count)
    _auto_width(ws, col_count)

    # Summary row
    summary_row = row_count + 2
    success_count = sum(1 for r in rows if len(r) > 5 and r[5] == "success")
    skipped_count = sum(1 for r in rows if len(r) > 5 and r[5] == "skipped")
    failed_count = sum(1 for r in rows if len(r) > 5 and r[5] == "failed")
    ws.cell(row=summary_row, column=1, value="汇总")
    ws.cell(row=summary_row, column=1).font = Font(bold=True)
    ws.cell(row=summary_row, column=2, value=f"总浏览 {len(rows)} | 已投 {success_count} | 跳过 {skipped_count} | 失败 {failed_count}")
    ws.merge_cells(start_row=summary_row, start_column=2, end_row=summary_row, end_column=col_count)

    wb.save(out_path)
    return out_path


def export_all_days() -> list[Path]:
    """Export all distinct dates in the CSV."""
    csv_path = Path(__file__).parent / "data" / "jobs_log.csv"
    if not csv_path.exists():
        return []

    dates: set[str] = set()
    with open(csv_path, "r", encoding="utf-8") as f:
        reader = csv.reader(f)
        next(reader, None)
        for row in reader:
            if row and row[0]:
                dates.add(row[0][:10])

    results = []
    for d in sorted(dates):
        p = export_daily(d)
        if p:
            results.append(p)
    return results


if __name__ == "__main__":
    import sys
    if len(sys.argv) > 1 and sys.argv[1] == "--all":
        files = export_all_days()
        for f in files:
            print(f"  {f}")
    else:
        target = sys.argv[1] if len(sys.argv) > 1 else None
        p = export_daily(target)
        if p:
            print(f"已导出: {p}")
        else:
            print("无数据可导出")
