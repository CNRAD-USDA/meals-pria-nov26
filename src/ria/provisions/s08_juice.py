"""Section 8: juice. Replaced juice servings become whole fruit or milk
(milk share: none / 10% / 20% for low / central / high)."""

from __future__ import annotations

import pandas as pd

from ..context import Context, Provision
from ..ledger import FOOD, OPERATOR, SFA

PROGRAMS = {"NSLP": ("s8_nslp_sbp", SFA), "SBP": ("s8_nslp_sbp", SFA),
            "CACFP": ("s8_cacfp_sfsp", OPERATOR), "SFSP": ("s8_cacfp_sfsp", OPERATOR)}


class Section(Provision):
    id = "8"
    name = "Juice"

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        A = ctx.A
        fruit_share = 1 - A.share("s8_milk_replacement_share", scenario)
        fruit = A.usd("s8_fruit_cost_difference", scenario)
        milk = A.usd("s8_milk_cost_difference", scenario)
        per_serving = fruit_share * fruit + (1 - fruit_share) * milk
        rows = []
        for program, (schedule_name, payer) in PROGRAMS.items():
            servings = A.num(f"s8_replaced_servings_{program.lower()}", scenario)
            full = servings * per_serving
            ledger.add_stream({y: full * s for y, s in A.schedule(schedule_name, scenario).items()}, FOOD,
                              provision_id=self.id, provision=self.name, program=program, payer=payer,
                              component="Fruit/milk replacing juice")
            rows.append({"Program": program, "Juice servings replaced": servings,
                         "Fruit ($/serving)": fruit, "Milk ($/serving)": milk,
                         "Weighted ($/serving)": per_serving, "Full-implementation cost ($M)": full / 1e6})
        return {"full_implementation": pd.DataFrame(rows)}
