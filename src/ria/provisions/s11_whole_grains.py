"""Section 11: require 100% whole-grain products (NSLP and SBP).

NSLP cost = NSLP lunches x (required 100%-whole-grain share - share already
served) x grain servings per lunch x ounce-equivalents per serving x the
per-ounce-equivalent price premium of 100% whole-grain over refined versions of
lunch grain items.

SBP cost (phase 2 only, schedule ``s11_sbp_required_share``) = SBP breakfasts x
the share of breakfasts with grain items such as breads, rolls, bagels and
pancakes (``s11_sbp_affected_share``) x grain servings per
breakfast x ounce-equivalents per breakfast grain item x the premium for the
breakfast grain categories. The affected share uses APEC IV SY 2022-23 serving-line
analysis. Breakfast grain types are ``s11_breakfast_grain_types``.
The low and high estimates follow NSLP: the low uses the BLS bread premium; the
high prices the SBP meal pattern's 1.8 oz-eq per breakfast and adds the
reformulation of breakfast-only grain products.

Ounce-equivalents per serving: each lunch grain product's crediting in the K-12
grain catalog (calculated with the Food Buying Guide / Exhibit A weight method;
manufacturer-stated where not calculated), averaged by grain type and weighted
by the number of products of each type. The catalog enters as these by-type
counts and means (``data/inputs/grain_catalog_by_type.csv``).

The premium is a weighted average across lunch grain categories (breads and
buns, rolls, tortillas and wraps, bagels, English muffins, pita, crackers,
pretzels). For each category, the gap between a 100% whole-grain and a refined
food comes from USDA ERS Purchase to Plate National Average Prices
(``data/inputs/whole_grain_pairs.csv``). Only directly priced foods ("Links to
FNDDS") are used, because imputed prices ("Links to altEC") can give equal or
reversed gaps that reflect the imputation, not the market. Grams per
ounce-equivalent follow USDA Exhibit A. Categories are weighted by their
number of products in the K-12 grain catalog. Lunch grain types without a
directly priced pair (biscuits, chips, cornbread, croissants, coatings) carry
the weighted average gap. Prices are retail, converted from the 2017/2018
cycle to the analysis basis with CPI-U Food at Home.

Cost function: premium per oz-eq = (100% whole-grain price - refined price)
per gram x grams per oz-eq (USDA Exhibit A: Group A 22 g, e.g. crackers and
hard pretzels; Group B 28 g, e.g. breads, rolls, tortillas, bagels).

High scenario, ounce-equivalents (``s11_oz_eq_per_lunch_method`` = meal_pattern):
2.0 oz-eq of grain per lunch (``s11_meal_pattern_oz_eq_per_lunch``), from the
NSLP meal pattern (grades 9-12 weekly minimum of 10 oz-eq, or about the K-8
weekly maximum, over 5 days), instead of one catalog grain item (about 1.55).

Low scenario (``s11_premium_method`` = bls_bread): the original conversion,
100% whole wheat vs white bread at BLS average retail prices (May 2026), on
the same 28 g (Group B) ounce-equivalent.

High scenario (``s11_whole_grain_reformulation``): manufacturers reformulate
lunch grain products, and breakfast-only grain products (pancakes, waffles,
French toast, muffins) as phase 2 reaches breakfast, to 100% whole grain. Cost = catalog products in lunch grain
types (excluding products already labeled 100% whole grain and products already
reformulated for Section 1) x the FDA/RTI model cost per product
(``ria.reformulation``), as each phase of the requirement takes effect. Like
Section 1, it is a one-time industry cost, counted once. Manufacturers may pass
some of it on to SFAs through prices; that is a transfer, not an added cost, so
it is not also added to food costs.
"""

from __future__ import annotations

import pandas as pd

from .. import reformulation
from ..context import Context, Provision
from ..inputs import check_grain_extract
from ..ledger import FOOD, INDUSTRY, REFORMULATION, SCHOOL_MEALS

GRAMS_PER_LB = 453.592


