"""Word-ready figures for the RIA cost tables.

Design rules (data-visualization method in the project docs): titles and notes
live in the Word caption, not the image; one y-axis; recessive gridlines; thin
marks with a 2 px surface gap between stacked segments; categorical colors
assigned in a fixed, validated order (blue, orange, aqua, yellow; all checks
pass, and the two low-contrast slots are relieved by the legend, direct labels
and the matching table); a legend whenever there are two or more series;
selective direct labels (totals, central values), never a number on every
mark; numbers rounded to tenths of a million or to the cent.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import matplotlib.ticker as mtick  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from ..assumptions import SCENARIOS  # noqa: E402
from ..crosscutting import labor  # noqa: E402
from ..ledger import ADMIN, EQUIPMENT, FOOD, LABOR, LOST_REVENUE, REFORMULATION  # noqa: E402

from . import palette as P  # noqa: E402

SERIES = P.CATEGORICAL   # USDA palette, fixed order (see palette.py)
SURFACE, INK, INK_2, GRID = "#ffffff", "#0b0b0b", "#52514e", P.GRID
WIDTH_IN, DPI = 6.5, 300
M = 1e6


@dataclass
class ReportFigure:
    key: str
    title: str
    path: Path
    note: str = ""
    width_in: float = WIDTH_IN


def _font() -> str:
    """Arial where installed (the cost-benefit figures use the same face), else a metric-compatible sans."""
    from matplotlib import font_manager
    names = {f.name for f in font_manager.fontManager.ttflist}
    return next((n for n in ("Arial", "Liberation Sans", "Helvetica", "DejaVu Sans") if n in names), "sans-serif")


def _style() -> None:
    plt.rcParams.update({
        "font.family": _font(), "font.size": 9, "axes.edgecolor": INK_2, "axes.labelcolor": INK_2,
        "xtick.color": INK_2, "ytick.color": INK_2, "axes.spines.top": False, "axes.spines.right": False,
        "axes.grid": True, "grid.color": GRID, "grid.linewidth": 0.6, "axes.axisbelow": True,
        "legend.frameon": False, "figure.facecolor": SURFACE, "axes.facecolor": SURFACE,
    })


def _millions(ax, axis="y") -> None:
    fmt = mtick.FuncFormatter(lambda v, _: f"${v:,.0f}")
    (ax.yaxis if axis == "y" else ax.xaxis).set_major_formatter(fmt)


def _save(fig, path: Path) -> Path:
    fig.savefig(path, dpi=DPI, bbox_inches="tight", facecolor=SURFACE)
    plt.close(fig)
    return path


def cost_stack(reporter, out: Path) -> ReportFigure:
    """Annual costs by category, central estimate (stacked bars, total labelled)."""
    L = reporter._ledger("central")
    groups = {"Labor": [LABOR], "Food": [FOOD], "Equipment and supplies": [EQUIPMENT],
              "Other (lost revenue, administrative, reformulation)": [LOST_REVENUE, ADMIN, REFORMULATION]}
    years = reporter.years
    data = {k: L[L["category"].isin(v)].groupby("fiscal_year")["cost_usd"].sum().reindex(years, fill_value=0) / M
            for k, v in groups.items()}
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 3.4))
    bottom = np.zeros(len(years))
    for color, (name, vals) in zip(SERIES, data.items()):
        ax.bar([f"FY {y}" for y in years], vals.values, bottom=bottom, width=0.55, color=color, label=name,
               edgecolor=SURFACE, linewidth=1.5)
        bottom += vals.values
    for x, total in enumerate(bottom):
        ax.text(x, total + bottom.max() * 0.02, f"${total:,.1f}M", ha="center", va="bottom", color=INK, fontsize=8.5)
    ax.set_ylabel("Millions of October 2026 dollars")
    ax.grid(axis="x", visible=False)
    ax.set_ylim(0, bottom.max() * 1.15)
    _millions(ax)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.2), ncol=2, fontsize=8.5)
    return ReportFigure("fig_cost_stack", "Estimated annual costs by category, central estimate",
                        _save(fig, out / "fig_cost_stack.png"),
                        note="Bars show the central estimate; labels give each year's total. Values by category "
                             "are in the summary table.")


def category_range(reporter, out: Path) -> ReportFigure:
    """Five-year totals by category: central value with the low-high range."""
    L = reporter.L
    cats = [LABOR, FOOD, EQUIPMENT, LOST_REVENUE, ADMIN, REFORMULATION]
    labels = ["Labor", "Food", "Equipment and supplies", "Lost revenue",
              "Administrative", "Product reformulation"]
    tot = (L.pivot_table(index="category", columns="scenario", values="cost_usd", aggfunc="sum")
           .reindex(cats)[list(SCENARIOS)] / M)
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 3.0))
    y = np.arange(len(cats))[::-1]
    ax.hlines(y, tot["low"], tot["high"], color=SERIES[0], linewidth=2, alpha=0.45)
    ax.plot(tot["central"], y, "o", color=SERIES[0], markersize=7, markeredgecolor=SURFACE, markeredgewidth=1.5)
    for yi, (c, lo, hi) in zip(y, tot[["central", "low", "high"]].itertuples(index=False)):
        ax.text(hi + tot["high"].max() * 0.015, yi, f"${c:,.1f}M  (${lo:,.1f}M to ${hi:,.1f}M)",
                va="center", fontsize=8, color=INK)
    ax.set_yticks(y, labels)
    ax.set_xlabel("Five-year total, millions of October 2026 dollars")
    ax.set_xlim(-tot["high"].max() * 0.02, tot["high"].max() * 1.55)
    ax.grid(axis="y", visible=False)
    _millions(ax, "x")
    return ReportFigure("fig_category_range", "Five-year costs by category: central estimate and low-to-high range",
                        _save(fig, out / "fig_category_range.png"),
                        note="Dots mark the central estimate; lines span the low and high estimates. Labels give "
                             "central (low to high) five-year totals, undiscounted.")


def reimbursement_share(reporter, out: Path) -> ReportFigure:
    """Added SFA costs as a share of expected NSLP/SBP reimbursements, by year."""
    years = reporter.years
    share = {s: reporter.gap(s).query("Program == 'NSLP and SBP'").set_index("Fiscal year")
             ["Added costs / reimbursements"].reindex(years) for s in SCENARIOS}
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 3.0))
    x = [f"FY {y}" for y in years]
    ax.fill_between(x, share["low"], share["high"], color=SERIES[0], alpha=0.15, linewidth=0,
                    label="Low to high estimate")
    ax.plot(x, share["central"], color=SERIES[0], linewidth=2, marker="o", markersize=5, label="Central estimate")
    for xi, v in ((x[0], share["central"].iloc[0]), (x[-1], share["central"].iloc[-1])):  # endpoints only
        ax.text(xi, v + 0.012, f"{v:.1%}", ha="center", fontsize=8, color=INK)
    ax.yaxis.set_major_formatter(mtick.PercentFormatter(1.0, decimals=0))
    ax.set_ylabel("Share of expected reimbursements")
    ax.set_ylim(0, max(share["high"].max() * 1.15, 0.05))
    ax.grid(axis="x", visible=False)
    ax.legend(loc="upper left", fontsize=8.5)
    return ReportFigure("fig_reimbursement_share", "SFA added costs as a share of expected federal reimbursements, "
                        "NSLP and SBP", _save(fig, out / "fig_reimbursement_share.png"),
                        note="Expected reimbursements are the SY 2026-27 average rate per meal times FY 2025 meals, in "
                             "constant October 2026 dollars. Values are in the reimbursement tables.")


def labor_distribution(reporter, out: Path) -> ReportFigure:
    """Monte Carlo distribution of full-implementation NSLP and SBP labor cost."""
    ctx = reporter.r.ctx
    diff = labor.differences(ctx)  # the breakfast share is in breakfast_factor
    meals = ctx.inputs
    draws = labor.monte_carlo(ctx)
    annual = (draws["lunch_factor"] * meals.meal_count("NSLP", "Lunch") * diff["lunch"]
              + draws["breakfast_factor"] * meals.meal_count("SBP", "Breakfast") * diff["breakfast"]) / M
    # mark the values the analysis reports: each estimate's NSLP + SBP full-implementation labor (its own
    # percentiles of the lunch and breakfast factors), not percentiles of this combined distribution
    marks = {}
    for s in SCENARIOS:
        per = reporter.r.detail("labor", "inputs", s).set_index("Program")
        marks[s] = float(per.loc[["NSLP", "SBP"], "Full-implementation labor ($M)"].sum())
    fig, ax = plt.subplots(figsize=(WIDTH_IN, 2.8))
    ax.hist(annual, bins=50, color=SERIES[0], alpha=0.55, edgecolor=SURFACE, linewidth=0.5)
    top = ax.get_ylim()[1]
    for s, v in marks.items():
        ax.axvline(v, color=INK if s == "central" else INK_2, linewidth=1.4 if s == "central" else 0.8)
        ax.text(v, top * 0.97, f" {s.capitalize()}\n ${v:,.1f}M", va="top", ha="left", fontsize=8, color=INK)
    ax.set_xlabel("Annual NSLP and SBP labor cost at full implementation, millions of October 2026 dollars")
    ax.set_ylabel("Monte Carlo draws")
    ax.grid(axis="x", visible=False)
    _millions(ax, "x")
    n = int(reporter.A.num("labor_mc_draws"))
    return ReportFigure("fig_labor_distribution", "Distribution of the labor cost estimate (Monte Carlo)",
                        _save(fig, out / "fig_labor_distribution.png"),
                        note=(f"{n:,} draws of the share of meals needing added labor (uniform: NSLP lunches "
                              f"{reporter.A.num('labor_exposure_share', 'low'):.1%} to "
                              f"{reporter.A.num('labor_exposure_share', 'high'):.1%}, SBP breakfasts "
                              f"{reporter.A.num('labor_exposure_share_sbp', 'low'):.1%} to "
                              f"{reporter.A.num('labor_exposure_share_sbp', 'high'):.1%}, at the same point of each "
                              "range in a draw) and the share of the production-labor difference attributed to the rule "
                              "(triangular: 25, 50 and 100 percent), and breakfast labor per meal as a share of the "
                              "lunch change per meal (uniform, "
                              f"{reporter.A.num('labor_breakfast_share_of_lunch', 'low'):.0%} to "
                              f"{reporter.A.num('labor_breakfast_share_of_lunch', 'high'):.0%}). Marked values are the "
                              "reported low, central and high estimates: the 5th percentile, median and 95th "
                              "percentile of the lunch and breakfast factors, each applied to its own meals."))


def all_figures(reporter, out: Path) -> dict[str, ReportFigure]:
    """Build every figure; returns them keyed by the table each follows."""
    _style()
    out.mkdir(parents=True, exist_ok=True)
    return {"summary_central": cost_stack(reporter, out),
            "annualized_range": category_range(reporter, out),
            "labor_range": labor_distribution(reporter, out),
            "reimbursement_range": reimbursement_share(reporter, out)}
