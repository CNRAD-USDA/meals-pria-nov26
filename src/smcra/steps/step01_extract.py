"""Step 01 - download and merge NHANES 2015-2016, 2017-2018 and 2021-2023
individual-foods files with demographics, body measures and FPED.

Writes data/processed/nhanes_children.parquet (ages 5-18) and
nhanes_adults.parquet (ages 25+), one row per food item per recall day.
"""

from __future__ import annotations

import logging

import pandas as pd

from .. import config, foods, nhanes

log = logging.getLogger(__name__)

CHILD_COLS = [
    "SEQN", "cycle", "day", "RIDAGEYR", "grade_group", "RIAGENDR", "race_eth",
    "SDMVSTRA", "SDMVPSU", "WTDRD1", "WTDR2D", "food_code", "fndds_description",
    "food_category", "is_school", "is_reimbursable", "is_competitive", "meal_type",
    "is_fried_school", "meal_occasion", "grams", "energy_kcal", "added_sugars_g",
    "whole_grain_g", "refined_grain_g", "juice_cup_eq", "fruit_cup_eq", "total_sugars",
    "sodium_mg", "fat_g", "satfat_g", "BMXBMI", "BPXSY1", "BPXDI1", "weekend",
]
ADULT_COLS = [
    "SEQN", "cycle", "day", "RIDAGEYR", "age_group_adult", "RIAGENDR", "race_eth",
    "SDMVSTRA", "SDMVPSU", "WTDRD1", "WTDR2D", "food_code", "grams", "energy_kcal",
    "added_sugars_g", "whole_grain_g", "juice_cup_eq", "fruit_cup_eq", "sodium_mg",
    "fat_g", "satfat_g", "weekend",
]


def main() -> None:
    config.ensure_dirs()
    fped = {k: nhanes.load_fped(k) for k in sorted(set(config.CYCLE_FPED.values()))}
    fried_codes = pd.read_csv(config.PARAMS_DIR / "fried_food_codes.csv")

    frames = []
    for cyc, label in config.CYCLES.items():
        log.info("Cycle %s (%s)", cyc, label)
        food = nhanes.food_items(cyc)
        cov = nhanes.covariates(cyc)
        df = food.merge(cov.drop(columns="cycle"), on="SEQN", how="left")
        before = len(df)
        df = df.merge(fped[config.CYCLE_FPED[cyc]], on="food_code", how="left")
        matched = df["ADD_SUGARS"].notna().mean()
        log.info("  %d food records; FPED match %.1f%%", before, 100 * matched)
        if matched < 0.95:
            log.warning("  FPED matched only %.1f%% of food records in cycle %s",
                        100 * matched, cyc)
        frames.append(df)
    df = pd.concat(frames, ignore_index=True)

    df = foods.add_school_flags(df)
    df = foods.classify_food_category(df)
    df = foods.add_nutrients(df)
    df = foods.flag_fried(df, fried_codes)
    df["race_eth"] = nhanes.recode_race_eth(df["RIDRETH3"])
    # Weekend = Saturday/Sunday (DRxDAY 1 = Sunday, 7 = Saturday).
    df["weekend"] = df["day_of_week"].isin([1, 7])

    # Reliable recalls only (DRxDRSTZ = 1).
    n0 = df[["SEQN", "day"]].drop_duplicates().shape[0]
    df = df[df["recall_status"] == 1]
    n1 = df[["SEQN", "day"]].drop_duplicates().shape[0]
    log.info("Reliable-recall filter: %d of %d person-days kept", n1, n0)

    log.info("School food records: %d (%.1f%%)", df["is_school"].sum(), 100 * df["is_school"].mean())
    log.info("Categories (school foods): %s",
             df.loc[df["is_school"], "food_category"].value_counts().to_dict())
    log.info("Fried school items: %d", df["is_fried_school"].sum())

    kids = df[df["RIDAGEYR"].between(5, 18)].copy()
    kids["grade_group"] = nhanes.grade_group(kids["RIDAGEYR"])
    kids = kids[CHILD_COLS]
    adults = df[df["RIDAGEYR"] >= 25].copy()
    adults["age_group_adult"] = nhanes.adult_age_group(adults["RIDAGEYR"])
    adults = adults[ADULT_COLS]

    config.save(kids, "nhanes_children")
    config.save(adults, "nhanes_adults")
    log.info("Children: %d food rows, %d children; adults: %d rows, %d adults",
             len(kids), kids["SEQN"].nunique(), len(adults), adults["SEQN"].nunique())


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