class Section(Provision):
    id = "11"
    name = "Require 100% whole-grain products"

    def premium(self, ctx: Context, scenario: str,
                grain_types: list[str] | None = None) -> tuple[float, pd.DataFrame, pd.DataFrame]:
        """Weighted per-oz-eq price premium (analysis dollars), category table, pair detail.
        With ``grain_types``, only those catalog types count toward the category weights
        (categories with none of them drop out)."""
        A = ctx.A
        cycle = A.text("s11_ppnap_cycle", scenario)
        methods = set(A.items("s11_ppnap_methods", scenario))
        factor = A.prices.factor(A.text("s11_ppnap_price_index", scenario),
                                 A.text("s11_ppnap_price_basis", scenario), A.analysis_basis)
        prices = ctx.inputs.ppnap_prices
        prices = prices[prices["ppnap_cycle"].eq(cycle)].set_index("food_code")

        pairs = ctx.inputs.whole_grain_pairs.copy()
        for side in ("refined", "whole"):
            codes = pairs[f"{side}_code"]
            missing = sorted(set(codes) - set(prices.index))
            if missing:
                raise KeyError(f"Purchase to Plate {cycle} has no price for food codes {missing}")
            pairs[f"{side}_method"] = codes.map(prices["method_description"])
            pairs[f"{side} ($/100 g)"] = codes.map(prices["price_100g_nominal"])
        bad = pairs[~pairs["refined_method"].isin(methods) | ~pairs["whole_method"].isin(methods)]
        if not bad.empty:
            raise ValueError(f"Whole-grain pairs use imputed prices: {bad['category'].tolist()}")
        pairs["Gap ($/oz-eq)"] = ((pairs["whole ($/100 g)"] - pairs["refined ($/100 g)"])
                                  * pairs["grams_per_oz_eq"] / 100 * factor)

        catalog = ctx.inputs.grain_catalog_by_type.set_index("grain_type")["products"]
        by_cat = pairs.groupby("category", sort=False).agg(
            **{"Pairs": ("whole_code", "size"), "Gap ($/oz-eq)": ("Gap ($/oz-eq)", "mean"),
               "catalog_types": ("catalog_grain_types", "first")})
        keep = set(grain_types) if grain_types is not None else None
        by_cat["Catalog products (weight)"] = by_cat["catalog_types"].map(
            lambda types: int(sum(catalog.get(t.strip(), 0) for t in types.split(";")
                                  if keep is None or t.strip() in keep)))
        if keep is not None:
            by_cat = by_cat[by_cat["Catalog products (weight)"] > 0]
            if by_cat.empty:
                raise ValueError("No whole-grain price category matches the breakfast grain types")
        if (by_cat["Catalog products (weight)"] == 0).any():
            raise ValueError("A whole-grain category matches no grain-catalog products")
        by_cat["Weight"] = by_cat["Catalog products (weight)"] / by_cat["Catalog products (weight)"].sum()
        weighted = float((by_cat["Gap ($/oz-eq)"] * by_cat["Weight"]).sum())
        table = by_cat.drop(columns="catalog_types").reset_index().rename(columns={"category": "Category"})
        detail = pairs[["category", "refined_food", "refined ($/100 g)", "whole_food", "whole ($/100 g)",
                        "grams_per_oz_eq", "Gap ($/oz-eq)"]]
        return weighted, pd.concat([table, pd.DataFrame([{"Category": "Weighted average",
                                                          "Gap ($/oz-eq)": weighted, "Weight": 1.0}])],
                                   ignore_index=True), detail

    @staticmethod
    def bread_premium(ctx: Context, scenario: str) -> float:
        """Low method: BLS whole wheat vs white bread, per Group B ounce-equivalent."""
        A = ctx.A
        per_lb = (A.usd("s11_bls_whole_wheat_bread_price_per_lb", scenario)
                  - A.usd("s11_bls_white_bread_price_per_lb", scenario))
        return per_lb * A.num("s11_grams_per_oz_eq_bread", scenario) / GRAMS_PER_LB

    @staticmethod
    def oz_eq_per_serving(ctx: Context, scenario: str,
                          types_param: str = "s11_lunch_grain_types") -> tuple[float, pd.DataFrame]:
        """Product-weighted ounce-equivalents per grain serving, by grain type (lunch types by default)."""
        A = ctx.A
        check_grain_extract(A, scenario)  # crediting columns are fixed in the extracted means
        cat = ctx.inputs.grain_catalog_by_type
        cat = cat[cat["grain_type"].isin(A.items(types_param, scenario))]
        by_type = pd.DataFrame({"Grain type": cat["grain_type"], "Products": cat["products"],
                                "Products with crediting": cat["oz_eq_products_with_crediting"],
                                "Oz-eq per serving": cat["oz_eq_mean"]})
        if by_type["Products with crediting"].sum() == 0:
            raise ValueError("No ounce-equivalent crediting found for lunch grain products")
        by_type = by_type[by_type["Products with crediting"] > 0].reset_index(drop=True)
        weighted = float((by_type["Oz-eq per serving"] * by_type["Products"]).sum() / by_type["Products"].sum())
        table = pd.concat([by_type, pd.DataFrame([{"Grain type": "Weighted average",
                                                   "Products": by_type["Products"].sum(),
                                                   "Oz-eq per serving": weighted}])], ignore_index=True)
        return weighted, table

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        A = ctx.A
        lunches = ctx.inputs.meal_count("NSLP", "Lunch")
        oz_eq, oz_table = self.oz_eq_per_serving(ctx, scenario)
        oz_method = A.text("s11_oz_eq_per_lunch_method", scenario)
        oz_options = {"catalog": oz_eq * A.num("s11_grain_servings_per_lunch", scenario),
                      "meal_pattern": A.num("s11_meal_pattern_oz_eq_per_lunch", scenario)}
        if oz_method not in oz_options:
            raise ValueError(f"Unknown s11_oz_eq_per_lunch_method {oz_method!r}")
        oz_per_lunch = oz_options[oz_method]
        existing = A.share("s11_existing_whole_grain_share", scenario)
        ppnap, categories, pairs = self.premium(ctx, scenario)
        bread = self.bread_premium(ctx, scenario)
        method = A.text("s11_premium_method", scenario)
        per_oz_eq = {"ppnap_categories": ppnap, "bls_bread": bread}[method]
        rows = []
        for year, required in A.schedule("s11_required_whole_grain_share", scenario).items():
            replaced = max(required - existing, 0.0)
            cost = lunches * replaced * oz_per_lunch * per_oz_eq
            ledger.add(year, FOOD, cost, provision_id=self.id, provision=self.name, program="NSLP",
                       component="100% whole-grain substitution")
            rows.append({"Fiscal year": year, "Required share": required, "Existing share": existing,
                         "Replaced share": replaced, "Affected lunches": lunches * replaced,
                         "Oz-eq per lunch": oz_per_lunch, "Premium ($/oz-eq)": per_oz_eq,
                         "Cost per affected lunch ($)": oz_per_lunch * per_oz_eq, "Food cost ($M)": cost / 1e6})
        methods = pd.DataFrame([
            {"Method": "Purchase to Plate, category-weighted", "Premium ($/oz-eq)": ppnap,
             "Used": method == "ppnap_categories"},
            {"Method": "BLS whole wheat vs white bread", "Premium ($/oz-eq)": bread, "Used": method == "bls_bread"},
        ])
        sbp_rows, sbp_categories, sbp_oz_table = self.sbp(ctx, scenario, ledger, method, oz_method, bread)
        reformulated = self.whole_grain_reformulation(ctx, scenario, ledger)
        return {"stream": pd.DataFrame(rows), "categories": categories, "price_pairs": pairs, "methods": methods,
                "whole_grain_reformulation": reformulated, "oz_eq": oz_table,
                "sbp_stream": sbp_rows, "sbp_categories": sbp_categories, "sbp_oz_eq": sbp_oz_table}

    def sbp(self, ctx: Context, scenario: str, ledger, method: str, oz_method: str,
            bread: float) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Phase 2 at breakfast: SBP breakfasts with breads, rolls, bagels, pancakes and similar items."""
        A = ctx.A
        breakfasts = ctx.inputs.meal_count("SBP", "Breakfast")
        affected = A.share("s11_sbp_affected_share", scenario)
        oz_item, oz_table = self.oz_eq_per_serving(ctx, scenario, "s11_breakfast_grain_types")
        oz_per_breakfast = {"catalog": oz_item * A.num("s11_sbp_grain_servings_per_breakfast", scenario),
                            "meal_pattern": A.num("s11_sbp_meal_pattern_oz_eq_per_breakfast", scenario)}[oz_method]
        ppnap, categories, _ = self.premium(ctx, scenario, A.items("s11_breakfast_grain_types", scenario))
        per_oz_eq = {"ppnap_categories": ppnap, "bls_bread": bread}[method]
        rows = []
        for year, required in A.schedule("s11_sbp_required_share", scenario).items():
            n = breakfasts * affected * required
            cost = n * oz_per_breakfast * per_oz_eq
            ledger.add(year, FOOD, cost, provision_id=self.id, provision=self.name, program="SBP",
                       component="100% whole-grain substitution (breakfast)")
            rows.append({"Fiscal year": year, "Required share": required, "Affected share": affected,
                         "Affected breakfasts": n, "Oz-eq per breakfast": oz_per_breakfast,
                         "Premium ($/oz-eq)": per_oz_eq, "Cost per affected breakfast ($)": oz_per_breakfast * per_oz_eq,
                         "Food cost ($M)": cost / 1e6})
        return pd.DataFrame(rows), categories, oz_table

    def whole_grain_reformulation(self, ctx: Context, scenario: str, ledger) -> pd.DataFrame:
        """High scenario: one-time industry cost of reformulating lunch grain products to 100% whole grain."""
        A = ctx.A
        if not A.value("s11_whole_grain_reformulation", scenario):
            return pd.DataFrame([{"Scenario": scenario, "Included": False, "Products": 0, "Formulas": 0.0,
                                  "Total ($M)": 0.0}])
        check_grain_extract(A, scenario)
        cat = ctx.inputs.grain_catalog_by_type
        lunch_types = A.items("s11_lunch_grain_types", scenario)
        breakfast_only = [t for t in A.items("s11_breakfast_grain_types", scenario) if t not in lunch_types]
        groups = {"lunch": (lunch_types, "s11_required_whole_grain_share"),
                  "breakfast": (breakfast_only, "s11_sbp_required_share")}
        lunch = cat[cat["grain_type"].isin(lunch_types + breakfast_only)]
        # candidates exclude products already labeled 100% whole grain and products already
        # reformulated for the Section 1 added-sugars limit (not counted twice)
        products = lunch[lunch["whole_grain_reformulation_candidates"] > 0]
        counts = products["whole_grain_reformulation_candidates"]
        unit = reformulation.unit_costs(ctx, scenario, products["grain_type"])
        per_type = pd.Series((unit["Cost per product ($)"] * counts).to_numpy(), index=products["grain_type"].to_numpy())
        total = float(per_type.sum())
        for types, schedule_name in groups.values():
            group_total = float(per_type[per_type.index.isin(types)].sum())
            schedule = A.schedule(schedule_name, scenario)
            previous, final = 0.0, max(schedule.values())
            for year, required in schedule.items():
                share = max(required - previous, 0.0) / final
                previous = max(previous, required)
                ledger.add(year, REFORMULATION, group_total * share, provision_id=self.id, provision=self.name,
                           program=SCHOOL_MEALS, payer=INDUSTRY,
                           component="Grain product reformulation to 100% whole grain")
        return pd.DataFrame([{"Scenario": scenario, "Included": True, "Products": int(counts.sum()),
                              "Breakfast-only products": int(products.loc[products["grain_type"].isin(breakfast_only),
                                                                          "whole_grain_reformulation_candidates"].sum()),
                              "Already 100% whole grain (excluded)": int(lunch["already_whole_grain"].sum()),
                              "Formulas": float((unit["Formulas per product"] * counts).sum()),
                              "Cost per formula ($)": (float((unit["Cost per formula ($, 2002)"] * counts).sum()
                                                             / counts.sum()) * reformulation.price_factor(ctx)
                                                       if counts.sum() else float("nan")),
                              "Total ($M)": total / 1e6}])
