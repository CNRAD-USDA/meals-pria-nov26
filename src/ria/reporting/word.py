"""Render tables and figures as paste-ready Word content.

Built for copying into the RIA (and the cost-benefit write-up):

* **Captions use Word's "Caption" style with SEQ fields** ("Table {SEQ Table}"),
  so after pasting, tables and figures renumber with the destination document
  and appear in its List of Tables / Figures.
* **Notes use a "Table Note" paragraph style**; pasted text keeps it.
* **Tables** carry no vertical lines: a shaded header row, a rule below the
  last row and above total rows, right-aligned numbers *and* number headers
  (so a column's header sits over its digits), left-aligned labels. Header
  rows repeat on each page, rows do not split across pages, and short tables
  are kept together with their caption.
* **Figures** carry alt text (title and note) for Section 508 accessibility.

The same builders serve the cost-benefit model (``smcra.word``).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import pandas as pd
from docx import Document

from .metadata import stamp_docx
from docx.enum.section import WD_ORIENT
from docx.enum.style import WD_STYLE_TYPE
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Inches, Pt, RGBColor

from .figures import ReportFigure
from .tables import MONEY_M, ReportTable

FONT = "Times New Roman"
BODY_SIZE = 9
HEADER_FILL = "1F3864"
TOTAL_FILL = "E8ECF4"
RULE = {"sz": "6", "color": "1F3864"}
KEEP_TOGETHER_ROWS = 25   # tables up to this many rows stay on one page with their caption
ROUNDING = "Totals may not sum because of rounding."


def fmt(value, spec: str) -> str:
    if value is None or (isinstance(value, float) and pd.isna(value)):
        return ""
    if isinstance(value, str):
        return value
    if value == 0:
        value = 0.0  # avoid printing a negative zero
    text = spec.format(value)
    return text.replace("-", "−") if text.startswith(("-", "$-")) else text


# ── document styles ─────────────────────────────────────────────────────────
def _style_font(style, size: float, *, bold=False, italic=False) -> None:
    style.font.name = FONT
    style.font.size = Pt(size)
    style.font.bold, style.font.italic = bold, italic
    style.font.color.rgb = RGBColor(0, 0, 0)
    rpr = style.element.get_or_add_rPr()
    fonts = rpr.find(qn("w:rFonts"))
    if fonts is None:
        fonts = OxmlElement("w:rFonts")
        rpr.append(fonts)
    for attr in ("w:ascii", "w:hAnsi", "w:cs", "w:eastAsia"):
        fonts.set(qn(attr), FONT)


def setup_styles(doc) -> None:
    """Normal, Caption and Table Note styles in Times New Roman."""
    _style_font(doc.styles["Normal"], 11)
    try:
        caption = doc.styles["Caption"]
    except KeyError:
        caption = doc.styles.add_style("Caption", WD_STYLE_TYPE.PARAGRAPH)
    _style_font(caption, 11, bold=True)
    caption.paragraph_format.space_before = Pt(10)
    caption.paragraph_format.space_after = Pt(4)
    caption.paragraph_format.keep_with_next = True
    try:
        note = doc.styles["Table Note"]
    except KeyError:
        note = doc.styles.add_style("Table Note", WD_STYLE_TYPE.PARAGRAPH)
    note.base_style = doc.styles["Normal"]
    _style_font(note, 8, italic=True)
    note.paragraph_format.space_before = Pt(3)
    note.paragraph_format.space_after = Pt(12)


def caption(doc, kind: str, number: int, title: str):
    """'Table N. Title' in the Caption style; N is a SEQ field Word renumbers."""
    p = doc.add_paragraph(style="Caption")
    p.add_run(f"{kind} ")
    fld = OxmlElement("w:fldSimple")
    fld.set(qn("w:instr"), f" SEQ {kind} \\* ARABIC ")
    r = OxmlElement("w:r")
    t = OxmlElement("w:t")
    t.text = str(number)
    r.append(t)
    fld.append(r)
    p._p.append(fld)
    p.add_run(f". {title}")
    return p


def note(doc, text: str, *, label: str = "Note"):
    if not text:
        return None
    p = doc.add_paragraph(style="Table Note")
    p.add_run(f"{label}: " if label else "").italic = True
    p.add_run(text)
    return p


# ── table cells ─────────────────────────────────────────────────────────────
def _shade(cell, fill: str) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    shd = OxmlElement("w:shd")
    shd.set(qn("w:val"), "clear")
    shd.set(qn("w:color"), "auto")
    shd.set(qn("w:fill"), fill)
    tc_pr.append(shd)


def _borders(cell, **edges) -> None:
    tc_pr = cell._tc.get_or_add_tcPr()
    borders = tc_pr.find(qn("w:tcBorders"))
    if borders is None:
        borders = OxmlElement("w:tcBorders")
        tc_pr.append(borders)
    for edge, spec in edges.items():
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "single" if spec else "nil")
        if spec:
            el.set(qn("w:sz"), spec["sz"])
            el.set(qn("w:color"), spec["color"])
        borders.append(el)


def _no_table_borders(table) -> None:
    tbl_pr = table._tbl.tblPr
    borders = OxmlElement("w:tblBorders")
    for edge in ("top", "left", "bottom", "right", "insideH", "insideV"):
        el = OxmlElement(f"w:{edge}")
        el.set(qn("w:val"), "nil")
        borders.append(el)
    tbl_pr.append(borders)


def _row_props(row, *, header=False) -> None:
    """Keep each row on one page; repeat header rows on every page."""
    tr_pr = row._tr.get_or_add_trPr()
    tr_pr.append(OxmlElement("w:cantSplit"))
    if header:
        tr_pr.append(OxmlElement("w:tblHeader"))


def _write(cell, text: str, *, bold=False, align=WD_ALIGN_PARAGRAPH.RIGHT, color=None, size=BODY_SIZE,
           indent=False, keep=False):
    cell.text = ""
    p = cell.paragraphs[0]
    p.alignment = align
    p.paragraph_format.space_before = Pt(1)
    p.paragraph_format.space_after = Pt(1)
    p.paragraph_format.keep_with_next = keep
    if indent:
        p.paragraph_format.left_indent = Inches(0.15)
    run = p.add_run(text)
    run.font.name = FONT
    run.font.size = Pt(size)
    run.bold = bold
    if color:
        run.font.color.rgb = RGBColor.from_string(color)


@dataclass
class Row:
    cells: list[str]
    kind: str = "body"            # body | total | group
    indent: bool = False


@dataclass
class Grid:
    """A table ready to render: header rows (label, column span) and body rows."""
    header_rows: list[list[tuple[str, int]]]
    rows: list[Row]
    numeric: list[bool]           # per column: right-align body and header
    widths: list[float] = field(default_factory=list)


def default_widths(n_cols: int, width_in: float, first: float | None = None) -> list[float]:
    if n_cols == 1:
        return [width_in]
    first = first or (min(2.4, max(1.4, width_in * 0.3)) if n_cols > 3 else width_in / n_cols * 1.4)
    rest = (width_in - first) / (n_cols - 1)
    return [first] + [rest] * (n_cols - 1)


def render_grid(doc, g: Grid, width_in: float) -> None:
    n_cols = len(g.numeric)
    n_head = len(g.header_rows)
    table = doc.add_table(rows=n_head + len(g.rows), cols=n_cols)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    _no_table_borders(table)
    keep = len(g.rows) <= KEEP_TOGETHER_ROWS
    for i, spec in enumerate(g.header_rows):
        j = 0
        for label, span in spec:
            cell = table.cell(i, j)
            if span > 1:
                cell = cell.merge(table.cell(i, j + span - 1))
            align = (WD_ALIGN_PARAGRAPH.LEFT if j == 0 and span == 1
                     else WD_ALIGN_PARAGRAPH.CENTER if span > 1
                     else WD_ALIGN_PARAGRAPH.RIGHT if g.numeric[j] else WD_ALIGN_PARAGRAPH.LEFT)
            _write(cell, label, bold=True, color="FFFFFF", align=align, keep=True)
            _shade(cell, HEADER_FILL)
            j += span
    for i in range(n_head):
        _row_props(table.rows[i], header=True)
    for r, row in enumerate(g.rows):
        i = n_head + r
        _row_props(table.rows[i])
        last = r == len(g.rows) - 1
        if row.kind == "group":
            cell = table.cell(i, 0).merge(table.cell(i, n_cols - 1)) if n_cols > 1 else table.cell(i, 0)
            _write(cell, row.cells[0], bold=True, align=WD_ALIGN_PARAGRAPH.LEFT, keep=True)
            if last:
                _borders(cell, bottom=RULE)
            continue
        for j in range(n_cols):
            cell = table.cell(i, j)
            text = row.cells[j] if j < len(row.cells) else ""
            _write(cell, text, bold=row.kind == "total",
                   align=WD_ALIGN_PARAGRAPH.RIGHT if g.numeric[j] and j > 0 else WD_ALIGN_PARAGRAPH.LEFT,
                   indent=row.indent and j == 0, keep=keep and not last)
            edges = {"bottom": RULE} if last else {}
            if row.kind == "total":
                edges["top"] = RULE
                _shade(cell, TOTAL_FILL)
            if edges:
                _borders(cell, **edges)
    widths = g.widths or default_widths(n_cols, width_in)
    for row in table.rows:
        for j, cell in enumerate(row.cells[:n_cols]):
            cell.width = Inches(widths[min(j, len(widths) - 1)])


# ── RIA report tables ───────────────────────────────────────────────────────
def table_note(t: ReportTable) -> str:
    """The table's note, without the rounding caveat when the table has no totals."""
    text = t.note
    if not t.total_rows:
        text = re.sub(r"\s*" + re.escape(ROUNDING), "", text).strip()
    return text


