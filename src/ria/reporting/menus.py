"""Illustrative sample menus: a current week and the same week under the proposed rule.

The menus live in ``data/inputs/sample_menus.csv``: one row per program x day x
meal component with the current and proposed item, flags describing each item
(``fried``, ``grain_refined``, ``grain_wgr``, ``grain_100wg``,
``grain_sugar_over_10``, ``cereal_over_6``, ``juice``, ``mma``,
``flavored_milk``, ``nns``, ``artificial_color``), the rule sections behind
each change, and a short description of the change.

The proposed week mirrors the substitutions the cost model prices (grilled
non-breaded chicken for par-fried nuggets, Section 5; whole fruit for juice,
Section 8; a breakfast sandwich where breakfast had no meat/meat alternate,
Section 7; 100% whole-grain lunch grains, Section 11; grain items at or below
10 g added sugars, Section 1), so the menus show what the estimates assume.

``checks`` tests both weeks against the proposed requirements that can be read
from item flags; the proposed week must pass every one (a test enforces it).
The weekly added-sugars limits (Section 2) need nutrient data and are not
checked; the menus only move toward them (e.g. fruit canned in juice).

Outputs: ``outputs/ria/sample_menus.docx`` (paste-ready tables) and the same
tables in ``sample_menus.xlsx``.
"""

from __future__ import annotations

from pathlib import Path

import pandas as pd

from .. import paths
from . import word as W
from .metadata import stamp_openpyxl
from .tables import ReportTable

MENU_CSV = paths.INPUTS_DIR / "sample_menus.csv"
FLAGS = {"fried", "grain_refined", "grain_wgr", "grain_100wg", "grain_sugar_over_10", "cereal_over_6", "juice",
         "mma", "flavored_milk", "nns", "artificial_color"}
RULE_SECTIONS = {str(i) for i in range(1, 16)}
DAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday"]
PROGRAM_NAMES = {"NSLP": "National School Lunch Program", "SBP": "School Breakfast Program"}
DISCLAIMER = ("Illustrative menus, not procurement specifications: they show the kinds of changes the proposed rule "
              "requires and mirror the substitutions the cost estimates price. Product availability varies by "
              "market and vendor.")


def load(path: Path = MENU_CSV) -> pd.DataFrame:
    m = pd.read_csv(path, dtype=str, keep_default_na=False)
    for col in ("current_flags", "proposed_flags"):
        bad = {f for v in m[col] for f in v.split(";") if f} - FLAGS
        if bad:
            raise ValueError(f"sample_menus.csv: unknown flags {sorted(bad)} in {col}")
    bad = {p for v in m["provisions"] for p in v.split(";") if p} - RULE_SECTIONS
    if bad:
        raise ValueError(f"sample_menus.csv: provisions {sorted(bad)} are not rule sections 1-15")
    changed = m["current_item"] != m["proposed_item"]
    missing = m[changed & (m["provisions"] == "")]
    if not missing.empty:
        raise ValueError(f"sample_menus.csv: changed items without a provision: {missing['proposed_item'].tolist()}")
    unchanged_cited = m[~changed & (m["provisions"] != "")]
    if not unchanged_cited.empty:
        raise ValueError(f"sample_menus.csv: unchanged items cite a provision: {unchanged_cited['current_item'].tolist()}")
    return m


def _has(flags: str, flag: str) -> bool:
    return flag in flags.split(";")


def checks(m: pd.DataFrame) -> pd.DataFrame:
    """Items (or breakfasts) not meeting each checkable requirement, by week."""
    def count(week: str, flag: str, program: str | None = None, invert_grain=False) -> int:
        d = m if program is None else m[m["program"] == program]
        col = d[f"{week}_flags"]
        if invert_grain:  # grain items that are not 100% whole grain
            grain = col.str.contains("grain_")
            return int((grain & ~col.map(lambda v: _has(v, "grain_100wg"))).sum())
        return int(col.map(lambda v: _has(v, flag)).sum())

    def breakfasts_without_mma(week: str) -> int:
        d = m[m["program"] == "SBP"]
        has = d.groupby("day")[f"{week}_flags"].apply(lambda s: any(_has(v, "mma") for v in s))
        return int((~has).sum())

    rows = [
        ("No fried or par-fried items", "5", lambda w: count(w, "fried")),
        ("Lunch grain items are 100% whole grain", "11", lambda w: count(w, "", "NSLP", invert_grain=True)),
        ("Grain items at or below 10 g added sugars per serving", "1", lambda w: count(w, "grain_sugar_over_10")),
        ("Breakfast cereals at or below 6 g added sugars per dry ounce", "baseline", lambda w: count(w, "cereal_over_6")),
        ("Whole fruit in place of 100% juice", "8", lambda w: count(w, "juice")),
        ("Meat/meat alternate at every breakfast", "7", breakfasts_without_mma),
        ("No non-nutritive sweeteners", "3", lambda w: count(w, "nns")),
        ("No unapproved additives or colors", "4", lambda w: count(w, "artificial_color")),
    ]
    out = pd.DataFrame([{"Requirement": r, "Section": s, "Current week": f("current"), "Proposed week": f("proposed")}
                        for r, s, f in rows])
    return out


