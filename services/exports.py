"""Real exports built from the rows the UI is currently showing (no placeholder data)."""
from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Mapping, Sequence

RECRUITER_COLUMNS = ["Name", "Email", "Company", "Phone", "Status", "Source", "Source URL", "Has outreach"]


def _cell(value) -> str:
    text = "" if value is None else str(value)
    # Neutralise spreadsheet formula injection in exported text
    return "'" + text if text[:1] in ("=", "+", "-", "@") and not text.lstrip("+-").replace(".", "", 1).isdigit() else text


def rows_to_csv(rows: Sequence[Mapping], columns: Iterable[str] | None = None) -> bytes:
    """UTF-8 (with BOM for Excel) CSV of the given rows. Empty input yields a header-only file."""
    cols = list(columns) if columns else (list(rows[0].keys()) if rows else [])
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(cols)
    for row in rows:
        writer.writerow([_cell(row.get(c, "")) for c in cols])
    return ("\ufeff" + buf.getvalue()).encode("utf-8")


def sheets_to_xlsx(sheets: Mapping[str, Sequence[Mapping]]) -> bytes:
    """Excel workbook with one worksheet per named table. Sheet names are sanitised to Excel's rules."""
    from openpyxl import Workbook
    from openpyxl.styles import Font
    wb = Workbook()
    wb.remove(wb.active)
    used: set[str] = set()
    for name, rows in sheets.items():
        title = "".join(ch for ch in name if ch not in '[]:*?/\\')[:31] or "Sheet"
        base, n = title, 2
        while title.lower() in used:
            title = f"{base[:28]}_{n}"
            n += 1
        used.add(title.lower())
        ws = wb.create_sheet(title)
        cols = list(rows[0].keys()) if rows else ["(no data for current filters)"]
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True)
        for row in rows:
            ws.append([_cell(row.get(c, "")) if not isinstance(row.get(c), (int, float)) else row.get(c) for c in cols])
        for idx, col in enumerate(cols, start=1):
            width = max([len(str(col))] + [len(str(r.get(col, ""))) for r in rows[:200]]) + 2
            ws.column_dimensions[ws.cell(row=1, column=idx).column_letter].width = min(width, 60)
    if not wb.sheetnames:
        wb.create_sheet("Empty")
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