def grid_from_report(t: ReportTable) -> Grid:
    data = t.data
    label_cols = {c for c in data.columns if t.formats.get(c) == "{}" or data[c].dtype == object}
    numeric = [j > 0 and c not in label_cols for j, c in enumerate(data.columns)]
    rows = []
    for i, (_, rec) in enumerate(data.iterrows()):
        cells = []
        for j, col in enumerate(data.columns):
            is_label = j == 0 or col in label_cols
            spec = t.row_formats.get(i) if not is_label else None
            cells.append(fmt(rec[col], spec or t.formats.get(col, "{}" if is_label else MONEY_M)))
        rows.append(Row(cells, "total" if i in t.total_rows else "body", indent=i in t.indent_rows))
    return Grid([[(str(c), 1) for c in data.columns]], rows, numeric)


def add_table(doc, t: ReportTable, number: int, width_in: float) -> None:
    caption(doc, "Table", number, t.title)
    render_grid(doc, grid_from_report(t), width_in)
    note(doc, table_note(t))


def add_picture(doc, path: Path, width_in: float, alt: str) -> None:
    p = doc.add_paragraph()
    p.alignment = WD_ALIGN_PARAGRAPH.CENTER
    p.paragraph_format.keep_with_next = True
    p.add_run().add_picture(str(path), width=Inches(width_in))
    for doc_pr in p._p.iter(qn("wp:docPr")):
        doc_pr.set("descr", alt[:1500])
        doc_pr.set("title", alt.split(".")[0][:200])


