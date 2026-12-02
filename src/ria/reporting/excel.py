"""Excel workbook: presentation tables, the full cost ledger, provision detail
tables and the assumptions register, one sheet each.

Each presentation-table sheet is self-contained like its Word counterpart: the
title in row 1, the table from row 3 (bold header with a rule below, numbers
stored as numbers with the table's display format), and the note below."""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from ..model import Results
from openpyxl.styles import Alignment, Border, Font, Side

from .metadata import stamp_openpyxl
from .tables import MONEY_M, ReportTable
from .word import table_note

TITLE_ROW, HEADER_ROW = 1, 3   # 1-based rows on each table sheet

# Word-style format strings -> Excel number formats (values keep full precision).
EXCEL_FORMATS = {"{:,.1f}": "#,##0.0", "${:,.2f}": "$#,##0.00", "${:,.0f}": "$#,##0", "{:,.0f}": "#,##0",
                 "{:.1%}": "0.0%", "{:,.2f}": "#,##0.00", "${:,.3f}": "$#,##0.000", "{:.3f}": "0.000",
                 "{:.2f}": "0.00", "{:.4f}": "0.0000"}


def _excel_format(spec: str | None) -> str | None:
    return EXCEL_FORMATS.get(spec or "")


def _format_sheet(ws, t: ReportTable, number: int) -> None:
    """Title, header rule, display rounding, bold total rows and the note."""
    first = HEADER_ROW + 1
    ws.cell(row=TITLE_ROW, column=1, value=f"Table {number}. {t.title}").font = Font(bold=True)
    rule = Side(style="thin")
    for j in range(1, len(t.data.columns) + 1):
        c = ws.cell(row=HEADER_ROW, column=j)
        c.font = Font(bold=True)
        c.border = Border(top=rule, bottom=rule)
        c.alignment = Alignment(wrap_text=True, vertical="bottom",
                                horizontal="left" if j == 1 or t.data.iloc[:, j - 1].dtype == object else "right")
    for j, col in enumerate(t.data.columns, start=1):
        col_fmt = t.formats.get(col)
        if col_fmt is None and t.data[col].dtype != object:
            col_fmt = MONEY_M
        for i in range(len(t.data)):
            cell = ws.cell(row=first + i, column=j)
            fmt = _excel_format(t.row_formats.get(i) if t.data[col].dtype != object else None) or _excel_format(col_fmt)
            if fmt:
                cell.number_format = fmt
            if i in t.total_rows:
                cell.font = Font(bold=True)
                cell.border = Border(top=rule)
    last = first + len(t.data) - 1
    for j in range(1, len(t.data.columns) + 1):
        c = ws.cell(row=last, column=j)
        c.border = Border(top=c.border.top, bottom=rule)
    text = table_note(t)
    if text:
        ws.cell(row=last + 2, column=1, value=f"Note: {text}").alignment = Alignment(wrap_text=False)


def _sheet_name(name: str, used: set[str]) -> str:
    base = name.replace("/", "-")[:31]
    out, i = base, 2
    while out in used:
        out = f"{base[:28]}_{i}"
        i += 1
    used.add(out)
    return out


def write_excel(results: Results, tables: list[ReportTable], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    used: set[str] = set()
    with pd.ExcelWriter(path, engine="openpyxl") as xl:
        stamp_openpyxl(xl.book)
        index = pd.DataFrame([{"Table": i, "Sheet": f"T{i} {t.key}"[:31], "Title": t.title, "Note": table_note(t)}
                              for i, t in enumerate(tables, start=1)])
        index.to_excel(xl, sheet_name=_sheet_name("Contents", used), index=False)
        for i, t in enumerate(tables, start=1):
            name = _sheet_name(f"T{i} {t.key}", used)
            t.data.to_excel(xl, sheet_name=name, index=False, startrow=HEADER_ROW - 1)
            _format_sheet(xl.book[name], t, i)
        results.ledger.to_excel(xl, sheet_name=_sheet_name("Cost ledger", used), index=False)
        results.ctx.A.register().to_excel(xl, sheet_name=_sheet_name("Assumptions", used), index=False)
        results.ctx.A.schedules.to_excel(xl, sheet_name=_sheet_name("Schedules", used), index=False)
        for scenario, components in results.details.items():
            for component, frames in components.items():
                for name, frame in frames.items():
                    frame.to_excel(xl, sheet_name=_sheet_name(f"{scenario[0]}_{component}_{name}", used),
                                   index=False)
        for ws in xl.book.worksheets:  # readable column widths
            for col in ws.columns:
                width = max((len(str(c.value)) for c in col[:200] if c.value is not None
                             and not str(c.value).startswith(("Note: ", "Table "))), default=0)
                ws.column_dimensions[col[0].column_letter].width = min(60, max(10, width + 2))
    return path
