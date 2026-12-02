"""Food-level classification: school source, meal type, policy category,
fried-food flags and FPED-derived nutrient amounts."""

from __future__ import annotations

import logging
import re

import numpy as np
import pandas as pd

from . import config

log = logging.getLogger(__name__)

# DRxFS food source 7 = "Cafeteria in a K-12 school".
FOOD_SOURCE_SCHOOL = 7

# DRx_030Z eating-occasion codes (English and Spanish labels share a meaning).
MEAL_BREAKFAST = (1, 10)            # Breakfast, Desayuno
MEAL_LUNCH = (2, 12, 17)            # Lunch, Comida, Lonche
MEAL_REIMBURSABLE = MEAL_BREAKFAST + MEAL_LUNCH

# FPED composition thresholds (cup-eq per 100 g) separating milk/yogurt
# beverages and cups from mixed dishes with incidental dairy.
# Values are in config/assumptions.csv (section "cost-benefit").
D_MILK_THRESHOLD = config.ASSUMPTIONS.num("cba_milk_fped_threshold")
D_YOGURT_THRESHOLD = config.ASSUMPTIONS.num("cba_yogurt_fped_threshold")
MILK_MAX_GRAIN = config.ASSUMPTIONS.num("cba_milk_max_grain")


def add_school_flags(df: pd.DataFrame) -> pd.DataFrame:
    df = df.copy()
    df["is_school"] = df["food_source"] == FOOD_SOURCE_SCHOOL
    occ = df["meal_occasion"]
    df["meal_type"] = np.select(
        [df["is_school"] & occ.isin(MEAL_BREAKFAST),
         df["is_school"] & occ.isin(MEAL_LUNCH)],
        ["breakfast", "lunch"], default="none")
    df["is_reimbursable"] = df["meal_type"] != "none"
    df["is_competitive"] = df["is_school"] & ~df["is_reimbursable"]
    return df


def classify_food_category(df: pd.DataFrame) -> pd.DataFrame:
    """Policy category: juice, yogurt, grain, milk, other; then school foods
    eaten outside a reimbursable meal become 'competitive' (except juice).

    Order matters: juice and grain are tested before the dairy fallbacks so
    mixed foods with incidental dairy (pizza, cereal with milk) are 'grain'.
    """
    df = df.copy()
    f_total = df["F_TOTAL"].fillna(0)
    f_juice = df["F_JUICE"].fillna(0)
    g_any = df["G_WHOLE"].fillna(0) + df["G_REFINED"].fillna(0)
    d_milk = df["D_MILK"].fillna(0)
    d_yog = df["D_YOGURT"].fillna(0)
    cat = np.select(
        [
            (f_juice > 0) & ((f_total - f_juice) < 0.01),
            d_yog > D_YOGURT_THRESHOLD,
            g_any > 0,
            (d_milk > D_MILK_THRESHOLD) & (g_any < MILK_MAX_GRAIN),
        ],
        ["juice", "yogurt", "grain", "milk"],
        default="other",
    )
    df["food_category"] = cat
    comp = df["is_competitive"] & (df["food_category"] != "juice")
    df.loc[comp, "food_category"] = "competitive"
    return df


def add_nutrients(df: pd.DataFrame) -> pd.DataFrame:
    """Per-item amounts from FPED per-100 g densities and gram weight eaten."""
    df = df.copy()
    g = df["grams"].fillna(0) / 100.0
    df["added_sugars_g"] = df["ADD_SUGARS"] * g * config.TSP_EQ_TO_G_SUGAR
    df["whole_grain_g"] = df["G_WHOLE"] * g * config.G_PER_OZEQ_GRAIN
    df["refined_grain_g"] = df["G_REFINED"] * g * config.G_PER_OZEQ_GRAIN
    df["juice_cup_eq"] = df["F_JUICE"] * g
    df["fruit_cup_eq"] = df["F_TOTAL"] * g
    return df


# ── Fried foods (Scenario IV) ────────────────────────────────────────────────
FRIED_TEXT_PATTERN = re.compile("|".join([
    r"\bfried\b", r"deep.?fried", r"pan.?fried", r"\bfritter\b", r"\bcroquette\b",
    r"\bcorn.?dog\b", r"\bfrench\s+fries?\b", r"\bhash\s*browns?\b",
    r"\bnuggets?\b", r"\btenders?\b", r"\bbreaded\b", r"\btots?\b", r"\bfries\b",
]))


def flag_fried(df: pd.DataFrame, fried_codes: pd.DataFrame) -> pd.DataFrame:
    """Two layers: curated codes (fried_food_codes.csv) and FNDDS description
    text. Codes listed as non-fried or with an exclusion reason are never
    flagged by text."""
    df = df.copy()
    reason = fried_codes["exclusion_reason"].fillna("").astype(str).str.strip()
    is_fried = fried_codes["is_fried"].astype(str).str.upper().eq("TRUE")
    active = set(fried_codes.loc[is_fried & (reason == ""), "food_code"].astype("int64"))
    excluded = set(fried_codes.loc[~is_fried | (reason != ""), "food_code"].astype("int64"))
    by_code = df["food_code"].isin(active)
    by_text = (df["fndds_description"].fillna("").str.lower()
               .str.contains(FRIED_TEXT_PATTERN) & ~df["food_code"].isin(excluded))
    df["is_fried"] = by_code | by_text
    df["is_fried_school"] = df["is_fried"] & df["is_school"]
    return df