def menu_table(m: pd.DataFrame, program: str) -> ReportTable:
    d = m[m["program"] == program].copy()
    d["day"] = pd.Categorical(d["day"], DAYS, ordered=True)
    d = d.sort_values(["day"], kind="stable")
    data = pd.DataFrame({
        "Day": [day if i == 0 else "" for day, g in d.groupby("day", observed=True) for i in range(len(g))],
        "Component": d["component"].to_numpy(),
        "Current menu": d["current_item"].to_numpy(),
        "Proposed rule": d["proposed_item"].to_numpy(),
        "Section": d["provisions"].str.replace(";", ", ").to_numpy(),
    })
    return ReportTable(f"menu_{program.lower()}", f"Sample week, {PROGRAM_NAMES[program]}: current menu and the "
                       "same week under the proposed rule", data, formats={c: "{}" for c in data.columns},
                       note=DISCLAIMER + " Section: the proposed-rule section behind each change (blank = "
                                         "unchanged).")


def changes_table(m: pd.DataFrame) -> ReportTable:
    d = m[m["current_item"] != m["proposed_item"]]
    data = pd.DataFrame({"Program": d["program"], "Day": d["day"], "Change": d["change"],
                         "Section": d["provisions"].str.replace(";", ", ")})
    return ReportTable("menu_changes", "Sample menus: each change and the provision behind it", data.reset_index(drop=True),
                       formats={c: "{}" for c in data.columns},
                       note=("Changes that mirror a priced substitution: grilled chicken for par-fried nuggets "
                             "(Section 5 food cost), whole fruit for juice (Section 8), a breakfast sandwich or other "
                             "meat/meat alternate where breakfast had none (Section 7), 100% whole-grain lunch grains "
                             "(Section 11) and grain items at or below 10 g added sugars (Section 1 reformulation)."))


def checks_table(m: pd.DataFrame) -> ReportTable:
    c = checks(m)
    return ReportTable("menu_checks", "Sample menus checked against the proposed requirements (items, or for the "
                       "breakfast meat/meat alternate, breakfasts, not meeting each requirement)", c,
                       formats={"Requirement": "{}", "Section": "{}", "Current week": "{:,.0f}",
                                "Proposed week": "{:,.0f}"},
                       note=("Computed from the item flags in data/inputs/sample_menus.csv. The 100% whole-grain "
                             "check covers lunch, the scope of the Section 11 cost estimate. The weekly added-sugars "
                             "limits (Section 2) need nutrient data and are not checked. Flavored milk stays within "
                             "the existing limit; the proposal's milk changes were removed (Section 12)."))


def tables(m: pd.DataFrame | None = None) -> list[ReportTable]:
    m = load() if m is None else m
    return [menu_table(m, "NSLP"), menu_table(m, "SBP"), changes_table(m), checks_table(m)]


def write(out_dir: Path) -> tuple[Path, Path]:
    ts = tables()
    doc, width = W.new_document("Illustrative sample menus under the proposed rule",
                                "Child Nutrition Programs: proposed rule. Current and proposed sample weeks.")
    widths = {"menu_nslp": [0.8, 1.0, 2.0, 2.0, 0.7], "menu_sbp": [0.8, 1.0, 2.0, 2.0, 0.7],
              "menu_changes": [0.7, 0.9, 4.1, 0.8], "menu_checks": [3.0, 0.8, 1.35, 1.35]}
    for i, t in enumerate(ts, start=1):
        W.caption(doc, "Table", i, t.title)
        g = W.grid_from_report(t)
        g.widths = widths.get(t.key, [])
        W.render_grid(doc, g, width)
        W.note(doc, W.table_note(t))
    docx = W.save(doc, out_dir / "sample_menus.docx")
    xlsx = out_dir / "sample_menus.xlsx"
    with pd.ExcelWriter(xlsx, engine="openpyxl") as xl:
        stamp_openpyxl(xl.book)
        for i, t in enumerate(ts, start=1):
            t.data.to_excel(xl, sheet_name=f"T{i} {t.key}"[:31], index=False, startrow=2)
            ws = xl.book[f"T{i} {t.key}"[:31]]
            ws.cell(row=1, column=1, value=f"Table {i}. {t.title}")
            ws.cell(row=len(t.data) + 5, column=1, value=f"Note: {W.table_note(t)}")
    return docx, xlsx
