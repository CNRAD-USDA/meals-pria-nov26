"""Participation switch: fewer meals by program, and what follows from it.

The RIA holds participation (meals) at the FY 2025 baseline. This switch lets
each program's participation fall from a start month, immediately or in
linear yearly steps. Defaults are 1 (no change), and then this component adds
nothing to the ledger.

Participation in fiscal year y, for a program with full-effect participation p:

    P(y) = 1 - (1 - p) x phase(y)

where phase(y) runs by program year from the start month (0 before it; 1 for
``immediate``; min(1, (k + 1) / step_years) in program year k for ``linear``).
A fiscal year (October-September) holds the months of two program years, so
phase(y) blends them by month: a July start puts 3/12 of the first program year
in its first fiscal year, the convention the phase-in schedules use.

Cascading effects
  * Rule costs: every food and labor line booked to the program is scaled by
    P(y), added as a separate "Participation change" line under the same
    provision, category, program and payer, so the provision build-up tables
    still show the baseline and the ledger shows the change.
  * Lost reimbursements: lost meals x (federal revenue per meal, from
    ``ria.meal_revenue``, less the food no longer bought for those meals) are
    booked as a cost in the lost-revenue category, net of avoided food like the
    Smart Snacks loss, borne by SFAs (NSLP, SBP) or program operators (CACFP,
    SFSP, SMP). Labor is not netted (largely fixed in the short run). The gross
    reimbursement loss is a reduction in federal transfers, which the reports
    also show as a transfer.
  * Cost-benefit model: NSLP and SBP participation scale the school meal
    dietary changes (``smcra.scenarios``).

Not scaled: equipment, administrative, reformulation and Smart Snacks lines
(fixed or per-student costs).
"""

from __future__ import annotations

import pandas as pd

from .. import meal_revenue
from ..context import Context
from ..ledger import FOOD, LABOR, LOST_REVENUE, OPERATOR, SFA

PROGRAMS = ["NSLP", "SBP", "CACFP", "SFSP", "SMP"]
PAYER = {"NSLP": SFA, "SBP": SFA, "CACFP": OPERATOR, "SFSP": OPERATOR, "SMP": OPERATOR}
PROVISION_ID, PROVISION = "participation", "Participation change (fewer meals)"
LOST_REIMBURSEMENT = "Lost federal reimbursement"
SCALED_CATEGORIES = (FOOD, LABOR)
STEP_IN = ("immediate", "linear")


def _start(text: str) -> tuple[int, float]:
    """Start month 'YYYY-MM' -> (first fiscal year, share of that fiscal year from the start)."""
    try:
        year, month = (int(x) for x in str(text).split("-"))
    except ValueError:
        raise ValueError(f"participation start must be YYYY-MM, got {text!r}") from None
    if not 1 <= month <= 12:
        raise ValueError(f"participation start month out of range: {text!r}")
    fiscal_year = year + 1 if month >= 10 else year
    months_left = (9 - month) % 12 + 1          # months from the start month through September
    return fiscal_year, months_left / 12


def paths(ctx: Context, scenario: str) -> pd.DataFrame:
    """Participation by program and fiscal year (1 = baseline)."""
    A = ctx.A
    method = A.text("participation_step_in", scenario).strip().lower()
    steps = A.num("participation_step_years", scenario)
    if method not in STEP_IN:
        raise ValueError(f"participation_step_in must be one of {STEP_IN}, got {method!r}")
    if steps < 1:
        raise ValueError("participation_step_years must be at least 1")

    def phase_in_year(k: int) -> float:
        if k < 0:
            return 0.0
        return 1.0 if method == "immediate" else min(1.0, (k + 1) / steps)

    rows = []
    for program in PROGRAMS:
        p = A.share(f"participation_{program.lower()}", scenario)
        first_fy, first_share = _start(A.text(f"participation_{program.lower()}_start", scenario))
        for year in ctx.years:
            k = year - first_fy
            phase = first_share * phase_in_year(k) + (1 - first_share) * phase_in_year(k - 1)
            rows.append({"Program": program, "Fiscal year": year, "Full-effect participation": p,
                         "Phase-in share": phase, "Participation": 1 - (1 - p) * phase})
    return pd.DataFrame(rows)


