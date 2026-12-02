"""Section 1: added-sugars limits for grain items.

Food substitution costs are not monetized (the RIA finds no consistent price
direction); preparation labor is in the cross-cutting labor estimate. This
module validates the grain catalog against the RIA narrative and estimates
one-time manufacturer reformulation costs. The catalog enters as product counts
by grain type (``data/inputs/grain_catalog_by_type.csv``).

Reformulation uses the FDA/RTI Reformulation Cost Model (2002 dollars). The
model was run for every formula in each food category (100 percent of the
category affected), so its category totals describe the whole food sector.
Costs in the model are linear in the number of formulas: each cost type is a
per-formula unit cost times formulas. The model is therefore used for its
cost per formula (category total / category formulas; identical across
categories in this run), applied only to the catalog products expected to be
reformulated:

* above the proposed 10 g limit and below the 15 g reformulation ceiling
  (items at or above it are assumed to be replaced rather than reformulated);
* excluding breakfast cereals, which keep the baseline 6 g per dry ounce limit;
* converted from products to formulas with the model's formulas-per-UPC ratio
  for the matched categories (size and flavor variants share a formula).

Manufacturers are likely to pass reformulation costs on to buyers (SFAs,
distributors, consumers) through prices. The cost is counted once, as an
industry cost, and not again in food costs.
"""

from __future__ import annotations

import pandas as pd

from .. import reformulation
from ..context import Context, Provision
from ..inputs import check_grain_extract
from ..ledger import INDUSTRY, REFORMULATION, SCHOOL_MEALS


class Section(Provision):
    id = "1"
    name = "Added sugars limits: grains"

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        A = ctx.A
        limit = A.num("s1_grain_added_sugars_limit_g", scenario)
        ceiling = A.num("s1_reformulation_max_added_sugars_g", scenario)
        if ceiling <= limit:
            raise ValueError("Reformulation ceiling must exceed the added-sugars limit")
        check_grain_extract(A, scenario)
        cat = ctx.inputs.grain_catalog_by_type
        n, n_ok = int(cat["products"].sum()), int(cat["flag_meets_limit"].sum())

        validation = pd.DataFrame([
            ("Catalog items", A.num("s1_narrative_catalog_items"), n),
            ("Items meeting the limit", A.num("s1_narrative_items_meeting_limit"), n_ok),
            ("Share individually wrapped, items meeting the limit",
             A.num("s1_narrative_compliant_wrapped_share"), cat["wrapped_flag_meets_limit"].sum() / n_ok),
            ("Share individually wrapped, items above the limit",
             A.num("s1_narrative_noncompliant_wrapped_share"), cat["wrapped_flag_above_limit"].sum() / (n - n_ok)),
        ], columns=["Measure", "RIA narrative", "Catalog"])
        validation["Matches"] = (validation["RIA narrative"] - validation["Catalog"]).abs() <= 0.005

        by_type = pd.DataFrame({"Grain Type": cat["grain_type"], "Items": cat["products"],
                                "Meeting limit": cat["flag_meets_limit"]})
        by_type["Above limit"] = by_type["Items"] - by_type["Meeting limit"]
        by_type["Share meeting limit"] = by_type["Meeting limit"] / by_type["Items"]

        # ── one-time reformulation (industry) ────────────────────────────────
        column = A.text("s1_reformulation_cost_column", scenario)
        factor = reformulation.price_factor(ctx)
        excluded = set(A.items("s1_reformulation_excluded_grain_types", scenario))
        per_formula = bool(A.value("s1_reformulation_per_formula", scenario))
        in_range = cat["sugars_between_limit_and_ceiling"]
        is_excluded = cat["grain_type"].isin(excluded)
        affected = (cat.loc[in_range.gt(0) & ~is_excluded, ["grain_type", "sugars_between_limit_and_ceiling"]]
                    .rename(columns={"grain_type": "Grain Type", "sugars_between_limit_and_ceiling": "Products"}))
        affected = affected.join(reformulation.unit_costs(ctx, scenario, affected["Grain Type"],
                                                          per_formula=per_formula))
        affected["Cost ($)"] = affected["Products"] * affected["Cost per product ($)"]
        total = float(affected["Cost ($)"].sum())
        ledger.add(int(A.num("s1_reformulation_fiscal_year")), REFORMULATION, total,
                   provision_id=self.id, provision=self.name, program=SCHOOL_MEALS, payer=INDUSTRY,
                   component="Grain product reformulation")

        products = int(affected["Products"].sum())
        per_formula_2002 = (float((affected["Cost per formula ($, 2002)"] * affected["Products"]).sum() / products)
                            if products else float("nan"))  # no affected products: no cost, no average
        summary = pd.DataFrame([{
            "Scenario": scenario, "Limit (g)": limit, "Reformulation ceiling (g)": ceiling,
            "Catalog items": n, "Items meeting limit": int(cat["sugars_at_or_below_limit"].sum()),
            "Items between limit and ceiling": int(in_range.sum()),
            "Excluded breakfast cereals": int(in_range[is_excluded].sum()),
            "Products reformulated": products,
            "Formulas reformulated": float((affected["Formulas per product"] * affected["Products"]).sum()),
            "Items at/above ceiling (replaced)": int(cat["sugars_at_or_above_ceiling"].sum()),
            "Missing added-sugars value": int(cat["sugars_missing"].sum()),
            "Cost column": column,
            "Cost per formula ($, 2002)": per_formula_2002,
            "Price factor (2002 to analysis basis)": factor,
            "Cost per formula ($)": per_formula_2002 * factor,
            "Total reformulation cost ($M)": total / 1e6,
        }])
        detail = affected[["Grain Type", "Products", "Matched categories", "Cost per formula ($, 2002)",
                           "Formulas per product", "Cost per product ($)", "Cost ($)"]].reset_index(drop=True)
        return {"validation": validation, "by_grain_type": by_type,
                "reformulation_summary": summary, "reformulation_items": detail}
