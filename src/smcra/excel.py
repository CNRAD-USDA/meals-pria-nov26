"""Excel tables laid out for copying into Word.

Every table goes on its own sheet of one workbook. The sheet holds:
  row 1      the table title (bold) - type it as the Word caption instead, or
             copy it too;
  row 3..    the table itself: optional spanner row, header row, body;
  below      the table notes, one paragraph per row.
The table body (spanner + header + body, without title or notes) is also a
named range, e.g. ``Table_3``: pick it from Excel's Name Box, copy, and paste
into Word. Formatting is academic style (rules above and below the header and
at the foot, no vertical lines, Arial 10 pt), numbers are stored as numbers
with display formats, so Word receives exactly what Excel shows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd
import xlsxwriter

from ria.reporting.metadata import stamp_xlsxwriter

FONT = "Arial"
SIZE = 10
NOTE_SIZE = 9

NUM0 = "#,##0;-#,##0;0"
NUM1 = "#,##0.0;-#,##0.0;0.0"
NUM2 = "#,##0.00;-#,##0.00;0.00"
NUM3 = "0.000;-0.000;0.000"
PCT1 = "0.0%"


@dataclass
class Table:
    sheet: str                      # sheet / range name, e.g. "Table 3"
    title: str
    data: pd.DataFrame              # columns in display order
    headers: list[str] | None = None
    formats: dict[str, str] = field(default_factory=dict)   # column -> num format
    spanners: list[tuple[str, int, int]] = field(default_factory=list)  # (label, first, last)
    group_col: str | None = None    # rows grouped under a bold label row
    bold_col: str | None = None     # boolean column: rows to bold (not displayed)
    notes: list[str] = field(default_factory=list)
    col_widths: dict[int, float] = field(default_factory=dict)
    first_col_width: float = 34


def _fmt(wb, **kw):
    base = dict(font_name=FONT, font_size=SIZE, valign="top")
    base.update(kw)
    return wb.add_format(base)


def _range_name(sheet: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]", "_", sheet)


def write_workbook(tables: list[Table], path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    wb = xlsxwriter.Workbook(str(path), {"nan_inf_to_errors": True})
    stamp_xlsxwriter(wb)
    title_f = _fmt(wb, bold=True)
    note_f = _fmt(wb, font_size=NOTE_SIZE, text_wrap=True)
    index = wb.add_worksheet("Index")
    index.hide_gridlines(2)
    index.set_column(0, 0, 110)
    index.write(0, 0, "Tables in this workbook (one sheet each)", title_f)
    index.write(1, 0, "Each sheet's table body is a named range (e.g. Table_5 in the Name Box, top "
                      "left): select it, copy, and paste into Word.", _fmt(wb, italic=True))

    for k, t in enumerate(tables):
        index.write_url(3 + k, 0, f"internal:'{t.sheet[:31]}'!A1", _fmt(wb, font_color="#1f4e79"),
                        string=t.title)
        _write_table(wb, t, title_f, note_f)
    wb.close()
    return path


def _write_table(wb, t: Table, title_f, note_f) -> None:
    ws = wb.add_worksheet(t.sheet[:31])
    ws.hide_gridlines(2)
    ws.set_landscape()
    ws.fit_to_pages(1, 0)
    ws.set_margins(left=0.5, right=0.5, top=0.6, bottom=0.6)
    df = t.data.copy()
    display_cols = [c for c in df.columns if c not in (t.group_col, t.bold_col)]
    headers = t.headers or display_cols
    ncol = len(display_cols)
    ws.write(0, 0, t.title, title_f)

    row = 2
    first_row = row
    top = dict(top=2)
    if t.spanners:
        span_f = _fmt(wb, bold=True, align="center", bottom=1, **top)
        blank_top = _fmt(wb, **top)
        covered = set()
        for label, a, b in t.spanners:
            if b > a:
                ws.merge_range(row, a, row, b, label, span_f)
            else:
                ws.write(row, a, label, span_f)
            covered.update(range(a, b + 1))
        for c in range(ncol):
            if c not in covered:
                ws.write_blank(row, c, None, blank_top)
        row += 1
        top = {}
    head_f0 = _fmt(wb, bold=True, text_wrap=True, align="left", valign="bottom", bottom=1, **top)
    head_f = _fmt(wb, bold=True, text_wrap=True, align="center", valign="bottom", bottom=1, **top)
    for c, h in enumerate(headers):
        ws.write(row, c, h, head_f0 if c == 0 else head_f)
    row += 1

    fmt_cache = {}
    # Long free-text columns are left-aligned and wrapped; numbers and short
    # "central (lo-hi)" cells are right-aligned.
    long_text = {c for c, name in enumerate(display_cols)
                 if c > 0 and df[name].dtype == object
                 and df[name].astype(str).str.len().max() > 28
                 and not df[name].astype(str).str.match(r"^-?[\d,.]+ \(").all()}

    def cell_fmt(col, bold, last, indent):
        key = (col, bold, last, indent)
        if key not in fmt_cache:
            kw = dict(bold=bold)
            if last:
                kw["bottom"] = 2
            name = display_cols[col]
            if col == 0:
                kw.update(align="left", indent=indent, text_wrap=True)
            elif col in long_text:
                kw.update(align="left", text_wrap=True)
            else:
                kw.update(align="right")
                if name in t.formats:
                    kw["num_format"] = t.formats[name]
            fmt_cache[key] = _fmt(wb, **kw)
        return fmt_cache[key]

    group_f = _fmt(wb, bold=True, italic=False)
    records = df.to_dict("records")
    current_group = object()
    n = len(records)
    for i, rec in enumerate(records):
        indent = 0
        if t.group_col is not None:
            g = rec[t.group_col]
            if g != current_group:
                ws.write(row, 0, g, group_f)
                for c in range(1, ncol):
                    ws.write_blank(row, c, None, group_f)
                row += 1
                current_group = g
            indent = 1
        bold = bool(rec[t.bold_col]) if t.bold_col else False
        last = i == n - 1
        for c, name in enumerate(display_cols):
            v = rec[name]
            f = cell_fmt(c, bold, last, indent)
            if v is None or (isinstance(v, float) and not np.isfinite(v)):
                ws.write_string(row, c, "—" if c else "", f)
            elif isinstance(v, (int, float, np.integer, np.floating)) and not isinstance(v, bool):
                ws.write_number(row, c, float(v), f)
            else:
                ws.write_string(row, c, str(v), f)
        row += 1
    last_row = row - 1
    wb.define_name(_range_name(t.sheet),
                   f"='{t.sheet[:31]}'!$A${first_row + 1}:${_col(ncol - 1)}${last_row + 1}")

    ws.set_column(0, 0, t.first_col_width)
    for c in range(1, ncol):
        ws.set_column(c, c, t.col_widths.get(c, _auto_width(df[display_cols[c]], headers[c])))

    row += 1
    for note in t.notes:
        ws.merge_range(row, 0, row, max(ncol - 1, 0), note, note_f) if ncol > 1 \
            else ws.write(row, 0, note, note_f)
        lines = max(1, int(len(note) / max(1, 1.1 * _total_width(ws, ncol, t, df, headers))) + 1)
        ws.set_row(row, 12.5 * lines)
        row += 1


def _col(i: int) -> str:
    s = ""
    i += 1
    while i:
        i, r = divmod(i - 1, 26)
        s = chr(65 + r) + s
    return s


def _auto_width(series: pd.Series, header: str) -> float:
    """Character width for a column: its longest value, at most 26."""
    vals = series.astype(str).str.len()
    longest = int(vals.max()) if len(vals) else 0
    head = max((len(w) for w in str(header).split()), default=8)
    return float(min(max(longest + 2, head + 2, 9), 26))


def _total_width(ws, ncol, t, df, headers) -> float:
    cols = [c for c in df.columns if c not in (t.group_col, t.bold_col)]
    return t.first_col_width + sum(t.col_widths.get(c, _auto_width(df[cols[c]], headers[c]))
                                   for c in range(1, ncol))


# ── Cell text helpers ───────────────────────────────────────────────────────
def ci(central, lo, hi, digits=0, scale=1.0) -> str:
    """'12,345 (8,901–15,678)'; central only if the interval is missing."""
    def f(x):
        return f"{x / scale:,.{digits}f}".replace("-", "\u2212")
    if lo is None or hi is None or not np.isfinite(lo) or not np.isfinite(hi):
        return f(central)
    return f"{f(central)} ({f(lo)}–{f(hi)})"
