"""Step 03 - dietary changes under each policy scenario (see smcra/scenarios.py).

Writes
  counterfactual_changes.parquet   person-day deltas, every scenario
  mean_changes_by_stratum.parquet  survey-weighted mean daily change per
                                   grade x sex x race stratum (input to 04-10)
  added_sugars_rule_detail.parquet how much of Scenario I (added sugars) comes from each step
                                   of the rule (item caps vs weekly limits)
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import config, scenarios

log = logging.getLogger(__name__)


def rule_detail(children: pd.DataFrame, waste: dict) -> pd.DataFrame:
    """Population mean g/child/day removed by each step of the sugar rule,
    and the share of school breakfasts/lunches above the weekly limit."""
    rows = []
    for pooled in (False, True):
        items = scenarios.added_sugars_cuts(children, pooled=pooled)
        wf = items["food_category"].map(waste).fillna(scenarios.DEFAULT_WASTE)
        keep = (1 - wf) if scenarios.APPLY_PLATE_WASTE else 1.0
        items = items.assign(
            grain_cap=np.where(items["food_category"].eq("grain"), items["as_cut_item_cap"], 0) * keep,
            compet_cap=np.where(items["food_category"].eq("competitive"), items["as_cut_item_cap"], 0) * keep,
            bk_limit=np.where(items["meal_type"].eq("breakfast"), items["as_cut_meal_limit"], 0) * keep,
            ln_limit=np.where(items["meal_type"].eq("lunch"), items["as_cut_meal_limit"], 0) * keep,
        )
        cols = ["grain_cap", "compet_cap", "bk_limit", "ln_limit"]
        pday = items.groupby(["SEQN", "day"], as_index=False)[cols].sum()
        pchild = pday.groupby("SEQN", as_index=False)[cols].mean().merge(
            children[["SEQN", "WTDRD1"]].drop_duplicates(), on="SEQN")
        rec = {"variant": "pooled" if pooled else "child-level"}
        for c in cols:
            rec[c] = float(np.average(pchild[c], weights=pchild["WTDRD1"]))
        # share of meals over the limit (child-level meal totals)
        meals = items[items["is_reimbursable"]].groupby(["SEQN", "meal_type"]).agg(
            as_g=("added_sugars_g", "sum"), kcal=("energy_kcal", "sum"),
            cut=("as_cut_meal_limit", "sum"), w=("WTDRD1", "first"))
        for mt, share in (("breakfast", config.AS_WEEKLY_LIMIT_BREAKFAST),
                          ("lunch", config.AS_WEEKLY_LIMIT_LUNCH)):
            m = meals.xs(mt, level="meal_type")
            pct = m["as_g"] * config.KCAL_PER_G_SUGAR / m["kcal"].where(m["kcal"] > 0)
            rec[f"{mt}_mean_pct_kcal"] = float(np.average(pct.fillna(0), weights=m["w"]))
            rec[f"{mt}_share_over_limit"] = float(np.average(pct.fillna(0) > share, weights=m["w"]))
            rec[f"{mt}_n_children"] = int(len(m))
        rows.append(rec)
    return pd.DataFrame(rows)


def main() -> None:
    children = config.load("nhanes_children")
    waste_df = pd.read_csv(config.PARAMS_DIR / "plate_waste.csv")
    pairs = pd.read_csv(config.PARAMS_DIR / "fried_nonfried_pairs.csv")
    mix = pd.read_csv(config.PARAMS_DIR / "mma_breakfast_mix.csv")

    changes, means = scenarios.build_all(children, waste_df, pairs, mix)
    detail = rule_detail(children, scenarios.waste_lookup(waste_df))

    config.save(changes, "counterfactual_changes")
    config.save(means, "mean_changes_by_stratum")
    config.save(detail, "added_sugars_rule_detail")
    config.save(pd.DataFrame([config.STEP3_SETTINGS]), "participation_used")
    if any(v != 1 for v in config.PARTICIPATION.values()):
        log.info("Participation switch on: school lunch changes x %.3f (NSLP), breakfast x %.3f (SBP)",
                 config.PARTICIPATION["lunch"], config.PARTICIPATION["breakfast"])

    show = ["mean_delta_added_sugars_gd", "mean_delta_wholegrain_gd", "mean_delta_fruit_cupeq_d",
            "mean_delta_juice_cupeq_d", "mean_delta_satfat_gd", "mean_delta_fried_servings_d",
            "mean_delta_procmeat_gd", "mean_delta_yogurt_gd"]
    summary = pd.DataFrame({c: scenarios.population_mean(means, c) for c in show})
    log.info("Population-weighted mean change per child per day (+ = beneficial):\n%s",
             summary.round(3).to_string())
    log.info("Added-sugars rule detail (g/child/day by step):\n%s", detail.round(3).T.to_string())


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
