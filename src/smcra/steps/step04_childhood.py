"""Step 04 - concurrent childhood effects: BMI (added sugars) and systolic
blood pressure (sodium). Reported, never monetised and never added to the
benefit totals: the adult CRA prices the same dietary change directly, so
adding these would count it twice.

Writes childhood_effects.parquet (per stratum), childhood_effects_summary
(per scenario) and child_population_by_stratum.parquet.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import config, rr

log = logging.getLogger(__name__)

STRATA = ["grade_group", "RIAGENDR", "race_eth"]


def child_population(children: pd.DataFrame) -> pd.DataFrame:
    n_cycles = children["cycle"].nunique()
    per = children.groupby(["SEQN"] + STRATA, as_index=False).agg(
        wt=("WTDRD1", "first"), bmi=("BMXBMI", "mean"), sbp=("BPXSY1", "mean"))
    per["wt"] = per["wt"] / n_cycles

    def agg(g):
        def wmean(col):
            ok = g[col].notna()
            return float(np.average(g.loc[ok, col], weights=g.loc[ok, "wt"])) if ok.any() else np.nan
        return pd.Series(dict(n_children_wt=g["wt"].sum(), baseline_bmi=wmean("bmi"),
                              baseline_sbp=wmean("sbp")))

    return per.groupby(STRATA).apply(agg, include_groups=False).reset_index()


def effects(means: pd.DataFrame, beta_bmi: float, beta_sbp: float) -> pd.DataFrame:
    out = means.copy()
    out["delta_BMI"] = out["mean_delta_added_sugars_gd"] * beta_bmi
    out["delta_SBP"] = out["mean_delta_sodium_mgd"] / 1000 * beta_sbp
    return out


def summarise(eff: pd.DataFrame, pop: pd.DataFrame) -> pd.DataFrame:
    df = eff.merge(pop, on=STRATA, how="left")
    df["w"] = df["n_children_wt"].fillna(0)

    def agg(g):
        w = g["w"]
        return pd.Series(dict(
            n_children_wt=w.sum(),
            baseline_bmi=np.average(g["baseline_bmi"].fillna(0), weights=w),
            baseline_sbp=np.average(g["baseline_sbp"].fillna(0), weights=w),
            mean_delta_BMI=np.average(g["delta_BMI"], weights=w),
            mean_delta_SBP=np.average(g["delta_SBP"], weights=w)))

    s = df.groupby("scenario").apply(agg, include_groups=False).reset_index()
    s["pct_baseline_bmi"] = 100 * s["mean_delta_BMI"] / s["baseline_bmi"]
    s["pct_baseline_sbp"] = 100 * s["mean_delta_SBP"] / s["baseline_sbp"]
    return s


def main() -> None:
    means = config.load("mean_changes_by_stratum")
    children = config.load("nhanes_children")
    pop = child_population(children)
    eff = effects(means, rr.ADDED_SUGARS_BMI["mean"], rr.SODIUM_SBP["mean"])
    summ = summarise(eff, pop)
    config.save(eff, "childhood_effects")
    config.save(summ, "childhood_effects_summary")
    config.save(pop, "child_population_by_stratum")
    log.info("Childhood effects (positive = reduction):\n%s",
             summ[["scenario", "n_children_wt", "mean_delta_BMI", "pct_baseline_bmi"]].round(4).to_string())


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