def add_figure(doc, f: ReportFigure, number: int, width_in: float) -> None:
    caption(doc, "Figure", number, f.title)
    add_picture(doc, f.path, min(f.width_in, width_in), f"{f.title}. {f.note}".strip())
    note(doc, f.note)


def new_document(title: str, subtitle: str):
    doc = Document()
    stamp_docx(doc)
    setup_styles(doc)
    section = doc.sections[0]
    section.orientation = WD_ORIENT.PORTRAIT
    section.left_margin = section.right_margin = Inches(1)
    section.top_margin = section.bottom_margin = Inches(1)
    p = doc.add_paragraph()
    run = p.add_run(title)
    run.bold, run.font.size = True, Pt(14)
    p = doc.add_paragraph()
    run = p.add_run(f"{subtitle} Generated {date.today():%B %d, %Y}.")
    run.italic, run.font.size = True, Pt(9)
    p = doc.add_paragraph()
    run = p.add_run("Each table and figure is self-contained: copy its caption, body and note together. "
                    "Captions are Word captions with automatic numbering, so they renumber in the destination "
                    "document (select all and press F9 to update the numbers).")
    run.italic, run.font.size = True, Pt(8)
    width = section.page_width.inches - section.left_margin.inches - section.right_margin.inches
    return doc, width


def save(doc, path: Path) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc.save(path)
    except PermissionError:  # the file is open in Word
        path = path.with_name(f"{path.stem}_{date.today():%Y%m%d}_new{path.suffix}")
        doc.save(path)
    return path


def write_word(tables: list[ReportTable], path: Path, title: str, subtitle: str,
               figures: dict[str, ReportFigure] | None = None) -> Path:
    """Tables in order; a figure keyed by a table's key follows that table."""
    doc, width = new_document(title, subtitle)
    figures = figures or {}
    n_fig = 0
    for i, t in enumerate(tables, start=1):
        add_table(doc, t, i, width)
        if t.key in figures:
            n_fig += 1
            add_figure(doc, figures[t.key], n_fig, width)
    return save(doc, path)
