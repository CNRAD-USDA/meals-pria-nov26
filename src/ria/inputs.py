"""Loaders for model input files (data/inputs). Each file is read once."""

from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

import pandas as pd

from . import paths


# Registry values the grain-catalog summary was extracted at. The counts in
# grain_catalog_by_type.csv depend on them, so they cannot change without the catalog.
GRAIN_EXTRACT = {
    "s1_grain_added_sugars_limit_g": 10.0,
    "s1_reformulation_max_added_sugars_g": 15.0,
    "s11_oz_eq_columns": ["Grain Eq oz calculated", "Grain Eq oz. (manufacturer noted)"],
    "s11_already_whole_grain_pattern": "100% whole grain",
}


def check_grain_extract(A, scenario: str) -> None:
    """Fail if a registry value the grain-catalog summary depends on has changed."""
    current = {
        "s1_grain_added_sugars_limit_g": A.num("s1_grain_added_sugars_limit_g", scenario),
        "s1_reformulation_max_added_sugars_g": A.num("s1_reformulation_max_added_sugars_g", scenario),
        "s11_oz_eq_columns": list(A.items("s11_oz_eq_columns", scenario)),
        "s11_already_whole_grain_pattern": A.text("s11_already_whole_grain_pattern", scenario),
    }
    changed = {k: v for k, v in current.items() if v != GRAIN_EXTRACT[k]}
    if changed:
        raise ValueError(f"grain_catalog_by_type.csv was extracted at {GRAIN_EXTRACT}; these registry "
                         f"values differ ({scenario}): {changed}. Re-extract from the K-12 grain catalog.")


@dataclass
class Inputs:
    directory: Path = paths.INPUTS_DIR

    @cached_property
    def meals(self) -> pd.DataFrame:
        frame = pd.read_csv(self.directory / "meals.csv", thousands=",")
        if frame["Meals"].isna().any() or (frame["Meals"] <= 0).any():
            raise ValueError("meals.csv must contain positive meal counts")
        return frame

    def meal_count(self, program: str, meal: str) -> float:
        rows = self.meals[self.meals["Program"].eq(program) & self.meals["Meal"].eq(meal)]
        if len(rows) != 1:
            raise KeyError(f"meals.csv has no unique row for {program} {meal}")
        return float(rows["Meals"].iloc[0])

    @cached_property
    def kits_equipment_items(self) -> pd.DataFrame:
        """KITS 2012 equipment items: share of SFAs needing each, unit cost, rule relevance."""
        items = pd.read_csv(self.directory / "kits_equipment_items.csv", dtype=str, keep_default_na=False)
        for col in ("share_needing", "unit_cost"):
            items[col] = items[col].astype(float)
        return items

    @cached_property
    def grain_catalog_by_type(self) -> pd.DataFrame:
        """K-12 grain catalog summarized by grain type: product counts and crediting."""
        frame = pd.read_csv(self.directory / "grain_catalog_by_type.csv")
        counts = [c for c in frame.columns if c not in ("grain_type", "oz_eq_mean")]
        frame[counts] = frame[counts].astype(int)
        if frame["grain_type"].duplicated().any():
            raise ValueError("grain_catalog_by_type.csv has duplicate grain types")
        return frame

    @cached_property
    def reformulation_costs(self) -> pd.DataFrame:
        """FDA/RTI Reformulation Cost Model category totals (2002 dollars).

        Only the columns the model uses are kept (category, UPC and formula counts, and the
        low/mid/high cost totals); the model's sales data and full output are not in the repo."""
        costs = pd.read_csv(self.directory / "reformulation_costs_2002.csv", encoding="utf-8")
        costs.columns = ["Product Category", "UPCs", "Formulas", "Low Cost", "Mid Cost", "High Cost"]
        costs = costs.loc[costs["Product Category"].notna()]
        costs["Product Category"] = costs["Product Category"].astype(str).str.strip()
        numeric = ["UPCs", "Formulas", "Low Cost", "Mid Cost", "High Cost"]
        costs[numeric] = costs[numeric].apply(pd.to_numeric, errors="coerce")
        if costs[numeric].isna().any().any():
            raise ValueError("Reformulation workbook has missing cost or formula values")
        if costs["Product Category"].duplicated().any():
            raise ValueError("Reformulation workbook has duplicate product categories")
        return costs.set_index("Product Category")

    @cached_property
    def icr_burden_hours(self) -> pd.DataFrame:
        return pd.read_csv(self.directory / "icr_burden_hours.csv")

    @cached_property
    def reformulation_category_map(self) -> pd.DataFrame:
        cmap = pd.read_csv(self.directory / "reformulation_category_map.csv").sort_values("order")
        cmap["categories"] = cmap["reformulation_categories"].str.split(";")
        if not cmap["grain_type_prefix"].eq("*").any():
            raise ValueError("reformulation_category_map.csv needs a '*' fallback row")
        return cmap

    @cached_property
    def oews_wages(self) -> pd.DataFrame:
        return pd.read_csv(paths.REFERENCE_DIR / "oews_wages.csv", dtype=str)

    @cached_property
    def wage_growth(self) -> pd.DataFrame:
        return pd.read_csv(paths.REFERENCE_DIR / "atlanta_fed_wage_growth.csv")

    @cached_property
    def school_meal_reimbursements(self) -> pd.DataFrame:
        return pd.read_csv(self.directory / "school_meal_reimbursements.csv")

    @cached_property
    def program_federal_costs(self) -> pd.DataFrame:
        """FY 2025 federal costs and meals for CACFP, SFSP and SMP (FNS national program data)."""
        frame = pd.read_csv(self.directory / "program_federal_costs.csv")
        if (frame[["meals", "federal_usd"]] <= 0).any().any():
            raise ValueError("program_federal_costs.csv must contain positive meals and costs")
        return frame.set_index("program")

    def program_meals(self, program: str) -> float:
        """Baseline (FY 2025) meals of every type for a program."""
        rows = self.meals[self.meals["Program"].eq(program)]
        if rows.empty:
            raise KeyError(f"meals.csv has no rows for {program}")
        return float(rows["Meals"].sum())

    @cached_property
    def whole_grain_pairs(self) -> pd.DataFrame:
        return pd.read_csv(self.directory / "whole_grain_pairs.csv")

    @cached_property
    def ppnap_prices(self) -> pd.DataFrame:
        """USDA ERS Purchase to Plate prices (shared reference data)."""
        return pd.read_csv(paths.REFERENCE_DIR / "ppnap_prices.csv")
