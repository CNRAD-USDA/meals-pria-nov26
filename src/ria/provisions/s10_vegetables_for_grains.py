"""Section 10: allow vegetables to substitute for grains.

SNMCS item costs for a vegetable and a grain item are about equal, so the
substitution itself changes no food cost. But under Section 11 a grain item now
carries the 100% whole-grain premium, and SFAs can avoid that premium on the
days they serve a vegetable in place of the grain. The offset is therefore a
share of the Section 11 food cost, by program and fiscal year:

    offset = - Section 11 food cost x (school days - grain days) / school days

with grain days per week from ``s10_grain_days_per_week_nslp`` (3 / 3.5 / 4,
i.e. 2 / 1.5 / 1 vegetable days for low / central / high) and
``s10_grain_days_per_week_sbp`` (4 / 4.5 / 5, i.e. 1 / 0.5 / 0 vegetable days).
More vegetable days is the low-cost case. Section 1 and 11 preparation labor is
not offset, and the Section 11 industry reformulation cost is unchanged.
Must run after Section 11, whose food lines it reads from the ledger.
"""

from __future__ import annotations

import pandas as pd

from ..context import Context, Provision
from ..ledger import FOOD

PROGRAMS = {"NSLP": "s10_grain_days_per_week_nslp", "SBP": "s10_grain_days_per_week_sbp"}


class Section(Provision):
    id = "10"
    name = "Allow vegetables to substitute for grains"

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        A = ctx.A
        days = A.num("s10_school_days_per_week", scenario)
        s11 = pd.DataFrame([r for r in ledger.rows if r["provision_id"] == "11" and r["category"] == FOOD])
        if s11.empty:
            raise ValueError("Section 10 must run after Section 11 (no Section 11 food lines in the ledger)")
        rows = []
        for program, param in PROGRAMS.items():
            grain_days = A.num(param, scenario)
            if not 0 <= grain_days <= days:
                raise ValueError(f"{param} must be between 0 and {days:g}")
            share = (days - grain_days) / days
            cost = s11[s11["program"].eq(program)].groupby("fiscal_year")["cost_usd"].sum()
            for year in ctx.years:
                base = float(cost.get(year, 0.0))
                offset = -base * share
                if offset:
                    ledger.add(year, FOOD, offset, provision_id=self.id, provision=self.name, program=program,
                               component="Vegetables in place of grains: whole-grain premium avoided")
                rows.append({"Program": program, "Fiscal year": year, "Grain days per week": grain_days,
                             "Vegetable days per week": days - grain_days, "Share of meals substituted": share,
                             "Section 11 food cost ($M)": base / 1e6, "Offset ($M)": offset / 1e6})
        return {"stream": pd.DataFrame(rows)}
