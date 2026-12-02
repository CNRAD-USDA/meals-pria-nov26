"""Section 5: ban on deep-fat frying and pre-fried (par-fried) foods.

NSLP: affected lunches switch from fried chicken items to grilled non-breaded
chicken plus (central/high) an added ingredient. CACFP providers are assumed
to make cost-equivalent substitutions, so no CACFP food cost is monetized.
Preparation labor and equipment are cross-cutting estimates.
"""

from __future__ import annotations

import pandas as pd

from ..context import Context, Provision
from ..ledger import FOOD


class Section(Provision):
    id = "5"
    name = "Ban deep-fat frying and pre-fried foods"

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        A = ctx.A
        lunches = ctx.inputs.meal_count("NSLP", "Lunch")
        affected = lunches * A.share("s5_nslp_affected_share", scenario)
        chicken = A.usd("s5_nonfried_chicken_increment", scenario)
        ingredient = A.usd("s5_ingredient_increment", scenario)
        full_cost = affected * (chicken + ingredient)
        schedule = A.schedule("s5_nslp", scenario)
        ledger.add_stream({y: full_cost * s for y, s in schedule.items()}, FOOD, provision_id=self.id,
                          provision=self.name, program="NSLP", component="Non-fried chicken and ingredients")

        cacfp_context = ctx.inputs.meal_count("CACFP", "Lunch") * A.share("s5_cacfp_replacement_meal_share")
        inputs = pd.DataFrame([
            ("NSLP lunches", lunches, "meals per year"),
            ("Affected share", A.share("s5_nslp_affected_share", scenario), "share"),
            ("Affected lunches", affected, "meals per year"),
            ("Chicken substitution increment", chicken, "$ per affected meal"),
            ("Added-ingredient increment", ingredient, "$ per affected meal"),
            ("Price factor (Oct. 2014 to analysis basis)", A.price_factor("s5_nonfried_chicken_increment"), "ratio"),
            ("Full-implementation food cost", full_cost / 1e6, "$M per year"),
            ("CACFP lunches with a replaced item (cost-equivalent; not monetized)", cacfp_context, "meals per year"),
        ], columns=["Input", "Value", "Unit"])
        return {"inputs": inputs}
