"""Word export of the cost-benefit tables and figures, in the RIA's paste-ready style.

Uses the same builders as the RIA cost tables (``ria.reporting.word``): Word
captions with automatic numbering, a "Table Note" style for notes, no vertical
rules, right-aligned numbers and number headers, repeating header rows, and
alt text on figures. Table numbers match the Excel workbook (Table 1 ...).
"""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import pandas as pd

from ria.reporting import word as W

from .excel import NUM0, NUM1, NUM2, NUM3, PCT1, Table

# Excel number formats -> Python display formats
_FORMATS = {NUM0: "{:,.0f}", NUM1: "{:,.1f}", NUM2: "{:,.2f}", NUM3: "{:.3f}", PCT1: "{:.1%}"}
_CI = re.compile(r"^[−\-]?[\d,.]+( \([−\-]?[\d,.]+–[−\-]?[\d,.]+\))?$")


def _cell(value, spec: str | None) -> str:
    if value is None or (isinstance(value, float) and not np.isfinite(value)):
        return "—"
    if isinstance(value, (bool, np.bool_)):
        return "Yes" if value else "No"
    if isinstance(value, (int, float, np.integer, np.floating)):
        return W.fmt(float(value), _FORMATS.get(spec, "{:,.2f}" if spec is None else "{:,}"))
    return str(value)


def _is_numeric(series: pd.Series, spec: str | None) -> bool:
    if spec is not None or pd.api.types.is_numeric_dtype(series):
        return True
    text = series.dropna().astype(str)
    return len(text) > 0 and text.str.match(_CI).all()


def grid_from_table(t: Table, width_in: float) -> W.Grid:
    display = [c for c in t.data.columns if c not in (t.group_col, t.bold_col)]
    headers = t.headers or display
    n = len(display)
    numeric = [j > 0 and _is_numeric(t.data[c], t.formats.get(c)) for j, c in enumerate(display)]
    header_rows = []
    if t.spanners:
        spans, j = [], 0
        starts = {a: (label, b - a + 1) for label, a, b in t.spanners}
        while j < n:
            if j in starts:
                spans.append(starts[j])
                j += starts[j][1]
            else:
                spans.append(("", 1))
                j += 1
        header_rows.append(spans)
    header_rows.append([(str(h), 1) for h in headers])
    rows, group = [], object()
    for rec in t.data.to_dict("records"):
        if t.group_col is not None and rec[t.group_col] != group:
            group = rec[t.group_col]
            rows.append(W.Row([str(group)], "group"))
        bold = bool(rec[t.bold_col]) if t.bold_col else False
        rows.append(W.Row([_cell(rec[c], t.formats.get(c)) for c in display], "total" if bold else "body",
                          indent=t.group_col is not None))
    # widths in proportion to the workbook's character widths
    chars = [t.first_col_width] + [t.col_widths.get(j, max(9.0, min(26.0, max(
        len(str(headers[j])) * 0.6, t.data[display[j]].astype(str).str.len().max() + 2))))
        for j in range(1, n)]
    widths = [width_in * c / sum(chars) for c in chars]
    return W.Grid(header_rows, rows, numeric, widths)


def _title(t: Table) -> str:
    return re.sub(r"^Table \w+\.\s*", "", t.title)


def write_word(tables: list[Table], figures: list[tuple[str, str, Path]], path: Path) -> Path:
    """``figures``: (caption title, note, image path), in figure order."""
    doc, width = W.new_document("Cost-benefit analysis: tables and figures",
                                "School meal standards: health benefits and benefit-cost analysis.")
    for i, t in enumerate(tables, start=1):
        label = re.match(r"Table (\w+)", t.sheet)
        W.caption(doc, "Table", i, _title(t))
        if label and label.group(1) != str(i):  # keep the workbook's label visible where numbers differ
            doc.paragraphs[-1].add_run(f" (workbook {t.sheet})")
        W.render_grid(doc, grid_from_table(t, width), width)
        for k, note in enumerate(t.notes):
            W.note(doc, note, label="Notes" if k == 0 else "")
    for k, (title, note, img) in enumerate(figures, start=1):
        W.caption(doc, "Figure", k, title)
        W.add_picture(doc, img, width, f"{title}. {note}".strip())
        W.note(doc, note)
    return W.save(doc, path)


def figures_from_notes(notes: dict[str, str], directory: Path) -> list[tuple[str, str, Path]]:
    """Split each figure note into a caption title (first sentence) and the rest."""
    out = []
    for key in sorted(notes, key=lambda k: int(k.split()[1])):
        name = re.search(r"\((\w+)\)", key).group(1)
        text = notes[key].strip()
        first, _, rest = text.partition(". ")
        out.append((first.rstrip("."), rest.strip(), directory / f"{name}.png"))
    return out
