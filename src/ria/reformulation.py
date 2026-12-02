"""FDA/RTI Reformulation Cost Model: cost per reformulated product.

The category totals (``data/inputs/reformulation_costs_2002.csv``) are model output for
every formula in each food category, in 2002 dollars. Costs are linear in the
number of formulas, so the model is used only for its cost per formula
(category total / category formulas), converted to formulas per product with
the model's formulas-per-UPC ratio and to the analysis price basis with CPI-U.
Used by Section 1 (added-sugars limit) and the Section 11 high estimate
(reformulation to 100% whole grain). Both are one-time industry costs.
"""

from __future__ import annotations

import pandas as pd

from .context import Context

def categories(grain_type: str, available: pd.Index, category_map: pd.DataFrame) -> list[str]:
    """Workbook categories for a catalog grain type: the first prefix match in
    ``data/inputs/reformulation_category_map.csv`` (the ``*`` row is the fallback)."""
    text = str(grain_type).strip().casefold()
    fallback = category_map.loc[category_map["grain_type_prefix"].eq("*"), "categories"].iloc[0]
    for prefix, cats in zip(category_map["grain_type_prefix"], category_map["categories"]):
        if prefix != "*" and text.startswith(prefix):
            found = [c for c in cats if c in available]
            return found or fallback
    return fallback


def price_factor(ctx: Context) -> float:
    A = ctx.A
    return A.prices.factor(A.text("s1_reformulation_price_index"),
                           A.text("s1_reformulation_source_price_basis"), A.analysis_basis)


def unit_costs(ctx: Context, scenario: str, grain_types: pd.Series, per_formula: bool = True) -> pd.DataFrame:
    """Per-product reformulation cost (analysis dollars) for each catalog grain type."""
    costs = ctx.inputs.reformulation_costs
    column = ctx.A.text("s1_reformulation_cost_column", scenario)
    cmap = ctx.inputs.reformulation_category_map
    matched = grain_types.map(lambda g: categories(g, costs.index, cmap))
    out = pd.DataFrame(index=grain_types.index)
    out["Matched categories"] = matched.map(" | ".join)
    # .astype(float): with no affected products an empty map would keep a string dtype
    out["Cost per formula ($, 2002)"] = matched.map(
        lambda cats: costs.loc[cats, column].sum() / costs.loc[cats, "Formulas"].sum()).astype(float)
    out["Formulas per product"] = (matched.map(
        lambda cats: costs.loc[cats, "Formulas"].sum() / costs.loc[cats, "UPCs"].sum()).astype(float)
        if per_formula else 1.0)
    out["Cost per product ($)"] = (out["Cost per formula ($, 2002)"] * price_factor(ctx)
                                   * out["Formulas per product"])
    return out
