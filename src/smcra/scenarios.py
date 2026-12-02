"""Policy scenarios: per-food-item dietary changes and their stratum means.

Sign convention for every ``delta_*`` column: positive = the change in the
health-beneficial direction, i.e. a REDUCTION in added sugars, juice,
saturated fat, total fat and energy, and an INCREASE in whole grains and
fruit. ``delta_procmeat_g`` and ``delta_yogurt_g`` are grams ADDED (Scenario V);
for H a negative ``delta_satfat_g`` is an increase in saturated fat.

Scenarios (IDs are constants in config.py)
---------
I    Added-sugars limits. Applied in three steps to school foods:
     1. grain items in reimbursable meals: at most 10 g added sugars per item;
     2. competitive (non-meal) school foods: at most 5 g per item;
     3. weekly meal limits: added sugars below 8% of breakfast calories and 5%
        of lunch calories. Milk and yogurt sugars count toward the limit but
        are never reduced; any excess is removed proportionally from the
        remaining items' added sugars (floored at zero).
     NHANES has one or two recall days per child, so the weekly average cannot
     be observed. Base case: the limit is applied to each child's observed
     school breakfasts (or lunches) pooled across their recall days. The
     "-pooled" sensitivity applies it to the survey-weighted totals of each
     grade x sex x race/ethnicity stratum instead and cuts proportionally.
II   100% whole grains: refined grain in reimbursable-meal grain items is
     replaced by whole grain.
III  100% juice served at school replaced by an equal cup-equivalent of fruit.
IV   Fried school foods replaced by non-fried equivalents.
V    Breakfast meat/meat-alternate requirement (adds yogurt, cheese, egg,
     sausage; displaces half a serving each of juice and toaster pastry).
VI   All provisions: I + II + III + IV + V. Because III already removes all
     school juice, V's displaced juice is not counted again in VI.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from . import config

log = logging.getLogger(__name__)

DELTA_COLS = [
    "delta_added_sugars_g", "delta_sodium_mg", "delta_wholegrain_g",
    "delta_fruit_cupeq", "delta_juice_cupeq", "delta_satfat_g", "delta_fat_g",
    "delta_kcal", "delta_fried_servings", "delta_procmeat_g", "delta_yogurt_g",
    "delta_food_cost", "delta_as_grain_overlap_g",
]
# Working columns carried at person-day level only (not averaged):
#   as_on_converted_grain_g  Scenario I's sugar cut on reimbursable grain items
#                            that contain refined grain, i.e. items Scenario II
#                            converts to whole grain
#   pastry_as_cap_g          the part of Scenario V's displaced-pastry sugar
#                            that Scenario I's 10 g grain cap already removes
TAG_COLS = ["as_on_converted_grain_g", "pastry_as_cap_g"]
DAY_KEYS = ["SEQN", "grade_group", "RIAGENDR", "race_eth", "cycle", "day"]
STRATUM_KEYS = ["grade_group", "RIAGENDR", "race_eth"]

# Plate waste is applied to the computed consumption changes (see
# docs/methods.md, "Plate waste"). Set False to credit the full change.
# Values are in config/assumptions.csv (section "cost-benefit").
APPLY_PLATE_WASTE = bool(config.ASSUMPTIONS.value("cba_apply_plate_waste"))
DEFAULT_WASTE = config.ASSUMPTIONS.num("cba_default_plate_waste")
WASTE_FRIED = config.ASSUMPTIONS.num("cba_fried_plate_waste")

# Fallback for fried items with no curated non-fried analog: absorbed oil.
FRIED_FALLBACK_FAT_G_PER_100G = config.ASSUMPTIONS.num("cba_fried_fallback_fat_g_per_100g")
FRIED_FALLBACK_SATFAT_FRACTION = config.ASSUMPTIONS.num("cba_fried_fallback_satfat_fraction")


def waste_lookup(waste: pd.DataFrame) -> dict[str, float]:
    return dict(zip(waste["food_category"], waste["waste_fraction"].astype(float)))


def _consumed(x: pd.Series | np.ndarray, waste_fraction) -> pd.Series:
    return x * (1 - waste_fraction) if APPLY_PLATE_WASTE else x


def _empty_deltas(df: pd.DataFrame) -> pd.DataFrame:
    out = df[DAY_KEYS].copy()
    for c in DELTA_COLS:
        out[c] = 0.0
    return out


def participation_factor(meal_type: pd.Series) -> pd.Series:
    """Share of the baseline school breakfasts/lunches still served (config.PARTICIPATION);
    1 for competitive foods and when participation is unchanged."""
    return meal_type.map(config.PARTICIPATION).fillna(1.0).astype(float)


def grain_day_factor(meal_type: pd.Series) -> pd.Series:
    """Share of school lunches/breakfasts that still serve a grain item (config.GRAIN_DAY_SHARE,
    RIA Section 10); 1 for other foods."""
    return meal_type.map(config.GRAIN_DAY_SHARE).fillna(1.0).astype(float)


def _to_person_day(items: pd.DataFrame, scenario: str) -> pd.DataFrame:
    for c in DELTA_COLS + TAG_COLS:
        if c not in items.columns:
            items[c] = 0.0
    factor = participation_factor(items["meal_type"])
    if (factor != 1).any():
        items[DELTA_COLS + TAG_COLS] = items[DELTA_COLS + TAG_COLS].mul(factor, axis=0)
    out = (items.groupby(DAY_KEYS, as_index=False, dropna=False)[DELTA_COLS + TAG_COLS].sum())
    out["scenario"] = scenario
    return out


# ── Scenario I: added sugars ──────────────────────────────────────────────────────────────
def added_sugars_cuts(df: pd.DataFrame, pooled: bool = False) -> pd.DataFrame:
    """Item-level added-sugars cut (g, before plate waste) under the added-sugars rule (Scenario I).

    Adds columns as_cut_item_cap, as_cut_meal_limit and as_cut_total.
    """
    df = df.copy()
    as_g = df["added_sugars_g"].fillna(0.0).clip(lower=0)
    cat = df["food_category"]

    # Steps 1-2: per-item caps.
    cap = np.where(cat.eq("grain") & df["is_reimbursable"], config.AS_CAP_GRAIN_G,
                   np.where(cat.eq("competitive"), config.AS_CAP_COMPETITIVE_G, np.inf))
    cut1 = np.clip(as_g - cap, 0, None)
    after1 = as_g - cut1

    # Step 3: weekly %-of-calories limits on reimbursable meals.
    share = df["meal_type"].map({"breakfast": config.AS_WEEKLY_LIMIT_BREAKFAST,
                                 "lunch": config.AS_WEEKLY_LIMIT_LUNCH})
    in_meal = df["is_reimbursable"].to_numpy()
    reducible = in_meal & ~cat.isin(config.AS_PROTECTED_CATEGORIES).to_numpy()
    w = df["WTDRD1"].to_numpy() if pooled else np.ones(len(df))
    keys = (STRATUM_KEYS if pooled else ["SEQN"]) + ["meal_type"]

    work = pd.DataFrame({
        **{k: df[k].to_numpy() for k in keys},
        "as_w": np.where(in_meal, after1 * w, 0.0),
        "kcal_w": np.where(in_meal, df["energy_kcal"].fillna(0).to_numpy() * w, 0.0),
        "red_w": np.where(reducible, after1 * w, 0.0),
    })
    g = work.groupby(keys, dropna=False)[["as_w", "kcal_w", "red_w"]].transform("sum")
    limit_g = share.to_numpy() * g["kcal_w"].to_numpy() / config.KCAL_PER_G_SUGAR
    excess = np.clip(g["as_w"].to_numpy() - limit_g, 0, None)
    red = g["red_w"].to_numpy()
    with np.errstate(divide="ignore", invalid="ignore"):
        frac = np.where(red > 0, np.minimum(1.0, excess / red), 0.0)
    frac = np.nan_to_num(frac)
    cut2 = np.where(reducible, frac * after1, 0.0)

    df["as_cut_item_cap"] = cut1
    df["as_cut_meal_limit"] = cut2
    df["as_cut_total"] = cut1 + cut2
    return df


def scenario_a(df: pd.DataFrame, waste: dict, pooled: bool = False) -> pd.DataFrame:
    items = added_sugars_cuts(df, pooled=pooled)
    wf = items["food_category"].map(waste).fillna(DEFAULT_WASTE)
    items["delta_added_sugars_g"] = _consumed(items["as_cut_total"], wf)
    converted = (items["food_category"].eq("grain") & items["is_reimbursable"]
                 & (items["refined_grain_g"].fillna(0) > 0))
    # sugar on grain items converted to whole grain (only on grain days, Section 10)
    items["as_on_converted_grain_g"] = (np.where(converted, items["delta_added_sugars_g"], 0.0)
                                        * grain_day_factor(items["meal_type"]))
    return _to_person_day(items, config.SUGAR_POOLED if pooled else config.SUGAR)


# ── Scenario II: whole grains ──────────────────────────────────────────────────────────────
def scenario_b(df: pd.DataFrame, waste: dict) -> pd.DataFrame:
    items = df.copy()
    target = items["is_reimbursable"] & items["food_category"].eq("grain")
    items["delta_wholegrain_g"] = np.where(
        target, _consumed(items["refined_grain_g"].fillna(0), waste.get("grain", DEFAULT_WASTE)), 0.0)
    # Section 10: on vegetable days the grain item is replaced, so no whole grain is gained
    items["delta_wholegrain_g"] = items["delta_wholegrain_g"] * grain_day_factor(items["meal_type"])
    return _to_person_day(items, config.WHOLE_GRAIN)


# ── Scenario III: juice to fruit ──────────────────────────────────────────────────────────────
def scenario_c(df: pd.DataFrame, waste: dict) -> pd.DataFrame:
    items = df.copy()
    target = items["is_school"] & items["food_category"].eq("juice")
    juice = items["juice_cup_eq"].fillna(0)
    items["delta_juice_cupeq"] = np.where(target, _consumed(juice, waste.get("juice", DEFAULT_WASTE)), 0.0)
    items["delta_fruit_cupeq"] = np.where(target, _consumed(juice, waste.get("fruit", DEFAULT_WASTE)), 0.0)
    return _to_person_day(items, config.JUICE)


# ── Scenario IV: fried foods ──────────────────────────────────────────────────────────────
def fried_fat_reduction(df: pd.DataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    """Per-item fat, saturated fat and energy removed by replacing a fried
    school item: the curated paired analog's per-100 g difference where one
    exists, otherwise the absorbed-oil fallback."""
    p = pairs.copy()
    p["nonfired_analog_code"] = p["nonfired_analog_code"].astype(str).str.strip()
    p = p[(p["nonfired_analog_code"] != "NONE") & p["satfat_delta_g_per_100g"].notna()]
    p = p.rename(columns={"fried_food_code": "food_code"})[
        ["food_code", "fat_delta_g_per_100g", "satfat_delta_g_per_100g", "kcal_delta_per_100g"]]
    p["food_code"] = p["food_code"].astype("int64")
    items = df.merge(p.drop_duplicates("food_code"), on="food_code", how="left")
    fried = items["is_fried_school"].fillna(False).to_numpy()
    paired = fried & items["satfat_delta_g_per_100g"].notna().to_numpy()
    fallback = fried & ~paired
    g100 = items["grams"].fillna(0).to_numpy() / 100
    items["fried_cf_method"] = np.select([paired, fallback], ["paired", "fallback"], "not_fried")
    items["delta_fat_g"] = np.select(
        [paired, fallback],
        [items["fat_delta_g_per_100g"].to_numpy() * g100, FRIED_FALLBACK_FAT_G_PER_100G * g100], 0.0)
    items["delta_satfat_g"] = np.select(
        [paired, fallback],
        [items["satfat_delta_g_per_100g"].to_numpy() * g100,
         FRIED_FALLBACK_FAT_G_PER_100G * FRIED_FALLBACK_SATFAT_FRACTION * g100], 0.0)
    items["delta_kcal"] = np.select(
        [paired, fallback],
        [items["kcal_delta_per_100g"].to_numpy() * g100,
         FRIED_FALLBACK_FAT_G_PER_100G * config.KCAL_PER_G_FAT * g100], 0.0)
    return items


def scenario_e(df: pd.DataFrame, pairs: pd.DataFrame) -> pd.DataFrame:
    items = fried_fat_reduction(df, pairs)
    counts = items.loc[items["fried_cf_method"] != "not_fried", "fried_cf_method"].value_counts()
    log.info("Fried-food scenario: items by method: %s", counts.to_dict())
    for c in ("delta_fat_g", "delta_satfat_g", "delta_kcal"):
        items[c] = _consumed(items[c], WASTE_FRIED)
    items["delta_fried_servings"] = items["is_fried_school"].fillna(False).astype(float)
    return _to_person_day(items, config.FRIED)


# ── Scenario V: breakfast meat/meat alternate ──────────────────────────────────────────────────────────────
def scenario_h(df: pd.DataFrame, mix: pd.DataFrame) -> pd.DataFrame:
    """Fixed per-breakfast change on every child-day with a school breakfast.
    Plate waste is applied per component from mma_breakfast_mix.csv."""
    added = mix[mix["role"] == "added"]
    displaced = mix[mix["role"] == "displaced"]

    def net(frame, col):
        if col not in frame.columns:
            return 0.0
        vals = pd.to_numeric(frame[col], errors="coerce").fillna(0)
        kept = 1 - frame["waste_fraction"].astype(float) if APPLY_PLATE_WASTE else 1
        return float((vals * kept).sum())

    satfat_added = net(added, "satfat_g_per_breakfast")
    procmeat_added = net(added, "procmeat_g_per_breakfast")
    yogurt_added = net(added, "yogurt_g_per_breakfast")
    as_removed = net(displaced, "added_sugars_g_removed_per_breakfast")
    juice_removed = net(displaced, "juice_cupeq_removed_per_breakfast")
    # Displaced grain items (the toaster pastry) under Scenario I's grain cap:
    # a full serving keeps at most AS_CAP_GRAIN_G, so the sugar its
    # displacement removes is capped too. Used only when V is combined with I.
    grain = displaced[displaced.get("grain_item", "FALSE").astype(str).str.upper() == "TRUE"]
    share = pd.to_numeric(grain["oz_eq_share"], errors="coerce").fillna(1.0)
    as_g = pd.to_numeric(grain["added_sugars_g_removed_per_breakfast"], errors="coerce").fillna(0)
    capped = np.minimum(as_g / share, config.AS_CAP_GRAIN_G) * share
    kept = 1 - grain["waste_fraction"].astype(float) if APPLY_PLATE_WASTE else 1
    pastry_cap = float(((as_g - capped) * kept).sum())

    has_bk = (df.assign(_b=df["meal_type"].eq("breakfast"))
                .groupby(DAY_KEYS, as_index=False, dropna=False)["_b"].any())
    b = has_bk["_b"].to_numpy()
    out = has_bk[DAY_KEYS].copy()
    for c in DELTA_COLS:
        out[c] = 0.0
    out["delta_added_sugars_g"] = np.where(b, as_removed, 0.0)
    out["delta_juice_cupeq"] = np.where(b, juice_removed, 0.0)
    out["delta_satfat_g"] = np.where(b, -satfat_added, 0.0)
    out["delta_procmeat_g"] = np.where(b, procmeat_added, 0.0)
    out["delta_yogurt_g"] = np.where(b, yogurt_added, 0.0)
    out["as_on_converted_grain_g"] = 0.0
    out["pastry_as_cap_g"] = np.where(b, pastry_cap, 0.0)
    sbp = config.PARTICIPATION["breakfast"]
    if sbp != 1:
        out[DELTA_COLS + TAG_COLS] = out[DELTA_COLS + TAG_COLS] * sbp
    out["scenario"] = config.BREAKFAST
    return out


# ── Combination ─────────────────────────────────────────────────────────────
def combine(parts: list[pd.DataFrame], label: str) -> pd.DataFrame:
    """Sum person-day deltas across provisions, removing overlaps between them:

    * juice: the breakfast scenario's (V) displaced juice is dropped when the
      juice scenario (III) is included, since III removes all school juice;
    * pastry sugar: with the sugar rule (I) included, V's displaced pastry
      is credited only with the sugar left after I's 10 g grain cap;
    * grain items made both lower-sugar (I) and whole grain (II): the sugar
      cut on those items is recorded in delta_as_grain_overlap_g, and the
      adult risk assessment counts it under whole grains only (see
      adult_cra.adult_exposure_changes). Intake changes stay as they are.
    """
    names = {p["scenario"].iloc[0].replace(config.POOLED, "") for p in parts}
    frames = []
    for p in parts:
        p = p.copy()
        for c in DELTA_COLS + TAG_COLS:
            if c not in p.columns:
                p[c] = 0.0
        sid = p["scenario"].iloc[0].replace(config.POOLED, "")
        if sid == config.BREAKFAST and config.JUICE in names:
            p["delta_juice_cupeq"] = 0.0
        if sid == config.BREAKFAST and config.SUGAR in names:
            p["delta_added_sugars_g"] = p["delta_added_sugars_g"] - p["pastry_as_cap_g"]
        if sid == config.SUGAR and config.WHOLE_GRAIN in names:
            p["delta_as_grain_overlap_g"] = p["as_on_converted_grain_g"]
        frames.append(p)
    out = (pd.concat(frames).groupby(DAY_KEYS, as_index=False, dropna=False)
           [DELTA_COLS + TAG_COLS].sum())
    out["scenario"] = label
    return out


# ── Stratum means ───────────────────────────────────────────────────────────
MEAN_COL = {
    "delta_added_sugars_g": "mean_delta_added_sugars_gd",
    "delta_sodium_mg": "mean_delta_sodium_mgd",
    "delta_wholegrain_g": "mean_delta_wholegrain_gd",
    "delta_fruit_cupeq": "mean_delta_fruit_cupeq_d",
    "delta_juice_cupeq": "mean_delta_juice_cupeq_d",
    "delta_satfat_g": "mean_delta_satfat_gd",
    "delta_fat_g": "mean_delta_fat_gd",
    "delta_kcal": "mean_delta_kcal_d",
    "delta_fried_servings": "mean_delta_fried_servings_d",
    "delta_procmeat_g": "mean_delta_procmeat_gd",
    "delta_yogurt_g": "mean_delta_yogurt_gd",
    "delta_food_cost": "mean_delta_food_cost_d",
    "delta_as_grain_overlap_g": "mean_delta_as_grain_overlap_gd",
}


def stratum_means(changes: pd.DataFrame, person_wts: pd.DataFrame, n_cycles: int) -> pd.DataFrame:
    """Survey-weighted mean daily change per grade x sex x race stratum:
    average each child's recall days, then take the WTDRD1-weighted mean.
    Also returns n_children and pop_wt (weighted child population)."""
    per_child = (changes.groupby(["scenario", "SEQN"] + STRATUM_KEYS, as_index=False, dropna=False)
                 [DELTA_COLS].mean())
    per_child = per_child.merge(person_wts, on="SEQN", how="left")
    per_child = per_child[per_child["WTDRD1"] > 0]

    def agg(g):
        w = g["WTDRD1"].to_numpy()
        row = {MEAN_COL[c]: float(np.average(g[c].to_numpy(), weights=w)) for c in DELTA_COLS}
        row["n_children"] = g["SEQN"].nunique()
        row["pop_wt"] = w.sum() / n_cycles
        return pd.Series(row)

    return (per_child.groupby(["scenario"] + STRATUM_KEYS, dropna=False)
            .apply(agg, include_groups=False).reset_index())


def build_all(children: pd.DataFrame, waste_df: pd.DataFrame, pairs: pd.DataFrame,
              mix: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Return (person-day changes for every scenario, stratum means)."""
    waste = waste_lookup(waste_df)
    a = scenario_a(children, waste)
    a_pooled = scenario_a(children, waste, pooled=True)
    b = scenario_b(children, waste)
    c = scenario_c(children, waste)
    e = scenario_e(children, pairs)
    h = scenario_h(children, mix)
    i = combine([a, b, c, e, h], config.ALL)
    i_pooled = combine([a_pooled, b, c, e, h], config.ALL_POOLED)
    allc = pd.concat([a, b, c, e, h, i, a_pooled, i_pooled], ignore_index=True)

    person_wts = children[["SEQN", "WTDRD1"]].drop_duplicates()
    if person_wts["SEQN"].duplicated().any():
        raise ValueError("WTDRD1 is not constant within SEQN")
    means = stratum_means(allc, person_wts, children["cycle"].nunique())
    return allc, means


def population_mean(means: pd.DataFrame, col: str) -> pd.Series:
    """Child-population-weighted mean of a stratum column, by scenario."""
    return means.groupby("scenario").apply(
        lambda g: np.average(g[col], weights=g["pop_wt"]), include_groups=False)
