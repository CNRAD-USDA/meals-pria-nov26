"""Section 6: real foods for Smart Snacks.

The net cost is lost competitive-food profit: the gross revenue loss per
student times the profit margin (the rest of the lost revenue is offset by
avoided food purchases). Revenue rebounds by a fixed increment each school year
down to a persistent floor (zero floor in the low scenario). Reported as its own
cost category (lost revenue), separate from food costs.

The loss runs by school year from July 1 of the effective school year. A fiscal
year (October-September) holds the last nine months of the school year that
started the July before and the first three months of the one that starts in its
July, so the first fiscal year carries 25% of the first school-year loss, the
same phase-in the other provisions' schedules use.
"""

from __future__ import annotations

import pandas as pd

from ..context import Context, Provision
from ..ledger import COMPETITIVE_FOODS, LOST_REVENUE


class Section(Provision):
    id = "6"
    name = "Real foods for Smart Snacks"

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        A = ctx.A
        start = int(A.num("s6_effective_fy", scenario))
        students = A.num("s6_affected_students", scenario)
        loss_per_student = A.usd("s6_revenue_loss_per_student", scenario)
        margin = A.share("s6_profit_margin", scenario)
        rebound = A.share("s6_rebound_increment", scenario)
        floor = A.share("s6_persistent_loss_share", scenario)
        first_fy = A.share("s6_first_fy_share", scenario)

        def school_year_loss(k: int) -> float:
            """Share of the first school-year loss in school year k (0 = the effective year)."""
            return 0.0 if k < 0 else max(floor, 1 - rebound * k)

        gross_first_year = students * loss_per_student
        rows = []
        for year in ctx.years:
            # school year starting in this FY's July (k = year - start) and the one before it
            remaining = (first_fy * school_year_loss(year - start)
                         + (1 - first_fy) * school_year_loss(year - start - 1))
            net = gross_first_year * margin * remaining
            ledger.add(year, LOST_REVENUE, net, provision_id=self.id, provision=self.name,
                       program=COMPETITIVE_FOODS, component="Net competitive-food revenue loss")
            rows.append({"Fiscal year": year, "Remaining loss share": remaining,
                         "Gross revenue loss ($M)": gross_first_year * remaining / 1e6,
                         "Avoided food purchases ($M)": gross_first_year * (1 - margin) * remaining / 1e6,
                         "Net cost ($M)": net / 1e6})
        summary = pd.DataFrame([{
            "Scenario": scenario, "Affected students": students,
            "Affected SFAs": A.num("s6_affected_sfas", scenario),
            "Revenue loss per student ($)": loss_per_student, "Profit margin": margin,
            "Rebound per year": rebound, "Persistent loss share": floor,
            "First-year net cost ($M)": gross_first_year * margin / 1e6,
        }])
        return {"summary": summary, "stream": pd.DataFrame(rows)}
