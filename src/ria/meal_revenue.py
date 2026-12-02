"""Federal revenue per meal by program (analysis dollars).

Used by the reimbursement analysis and by the participation switch, which books
the reimbursements lost on meals no longer served. Depends only on the context
(not on model results), so cost components can use it.

NSLP and SBP: SY 2025-26 federal cash payments / meals served (FNS monthly
data), raised by the SY 2026-27 increase in national average payment rates.
Rates are re-indexed to CPI-U Food Away from Home every July, so in constant
October 2026 dollars the SY 2026-27 rate holds in every fiscal year.

CACFP, SFSP and SMP: FY 2025 federal costs / meals (FNS national program data;
these totals include administrative costs), converted with CPI-U Food Away from
Home, the index reimbursement rates follow.
"""

from __future__ import annotations

import pandas as pd

from .context import Context

SCHOOL_MEALS = {"NSLP": "Lunch", "SBP": "Breakfast"}


def school_meal_rates(ctx: Context) -> pd.DataFrame:
    """NSLP and SBP average reimbursement per meal: SY 2025-26 actual and SY 2026-27."""
    data = ctx.inputs.school_meal_reimbursements.set_index("program")
    increase = ctx.A.num("reimb_rate_increase_sy2026_27")
    rows = []
    for program, meal in SCHOOL_MEALS.items():
        r = data.loc[program]
        per_meal = r["cash_payments_usd"] / r["meals"]
        rows.append({"Program": program, "SY 2025-26 meals": r["meals"],
                     "SY 2025-26 cash payments ($)": r["cash_payments_usd"],
                     "SY 2025-26 reimbursement per meal ($)": per_meal,
                     "SY 2026-27 rate increase": increase,
                     "SY 2026-27 reimbursement per meal ($)": per_meal * (1 + increase),
                     "Baseline meals (FY 2025)": ctx.inputs.meal_count(program, meal)})
    return pd.DataFrame(rows)


def revenue_per_meal(ctx: Context) -> pd.DataFrame:
    """Federal revenue per meal for NSLP, SBP, CACFP, SFSP and SMP."""
    A = ctx.A
    rows = [{"Program": p, "Revenue per meal ($)": v, "Basis": "SY 2026-27 average reimbursement per meal"}
            for p, v in school_meal_rates(ctx).set_index("Program")["SY 2026-27 reimbursement per meal ($)"].items()]
    factor = A.prices.factor("CPI_FAFH", "FY2025", A.analysis_basis)
    for program, r in ctx.inputs.program_federal_costs.iterrows():
        rows.append({"Program": program, "Revenue per meal ($)": r["federal_usd"] / r["meals"] * factor,
                     "Basis": f"{r['period']} federal costs per meal ({r['measure'].split(' (')[0].lower()})"})
    return pd.DataFrame(rows)
