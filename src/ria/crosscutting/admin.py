"""Administrative (information collection) costs.

Cost = change in annual burden hours (ICR, RIA Table 9) x fully loaded wage.
  * Program staff (State agencies, SFAs, program operators): BLS OEWS May 2025
    hourly mean wage for Food Service Managers (11-9051) in Educational
    Services, Local Government Owned (611003), grown to the analysis month with
    Atlanta Fed median wage growth, x the loading multiplier.
  * Households: federal minimum wage x the household loading multiplier.
Burden hours are scaled by ``admin_icr_hours_scale`` (1 in the central
estimate). The annual burden applies every year from ``admin_start_fy``.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .. import paths
from ..context import Context
from ..ledger import ADMIN, HOUSEHOLD, OPERATOR, SFA, STATE

NAME = "Information collection burden"
PAYERS = {"State agencies": STATE, "School food authorities": SFA, "Program operators": OPERATOR,
          "Households": HOUSEHOLD}


def oews_wage(ctx: Context) -> tuple[float, str]:
    wages = ctx.inputs.oews_wages
    soc, ind = ctx.A.text("admin_oews_soc_code"), ctx.A.text("admin_oews_industry_code").split(".")[0]
    row = wages[wages["soc_code"].eq(soc) & wages["industry_code"].eq(ind)]
    if len(row) != 1:
        raise KeyError(f"oews_wages.csv needs one row for SOC {soc}, industry {ind}")
    return float(row["hourly_mean_wage"].iloc[0]), str(row["period"].iloc[0])


def wage_growth(start: str, end: str, series: pd.DataFrame | None = None) -> tuple[float, pd.DataFrame]:
    """Cumulative growth from ``start`` to ``end`` (YYYY-MM), compounding each
    month's year-over-year median wage growth for one twelfth of a year.

    Missing months (the Atlanta Fed published no value for October 2025 or
    October 2026) are filled by linear interpolation between neighbours, or by
    carrying the last published value forward at the end of the series.
    """
    if series is None:
        series = pd.read_csv(paths.REFERENCE_DIR / "atlanta_fed_wage_growth.csv")
    series = series.copy()
    series["period"] = pd.PeriodIndex(series["period"], freq="M")
    months = pd.period_range(pd.Period(start, "M") + 1, pd.Period(end, "M"), freq="M")
    s = series.set_index("period")["median_wage_growth_pct"].reindex(
        pd.period_range(series["period"].min(), max(series["period"].max(), months[-1]), freq="M"))
    filled = s.interpolate(limit_area="inside").ffill()
    used = pd.DataFrame({"Month": months.astype(str), "Published (%)": s.reindex(months).to_numpy(),
                         "Used (%)": filled.reindex(months).to_numpy()})
    if used["Used (%)"].isna().any():
        raise ValueError("Wage-growth series does not cover the required months")
    factor = float(np.prod((1 + used["Used (%)"] / 100) ** (1 / 12)))
    return factor, used


def program_staff_wage(ctx: Context, scenario: str) -> float:
    """Fully loaded hourly wage of SFA/State/operator staff in the analysis
    price basis (also used for the software-update estimate)."""
    base_wage, wage_period = oews_wage(ctx)
    growth, _ = wage_growth(wage_period, ctx.A.text("admin_wage_growth_end_period"), ctx.inputs.wage_growth)
    return base_wage * growth * ctx.A.num("admin_loaded_wage_multiplier", scenario)


def run(ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
    A = ctx.A
    load = A.num("admin_loaded_wage_multiplier", scenario)
    base_wage, wage_period = oews_wage(ctx)
    growth, months = wage_growth(wage_period, A.text("admin_wage_growth_end_period"), ctx.inputs.wage_growth)
    wages = {"program_staff": program_staff_wage(ctx, scenario),
             "household": A.num("admin_household_wage", scenario)
             * A.num("admin_household_loaded_wage_multiplier", scenario)}
    start = int(A.num("admin_start_fy", scenario))
    hours = ctx.inputs.icr_burden_hours.copy()
    scale = A.num("admin_icr_hours_scale", scenario)
    hours["burden_hours_change"] = hours["burden_hours_change"] * scale
    hours["Loaded hourly wage ($)"] = hours["wage_basis"].map(wages)
    if hours["Loaded hourly wage ($)"].isna().any():
        raise ValueError("icr_burden_hours.csv has an unknown wage_basis")
    hours["Annual cost ($)"] = hours["burden_hours_change"] * hours["Loaded hourly wage ($)"]
    for r in hours.itertuples():
        for y in ctx.years:
            ledger.add(y, ADMIN, r[-1] if y >= start else 0.0, provision_id="admin", provision=NAME,
                       program=r.program, payer=PAYERS[r.respondent], component="Reporting and recordkeeping (ICR)")
    wage_table = pd.DataFrame([
        ("OEWS hourly mean wage, 11-9051, industry 611003", wage_period, base_wage),
        (f"Median wage growth factor, {wage_period} to {A.text('admin_wage_growth_end_period')}", "", growth),
        ("Wage at analysis basis", A.text("admin_wage_growth_end_period"), base_wage * growth),
        ("Loading multiplier, program staff", "", load),
        ("Fully loaded wage, program staff", "", wages["program_staff"]),
        ("Federal minimum wage", "", A.num("admin_household_wage", scenario)),
        ("Fully loaded wage, households", "", wages["household"]),
        ("Loading multiplier, households", "", A.num("admin_household_loaded_wage_multiplier", scenario)),
        ("Burden-hour scale", "", scale),
    ], columns=["Item", "Period", "Value"])
    table = hours.rename(columns={"respondent": "Respondents", "program": "Program",
                                  "burden_hours_change": "Change in burden hours"}).drop(columns="wage_basis")
    return {"burden": table, "wage_derivation": wage_table, "wage_growth_months": months}
