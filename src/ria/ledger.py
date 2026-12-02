"""The cost ledger: one tidy table every model component writes to.

Each row is an incremental cost (negative = saving) in constant analysis-basis
dollars for one scenario, fiscal year, cost category, provision and program.
All reporting tables and the cost-benefit bridge are pivots of this table, so
a cost can never appear in a total without appearing in its detail table.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
import pandas as pd

# Cost categories, in reporting order.
FOOD = "Food"
LOST_REVENUE = "Lost revenue"   # Smart Snacks (net of avoided food) and reimbursements lost to lower participation
LABOR = "Labor"
EQUIPMENT = "Equipment and supplies"
ADMIN = "Administrative (recordkeeping, reporting and software updates)"
REFORMULATION = "Product reformulation (industry)"
CATEGORIES = [FOOD, LOST_REVENUE, LABOR, EQUIPMENT, ADMIN, REFORMULATION]

# Who bears the cost.
SFA, STATE, OPERATOR, HOUSEHOLD, INDUSTRY = (
    "School food authorities", "State agencies", "CACFP/SFSP/SMP operators", "Households", "Industry")

# Program labels. Lines shared by NSLP and SBP use SCHOOL_MEALS (or COMPETITIVE_FOODS);
# the reimbursement analysis splits them between the two programs by meals.
SCHOOL_MEALS = "NSLP/SBP"
COMPETITIVE_FOODS = "NSLP/SBP (competitive foods)"
ALL_PROGRAMS = "All"

COLUMNS = ["scenario", "fiscal_year", "category", "provision_id", "provision", "program",
           "payer", "component", "cost_usd"]


@dataclass
class Ledger:
    """Accumulates cost lines for one scenario."""
    scenario: str
    rows: list[dict] = field(default_factory=list)

    def add(self, fiscal_year: int, category: str, cost_usd: float, *, provision_id: str = "",
            provision: str = "", program: str = ALL_PROGRAMS, payer: str = SFA, component: str = "") -> None:
        if category not in CATEGORIES:
            raise ValueError(f"Unknown cost category {category!r}")
        self.rows.append(dict(scenario=self.scenario, fiscal_year=int(fiscal_year), category=category,
                              provision_id=str(provision_id), provision=provision, program=program,
                              payer=payer, component=component, cost_usd=float(cost_usd)))

    def add_stream(self, stream: dict[int, float], category: str, **labels) -> None:
        for year, cost in stream.items():
            self.add(year, category, cost, **labels)

    def frame(self) -> pd.DataFrame:
        return pd.DataFrame(self.rows, columns=COLUMNS)


# ── discounting (OMB Circular A-4) ───────────────────────────────────────────
def discount_factors(years, rate: float, base_year: int) -> np.ndarray:
    years = np.asarray(years, dtype=float)
    return 1.0 / (1.0 + rate) ** (years - base_year)


def present_value(years, costs, rate: float, base_year: int) -> float:
    return float(np.sum(np.asarray(costs, dtype=float) * discount_factors(years, rate, base_year)))


def annualized(years, costs, rate: float, base_year: int) -> float:
    """Constant annual amount over the same years with the same present value."""
    years = np.asarray(years)
    pv = present_value(years, costs, rate, base_year)
    annuity_pv = float(np.sum(discount_factors(years, rate, base_year)))
    return pv / annuity_pv
