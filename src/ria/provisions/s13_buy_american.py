"""Section 13: Buy American.

Alternative A retains the 10% non-domestic cap instead of the scheduled 8%
(SY 2028-29) and 5% (SY 2031-32) caps, avoiding food-cost increases.
Alternative B eliminates the cap: the same food savings plus avoided
cap-tracking recordkeeping. Only the selected alternative
(``s13_selected_alternative``) enters the cost ledger; recordkeeping savings
are administrative, not food.
"""

from __future__ import annotations

import pandas as pd

from ..context import Context, Provision
from ..ledger import ADMIN, FOOD


class Section(Provision):
    id = "13"
    name = "Buy American"

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        A = ctx.A
        first_share = A.share("s13_july_first_year_share", scenario)

        def share(year: int, effective: int) -> float:
            return 0.0 if year < effective else (first_share if year == effective else 1.0)

        save_8 = A.usd("s13_savings_after_8pct_cap", scenario)
        save_5_increment = A.usd("s13_savings_after_5pct_cap", scenario) - save_8
        admin = A.usd("s13_alt_b_admin_savings", scenario)
        eff_8, eff_5 = (int(A.num(p, scenario)) for p in ("s13_8pct_cap_effective_fy", "s13_5pct_cap_effective_fy"))
        selected = A.text("s13_selected_alternative", scenario)

        rows = []
        for year in ctx.years:
            food = save_8 * share(year, eff_8) + save_5_increment * share(year, eff_5)
            for alt, admin_saving in (("A", 0.0), ("B", admin)):
                rows.append({"Fiscal year": year, "Alternative": alt, "Food savings ($M)": food / 1e6,
                             "Recordkeeping savings ($M)": admin_saving / 1e6,
                             "Net cost ($M)": -(food + admin_saving) / 1e6})
            ledger.add(year, FOOD, -food, provision_id=self.id, provision=self.name,
                       component=f"Alternative {selected}: avoided cap reductions")
            if selected == "B":
                ledger.add(year, ADMIN, -admin, provision_id=self.id, provision=self.name,
                           component="Alternative B: cap-tracking recordkeeping eliminated")
        return {"alternatives": pd.DataFrame(rows)}
