"""One-time administrative cost of updating menu-planning and nutrient-analysis
software for the new standards.

USDA-approved nutrient-analysis vendors deliver rule updates within existing
subscriptions (an allowable cost already in the baseline), so the incremental
cost is SFA staff time: loading and verifying added-sugars and whole-grain
product data, re-analyzing recipes and menu cycles, and training. Hours per SFA
(three components, low/central/high) x the fully loaded program-staff wage used
for the ICR estimate, for every SFA in scope, in ``software_fiscal_year``.
Reported as an administrative cost.
"""

from __future__ import annotations

import pandas as pd

from ..context import Context
from ..ledger import ADMIN, SCHOOL_MEALS, SFA
from .admin import program_staff_wage

NAME = "Menu-planning and nutrient-analysis software update"
COMPONENTS = {"software_hours_database": "Product data entry and verification",
              "software_hours_menu_reanalysis": "Recipe and menu-cycle re-analysis",
              "software_hours_training": "Staff training"}


def run(ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
    A = ctx.A
    scope = A.text("software_sfa_scope", scenario)
    sfas = A.num({"all": "sfa_count_all", "public": "sfa_count_public"}[scope])
    wage = program_staff_wage(ctx, scenario)
    year = int(A.num("software_fiscal_year", scenario))
    rows = []
    for pid, label in COMPONENTS.items():
        hours = A.num(pid, scenario)
        cost = hours * wage * sfas
        for y in ctx.years:
            ledger.add(y, ADMIN, cost if y == year else 0.0, provision_id="software", provision=NAME,
                       program=SCHOOL_MEALS, payer=SFA, component=f"Software update: {label.lower()}")
        rows.append({"Component": label, "Hours per SFA": hours, "Cost per SFA ($)": hours * wage,
                     "National cost ($M)": cost / 1e6})
    detail = pd.DataFrame(rows)
    summary = pd.DataFrame([{"Scenario": scenario, "SFAs": sfas, "SFA scope": scope,
                             "Loaded hourly wage ($)": wage, "Hours per SFA": detail["Hours per SFA"].sum(),
                             "Cost per SFA ($)": detail["Cost per SFA ($)"].sum(), "Fiscal year": year,
                             "Total ($M)": detail["National cost ($M)"].sum()}])
    return {"inputs": summary, "components": detail}
