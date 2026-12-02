"""The rule's costs relative to expected federal reimbursements (NSLP and SBP).

SFAs run close to break-even, so the RIA shows how much the rule's costs add
relative to the federal reimbursements SFAs can expect.

Expected reimbursement per meal (``ria.meal_revenue``)
  SY 2025-26 federal cash payments / meals served (FNS monthly data), raised by
  the SY 2026-27 increase in national average payment rates (3.54%, CPI-U Food
  Away from Home). Rates are re-indexed to CPI-U Food Away from Home every July,
  so in constant October 2026 dollars the SY 2026-27 rate is carried forward
  unchanged in each fiscal year. Expected reimbursements = rate x baseline
  meals (FY 2025, the RIA meal baseline).

Rule costs borne by SFAs (school food authorities as payer)
  Food, lost revenue (Smart Snacks, and reimbursements lost to lower
  participation when the participation switch is on), labor, equipment and
  supplies, and administrative costs from the cost ledger. Lines for a single
  program go to that program; lines shared by NSLP and SBP (equipment, software,
  Smart Snacks, Buy American) are split by baseline meal shares. Industry
  reformulation in Section 1 is excluded (counted as an industry cost); costs
  borne by State agencies, other program operators and households are excluded.

Because reimbursements lost to lower participation are counted among the added
costs, expected reimbursements stay at baseline meals (scaling them down as
well would count the loss twice).
"""

from __future__ import annotations

import pandas as pd

from . import meal_revenue
from .ledger import ADMIN, ALL_PROGRAMS, COMPETITIVE_FOODS, EQUIPMENT, FOOD, LABOR, LOST_REVENUE, SCHOOL_MEALS, SFA
from .model import Results

PROGRAMS = meal_revenue.SCHOOL_MEALS
COST_CATEGORIES = [FOOD, LOST_REVENUE, LABOR, EQUIPMENT, ADMIN]


def rates(results: Results) -> pd.DataFrame:
    """Average reimbursement per meal: SY 2025-26 actual and SY 2026-27."""
    return meal_revenue.school_meal_rates(results.ctx)


def _allocate(results: Results, scenario: str) -> pd.DataFrame:
    """SFA-borne costs by fiscal year, program (NSLP/SBP) and category."""
    meals = rates(results).set_index("Program")["Baseline meals (FY 2025)"]
    share = meals / meals.sum()
    L = results.ledger
    L = L[L["scenario"].eq(scenario) & L["payer"].eq(SFA) & L["category"].isin(COST_CATEGORIES)]
    parts = []
    for program in PROGRAMS:
        own = L[L["program"].eq(program)].assign(alloc=program)
        shared = L[~L["program"].isin(PROGRAMS)].assign(alloc=program)
        shared = shared.assign(cost_usd=shared["cost_usd"] * share[program])
        parts += [own, shared]
    out = pd.concat(parts, ignore_index=True)
    unexpected = set(L["program"]) - set(PROGRAMS) - {SCHOOL_MEALS, COMPETITIVE_FOODS, ALL_PROGRAMS}
    if unexpected:
        raise ValueError(f"SFA cost lines with unexpected programs: {sorted(unexpected)}")
    return (out.groupby(["fiscal_year", "alloc", "category"])["cost_usd"].sum()
            .rename_axis(["fiscal_year", "program", "category"]).reset_index())


def gap(results: Results, scenario: str) -> pd.DataFrame:
    """One row per fiscal year x program (and NSLP+SBP): reimbursements, costs, per-meal figures."""
    r = rates(results).set_index("Program")
    costs = _allocate(results, scenario)
    rows = []
    for year in results.ctx.years:
        for program in [*PROGRAMS, "NSLP and SBP"]:
            progs = list(PROGRAMS) if program == "NSLP and SBP" else [program]
            meals = float(r.loc[progs, "Baseline meals (FY 2025)"].sum())
            reimb = float((r.loc[progs, "SY 2026-27 reimbursement per meal ($)"]
                           * r.loc[progs, "Baseline meals (FY 2025)"]).sum())
            c = costs[costs["fiscal_year"].eq(year) & costs["program"].isin(progs)]
            by_cat = c.groupby("category")["cost_usd"].sum().reindex(COST_CATEGORIES, fill_value=0.0)
            total = float(by_cat.sum())
            rows.append({"Scenario": scenario, "Fiscal year": year, "Program": program, "Meals": meals,
                         "Expected reimbursements ($)": reimb, **{f"{k} ($)": v for k, v in by_cat.items()},
                         "Added costs ($)": total, "Added costs / reimbursements": total / reimb,
                         "Reimbursement per meal ($)": reimb / meals, "Added cost per meal ($)": total / meals,
                         "Reimbursement per meal needed ($)": (reimb + total) / meals})
    return pd.DataFrame(rows)


def revenue_per_meal(results: Results) -> pd.DataFrame:
    """Federal revenue per meal by program (see ``ria.meal_revenue``)."""
    return meal_revenue.revenue_per_meal(results.ctx)


def participation_revenue(results: Results, scenario: str) -> pd.DataFrame:
    """Meals and federal reimbursements lost to lower participation, by program and fiscal year
    (the participation component's path; zero at the default participation of 1)."""
    return results.detail("participation", "path", scenario)