CACFP_MEALS = {"Breakfast": "breakfast", "Lunch": "lunch", "Supper": "supper", "Snack": "snack"}


def avoided_food_cost_per_meal(ctx: Context, scenario: str, revenue_per_meal: pd.Series) -> pd.Series:
    """Food no longer bought per meal not served, analysis dollars.

    NSLP and SBP: SNMCS median reported food cost per meal. CACFP: SNACS-II
    median food cost by meal type, weighted by FY 2025 CACFP meals. SFSP and SMP:
    a share of federal revenue per meal (placeholder for SFSP)."""
    A = ctx.A
    share = A.share("participation_food_share_sfsp_smp", scenario)
    out = {p: revenue_per_meal[p] * share for p in ("SFSP", "SMP")}
    out["NSLP"] = A.usd("participation_food_cost_nslp", scenario)
    out["SBP"] = A.usd("participation_food_cost_sbp", scenario)
    meals = ctx.inputs.meals[ctx.inputs.meals["Program"].eq("CACFP")].set_index("Meal")["Meals"]
    if set(meals.index) != set(CACFP_MEALS):
        raise ValueError(f"meals.csv CACFP meal types {sorted(meals.index)} do not match {sorted(CACFP_MEALS)}")
    cost = {m: A.usd(f"participation_food_cost_cacfp_{key}", scenario) for m, key in CACFP_MEALS.items()}
    out["CACFP"] = sum(meals[m] * cost[m] for m in CACFP_MEALS) / meals.sum()
    return pd.Series(out)[PROGRAMS]


def run(ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
    path = paths(ctx, scenario)
    factor = path.set_index(["Program", "Fiscal year"])["Participation"]
    adjustments = []
    for row in list(ledger.rows):
        if row["category"] not in SCALED_CATEGORIES or row["program"] not in PROGRAMS:
            continue
        change = row["cost_usd"] * (factor[(row["program"], row["fiscal_year"])] - 1)
        if change == 0:
            continue
        ledger.add(row["fiscal_year"], row["category"], change, provision_id=row["provision_id"],
                   provision=row["provision"], program=row["program"], payer=row["payer"],
                   component=f"Participation change ({row['component']})")
        adjustments.append({**row, "cost_usd": change})
    meals = {p: ctx.inputs.program_meals(p) for p in PROGRAMS}
    per_meal = meal_revenue.revenue_per_meal(ctx).set_index("Program")["Revenue per meal ($)"]
    food = avoided_food_cost_per_meal(ctx, scenario, per_meal)
    path["Baseline meals"] = path["Program"].map(meals)
    path["Meals lost"] = path["Baseline meals"] * (1 - path["Participation"])
    path["Revenue per meal ($)"] = path["Program"].map(per_meal)
    path["Avoided food cost per meal ($)"] = path["Program"].map(food)
    path["Lost federal revenue ($)"] = path["Meals lost"] * path["Revenue per meal ($)"]
    path["Avoided food purchases ($)"] = path["Meals lost"] * path["Avoided food cost per meal ($)"]
    path["Net lost revenue ($)"] = path["Lost federal revenue ($)"] - path["Avoided food purchases ($)"]
    lost = path[path["Net lost revenue ($)"] != 0]
    for program, year, amount in zip(lost["Program"], lost["Fiscal year"], lost["Net lost revenue ($)"]):
        ledger.add(year, LOST_REVENUE, amount, provision_id=PROVISION_ID, provision=PROVISION,
                   program=program, payer=PAYER[program], component=LOST_REIMBURSEMENT)
    return {"path": path, "adjustments": pd.DataFrame(adjustments)}
