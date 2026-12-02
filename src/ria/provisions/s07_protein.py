"""Section 7: prioritize protein foods (meat/meat alternate at breakfast and lunch).

SBP
  * OVS: a grain replaces a fruit/vegetable in a small share of breakfasts.
  * M/MA: in breakfasts without a meat/meat alternate a breakfast sandwich is
    added. Two estimates of the displaced items exist -- (I) muffin + cold
    cereal and (II) muffin + juice. Low uses estimate I, high uses estimate II
    and central is the midpoint of the two (``s7_sbp_pattern_ii_share``).
CACFP / SFSP
  * Added M/MA items (item mix x unit cost) less the displaced fruit, grain
    or vegetable item.
NSLP (Section 7D)
    * Lunch minimum of 2 oz eq meat/meat alternate (grades K-8) and 3 oz eq
        (grades 9-12). Annual food-cost inputs are recorded in
        ``s7_nslp_food_cost_full``, phased in with
    schedule ``s7_nslp`` (effective July 1, 2029: 25% in FY 2029, full from FY 2030).
Food costs only; labor and equipment are cross-cutting.
"""

from __future__ import annotations

import pandas as pd

from ..context import Context, Provision, weighted_cost
from ..ledger import FOOD, OPERATOR, SFA

CACFP_ITEMS = ["eggs", "nut_butter", "sausage", "yogurt", "cheese", "other_meats"]
SFSP_ITEMS = ["breakfast_sandwiches", "cheese", "yogurt", "nut_butter", "eggs", "sausage"]
DISPLACED = ["fruit", "grains", "vegetables"]
NSLP_COMPONENT = "Lunch meat/meat alternate minimum (Section 7D)"


def label(key: str) -> str:
    return key.replace("_", " ").capitalize()


class Section(Provision):
    id = "7"
    name = "Prioritize protein foods"

    def sbp(self, ctx: Context, scenario: str) -> tuple[float, pd.DataFrame]:
        A = ctx.A
        breakfasts = ctx.inputs.meal_count("SBP", "Breakfast")
        ovs = breakfasts * A.share("s7_sbp_ovs_substitution_share", scenario)
        ovs_net = ovs * (A.usd("s7_sbp_ovs_added_grain_cost", scenario)
                         - A.usd("s7_sbp_ovs_displaced_fv_cost", scenario))
        mma = breakfasts * A.share("s7_sbp_mma_affected_share", scenario)
        sandwich, muffin = A.usd("s7_sbp_breakfast_sandwich_cost", scenario), A.usd("s7_sbp_muffin_cost", scenario)
        est_i = sandwich - muffin - A.usd("s7_sbp_cold_cereal_cost", scenario)  # replaces muffin + cereal
        est_ii = sandwich - muffin - A.usd("s7_sbp_juice_cost", scenario)       # replaces muffin + juice
        w = A.share("s7_sbp_pattern_ii_share", scenario)
        per_breakfast = (1 - w) * est_i + w * est_ii
        mma_net = mma * per_breakfast
        detail = pd.DataFrame([
            {"Component": "OVS grain for fruit/vegetable", "Affected breakfasts": ovs,
             "Net cost per breakfast ($)": ovs_net / ovs if ovs else 0.0, "Annual cost ($M)": ovs_net / 1e6},
            {"Component": "M/MA, estimate I (sandwich replaces muffin + cold cereal)", "Affected breakfasts": mma,
             "Net cost per breakfast ($)": est_i, "Annual cost ($M)": mma * est_i / 1e6},
            {"Component": "M/MA, estimate II (sandwich replaces muffin + juice)", "Affected breakfasts": mma,
             "Net cost per breakfast ($)": est_ii, "Annual cost ($M)": mma * est_ii / 1e6},
            {"Component": f"M/MA, applied ({scenario}: weight on estimate II = {w:.2f})", "Affected breakfasts": mma,
             "Net cost per breakfast ($)": per_breakfast, "Annual cost ($M)": mma_net / 1e6},
        ])
        return ovs_net + mma_net, detail

    def provider(self, ctx: Context, scenario: str, program: str, items: list[str],
                 normalize: bool) -> tuple[float, pd.DataFrame]:
        A = ctx.A
        p = program.lower()
        affected = ctx.inputs.meal_count(program, "Breakfast") * A.share(f"s7_{p}_added_mma_share", scenario)
        shares = {label(k): A.share(f"s7_{p}_share_{k}", scenario) for k in items}
        costs = {}
        for k in items:
            if p == "cacfp" and k == "sausage":  # priced per pound in the source
                costs[label(k)] = (A.usd("s7_cacfp_sausage_price_per_lb", scenario)
                                   / A.num("s7_cacfp_sausage_servings_per_lb", scenario))
            else:
                costs[label(k)] = A.usd(f"s7_{p}_cost_{k}", scenario)
        added, added_detail = weighted_cost(affected, shares, costs, normalize=normalize)
        displaced, displaced_detail = weighted_cost(
            affected,
            {label(k): A.share(f"s7_{p}_displaced_share_{k}", scenario) for k in DISPLACED},
            {label(k): A.usd(f"s7_{p}_displaced_cost_{k}", scenario) for k in DISPLACED})
        detail = pd.concat([added_detail.assign(Component="Added M/MA"),
                            displaced_detail.assign(Component="Displaced item (saving)")], ignore_index=True)
        return added - displaced, detail[["Component", *added_detail.columns]]

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        A = ctx.A
        sbp_cost, sbp_detail = self.sbp(ctx, scenario)
        cacfp_cost, cacfp_detail = self.provider(ctx, scenario, "CACFP", CACFP_ITEMS, normalize=False)
        sfsp_cost, sfsp_detail = self.provider(ctx, scenario, "SFSP", SFSP_ITEMS, normalize=True)
        nslp_cost = A.usd("s7_nslp_food_cost_full", scenario)
        full = {"SBP": (sbp_cost, SFA), "CACFP": (cacfp_cost, OPERATOR), "SFSP": (sfsp_cost, OPERATOR),
                "NSLP": (nslp_cost, SFA)}
        for program, (cost, payer) in full.items():
            schedule = A.schedule(f"s7_{program.lower()}", scenario)
            component = NSLP_COMPONENT if program == "NSLP" else "Breakfast meat/meat alternate"
            ledger.add_stream({y: cost * s for y, s in schedule.items()}, FOOD, provision_id=self.id,
                              provision=self.name, program=program, payer=payer, component=component)
        summary = pd.DataFrame([{"Program": k, "Full-implementation food cost ($M)": v[0] / 1e6}
                                for k, v in full.items()])
        return {"full_implementation": summary, "sbp_detail": sbp_detail,
                "cacfp_items": cacfp_detail, "sfsp_items": sfsp_detail}
