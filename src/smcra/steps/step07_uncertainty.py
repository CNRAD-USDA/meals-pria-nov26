"""Step 07 - uncertainty.

Monte Carlo: N_SIMS joint draws of every adult relative risk (log-normal on
its 95% CI), persistence and intakes at base values. Writes mc_raw_results
(sim_id x scenario x outcome x deaths/YLLs/YLDs/DALYs) and mc_summary.

Childhood arm: BMI/SBP effects with 95% intervals from the two childhood
coefficients' standard errors.

One-way arms (point RRs; one assumption changed at a time), all in
one_way_sensitivity.parquet:
  persistence 15% / 35%
  conservative whole-grain RRs (least-protective CI end, stroke null)
  nonlinear whole-grain dose-response for CHD and stroke (Aune 2016 Table S13,
  averaged over adults' usual whole-grain intake; needs the R step)
    juice -> T2D set to the null
  sugar and whole-grain gains on the same grain items counted independently
  (base case counts that overlap under whole grains only)
  pooled weekly added-sugars limit (the "-pooled" scenario variants)
  fried foods: absorbed-oil fallback for every item (no paired analogs)
  no plate-waste adjustment of the consumption changes
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import adult_cra, config, rr, scenarios

log = logging.getLogger(__name__)


def childhood_mc(means: pd.DataFrame, pop: pd.DataFrame, rng: np.random.Generator) -> pd.DataFrame:
    df = means.merge(pop, on=["grade_group", "RIAGENDR", "race_eth"], how="left")
    df["w"] = df["n_children_wt"].fillna(0)
    b_bmi = rng.normal(rr.ADDED_SUGARS_BMI["mean"], rr.ADDED_SUGARS_BMI["se"], config.N_SIMS)
    b_sbp = rng.normal(rr.SODIUM_SBP["mean"], rr.SODIUM_SBP["se"], config.N_SIMS)
    rows = []
    for s, g in df.groupby("scenario"):
        w = g["w"]
        d_as = np.average(g["mean_delta_added_sugars_gd"], weights=w)
        d_na = np.average(g["mean_delta_sodium_mgd"], weights=w)
        bmi = d_as * b_bmi
        sbp = d_na / 1000 * b_sbp
        base_bmi = np.average(g["baseline_bmi"].fillna(0), weights=w)
        base_sbp = np.average(g["baseline_sbp"].fillna(0), weights=w)
        rows.append(dict(
            scenario=s, n_children_wt=w.sum(),
            delta_BMI=d_as * rr.ADDED_SUGARS_BMI["mean"],
            delta_BMI_lo=np.quantile(bmi, 0.025), delta_BMI_hi=np.quantile(bmi, 0.975),
            delta_SBP=d_na / 1000 * rr.SODIUM_SBP["mean"],
            delta_SBP_lo=np.quantile(sbp, 0.025), delta_SBP_hi=np.quantile(sbp, 0.975),
            baseline_bmi=base_bmi, baseline_sbp=base_sbp))
    out = pd.DataFrame(rows)
    out["pct_baseline_bmi"] = 100 * out["delta_BMI"] / out["baseline_bmi"]
    out["pct_baseline_sbp"] = 100 * out["delta_SBP"] / out["baseline_sbp"]
    return out


def totals(cra: pd.DataFrame) -> pd.DataFrame:
    return cra.groupby("scenario", as_index=False)[[f"{m}_averted" for m in adult_cra.MEASURES]].sum()


def main() -> None:
    means = config.load("mean_changes_by_stratum")
    kcal = float(config.load("adult_kcal")["adult_kcal"].iloc[0])
    burden = adult_cra.load_burden()
    pop = config.load("child_population_by_stratum")
    rng = np.random.default_rng(config.MC_SEED)

    # ── Monte Carlo ──
    log.info("Monte Carlo: %d joint relative-risk draws", config.N_SIMS)
    draws = rr.draw_rrs(rng, config.N_SIMS)
    mc = adult_cra.run_many(means, burden, config.PERSISTENCE_BASE, kcal, draws)
    cols = [f"{m}_averted" for m in adult_cra.MEASURES]
    mc_tot = mc.groupby(["sim_id", "scenario"], as_index=False)[cols].sum().assign(outcome="Total")
    both = pd.concat([mc, mc_tot], ignore_index=True)
    mc_summary = both.groupby(["scenario", "outcome"])[cols].quantile([0.025, 0.975]).unstack()
    mc_summary.columns = [f"{c}_{'lo' if p < 0.5 else 'hi'}" for c, p in mc_summary.columns]
    mc_summary = mc_summary.reset_index()

    # Consistency check: MC at point RRs equals step 05
    check = adult_cra.run_many(means, burden, config.PERSISTENCE_BASE, kcal, [rr.point_rrs()])
    ref = config.load("cra_summary")
    m = check.merge(ref, on=["scenario", "outcome"], suffixes=("", "_ref"))
    if not np.allclose(m["dalys_averted"], m["dalys_averted_ref"], rtol=1e-8, atol=1e-6):
        raise AssertionError("Vectorised Monte Carlo chain disagrees with the step 05 point estimate")

    child = childhood_mc(means, pop, rng)

    # ── One-way arms ──
    base = totals(adult_cra.run(means, burden, config.PERSISTENCE_BASE, kcal))
    arms = []

    def add(arm, label, value, res):
        res = totals(res) if "outcome" in res.columns else res
        arms.append(res.assign(arm=arm, label=label, value=value))

    for p in config.PERSISTENCE_ONE_WAY:
        add("persistence", f"Persistence {p:.0%}", p,
            adult_cra.run(means, burden, p, kcal))
    add("wholegrain_rr", "Conservative whole-grain RRs", np.nan,
        adult_cra.run(means, burden, config.PERSISTENCE_BASE, kcal,
                      rr.point_rrs({"wg": rr.RR_WG_CONSERVATIVE})))
    add("juice_null", "Juice \u2192 T2D set to null", np.nan,
        adult_cra.run(means, burden, config.PERSISTENCE_BASE, kcal,
                      rr.point_rrs({"juice": rr.RR_JUICE_NULL})))
    add("grain_overlap", "Sugar + whole grain counted independently", np.nan,
        adult_cra.run(means, burden, config.PERSISTENCE_BASE, kcal, grain_overlap="independent"))
    nonlinear = adult_cra.nonlinear_wg_inputs()
    if nonlinear is None:
        log.warning("Adult whole-grain usual intake not found (R step 02); the nonlinear whole-grain arm is omitted.")
    else:
        add("wholegrain_nonlinear", "Nonlinear whole-grain dose-response (CHD, stroke)", np.nan,
            adult_cra.run(means, burden, config.PERSISTENCE_BASE, kcal, nonlinear_wg=nonlinear))
    pooled = base[base["scenario"].isin([config.SUGAR_POOLED, config.ALL_POOLED])].copy()
    pooled["scenario"] = pooled["scenario"].str.replace(config.POOLED, "", regex=False)
    add("as_pooled", "Pooled weekly sugar limit", np.nan, pooled)

    # Rebuild scenario inputs for the fried-fallback and no-plate-waste arms.
    children = config.load("nhanes_children")
    waste_df = pd.read_csv(config.PARAMS_DIR / "plate_waste.csv")
    pairs = pd.read_csv(config.PARAMS_DIR / "fried_nonfried_pairs.csv")
    mix = pd.read_csv(config.PARAMS_DIR / "mma_breakfast_mix.csv")
    no_pairs = pairs.iloc[0:0]
    _, m_fb = scenarios.build_all(children, waste_df, no_pairs, mix)
    add("fried_fallback", "Fried: absorbed-oil fallback only", np.nan,
        adult_cra.run(m_fb, burden, config.PERSISTENCE_BASE, kcal))
    scenarios.APPLY_PLATE_WASTE = False
    try:
        _, m_nw = scenarios.build_all(children, waste_df, pairs, mix)
    finally:
        scenarios.APPLY_PLATE_WASTE = True
    add("no_plate_waste", "No plate-waste adjustment", np.nan,
        adult_cra.run(m_nw, burden, config.PERSISTENCE_BASE, kcal))

    one_way = pd.concat(arms, ignore_index=True)
    one_way = one_way.merge(base.rename(columns={c: f"{c}_base" for c in cols}), on="scenario")

    config.save(mc, "mc_raw_results")
    config.save(mc_summary, "mc_summary")
    config.save(child, "childhood_mc_summary")
    config.save(one_way, "one_way_sensitivity")
    show = one_way[one_way["scenario"] == config.FOCAL_SCENARIO][["label", "deaths_averted", "dalys_averted"]]
    log.info("One-way arms, scenario %s:\n%s", config.FOCAL_SCENARIO, show.round(0).to_string(index=False))
    t = mc_summary[mc_summary["outcome"] == "Total"][["scenario", "deaths_averted_lo", "deaths_averted_hi"]]
    log.info("MC 95%% intervals, deaths averted:\n%s", t.round(0).to_string(index=False))


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
