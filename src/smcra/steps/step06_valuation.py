"""Step 06 - healthcare cost savings and the present value of welfare
benefits, separately for mortality (YLL x VSLY) and morbidity (YLD x VQALY),
phased in with the burden-weighted cohort ramp and discounted at 0/3/7%.

Writes
  welfare_values.parquet        VSLY/VQALY by rate and HHS low/central/high
  burden_age_coverage.parquet   coverage ramp, outcome x year
  welfare_trajectory.parquet    track x scenario x rate x year benefit path
  welfare_value_bands.parquet   full-window PV at HHS low/central/high values
  economic_summary.parquet      one row per scenario (Table 4 and others)
  household_food_trajectory.parquet
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import adult_cra, config, food_costs, valuation as val

log = logging.getLogger(__name__)


def disease_costs(params: pd.DataFrame) -> pd.DataFrame:
    gp = lambda n: val.get_usd(params, n)  # noqa: E731  (dollar values in the analysis price basis)
    return pd.DataFrame(dict(
        outcome=config.OUTCOMES,
        direct_usd=np.array([gp("cvd_direct_cost_B"), gp("stroke_direct_cost_B"),
                             gp("diabetes_direct_cost_B"),
                             gp("cancer_direct_cost_B") * gp("colorectal_ca_fraction"),
                             gp("cancer_direct_cost_B") * gp("obesity_ca_fraction")]) * 1e9,
        indirect_usd=np.array([gp("cvd_indirect_cost_B"), gp("stroke_indirect_cost_B"),
                               gp("diabetes_indirect_cost_B"),
                               gp("cancer_indirect_cost_B") * gp("colorectal_ca_fraction"),
                               gp("cancer_indirect_cost_B") * gp("obesity_ca_fraction")]) * 1e9))


def rate_key(r: float) -> str:
    return f"{round(r * 100)}pct"


def main() -> None:
    params = val.econ_params()
    wv = val.welfare_values(params)
    cra = config.load("cra_summary")
    means = config.load("mean_changes_by_stratum")
    rates = [0.0, *config.PRESENTED_RATES]  # 0% = undiscounted comparator
    growth = val.get_param(params, "welfare_value_real_growth")
    max_year = int(val.get_param(params, "analysis_max_year"))
    horizon = int(val.get_param(params, "benefit_horizon_years"))
    lag = int(val.get_param(params, "adult_floor_age") - config.SCHOOL_AGES[1])

    coverage = val.coverage_table(max_year)
    traj = val.trajectory(cra, coverage, wv, rates, growth)

    # Healthcare cost savings: burden-weighted PIF x annual disease costs
    costs = disease_costs(params)
    sav = cra.merge(costs, on="outcome")
    sav["savings_direct_usd"] = sav["mean_pif"] * sav["direct_usd"]
    sav["savings_total_usd"] = sav["mean_pif"] * (sav["direct_usd"] + sav["indirect_usd"])

    measures = [f"{m}_averted" for m in adult_cra.MEASURES]
    summ = cra.groupby("scenario")[measures].sum()
    summ["savings_direct_B"] = sav.groupby("scenario")["savings_direct_usd"].sum() / 1e9
    summ["savings_total_B"] = sav.groupby("scenario")["savings_total_usd"].sum() / 1e9
    r_a = config.PRESENTED_RATES[0]
    summ["annual_mortality_3pct_B"] = summ["ylls_averted"] * val.value(wv, "VSLY", r_a) / 1e9
    summ["annual_morbidity_3pct_B"] = summ["ylds_averted"] * val.value(wv, "VQALY", r_a) / 1e9
    summ["annual_total_3pct_B"] = summ["annual_mortality_3pct_B"] + summ["annual_morbidity_3pct_B"]

    end = traj[traj["year"] == max_year]
    for (track, r), g in end.groupby(["track", "discount_rate"]):
        summ[f"pv_{track}_{rate_key(r)}_B"] = g.set_index("scenario")["cum_pv_usd"] / 1e9
    for yr in (10, 15, 20, 25, 50):
        g = traj[(traj["year"] == yr) & np.isclose(traj["discount_rate"], r_a)]
        for track, gg in g.groupby("track"):
            summ[f"pv_{track}_yr{yr}_3pct_B"] = gg.set_index("scenario")["cum_pv_usd"] / 1e9
    # Instant-onset upper bound: full steady-state benefit from year `lag`.
    for r in rates:
        f = val.deferred_annuity_factor(r, lag, horizon, growth)
        mort = summ["ylls_averted"] * val.value(wv, "VSLY", r) * f
        morb = summ["ylds_averted"] * val.value(wv, "VQALY", r) * f
        summ[f"pv_instant_total_{rate_key(r)}_B"] = (mort + morb) / 1e9

    # Value-band sensitivity (HHS low/central/high; total pairs like levels)
    bands = []
    for r in rates:
        _, cum_r = val.unit_paths(coverage, r, growth)
        for level in ("low", "central", "high"):
            parts = {}
            for track, spec in val.TRACKS.items():
                B = val.burden_matrix(cra, spec["burden"])
                parts[track] = (B.to_numpy() @ cum_r[:, -1]) * val.value(wv, spec["metric"], r, level)
            parts["total"] = parts["mortality"] + parts["morbidity"]
            for track, v in parts.items():
                bands.append(pd.DataFrame(dict(scenario=B.index, track=track, discount_rate=r,
                                               level=level, pv_usd=v)))
    bands = pd.concat(bands, ignore_index=True)

    # Household diet costs carried into adulthood (persistence x RIA per-child cost)
    pop = pd.read_csv(config.PARAMS_DIR / "population_by_age.csv")
    hh = food_costs.trajectory(means, config.PERSISTENCE_BASE, pop, rates, np.arange(max_year + 1))
    hh_central = hh[hh["cost_scenario"] == "central"]
    hh_end = hh_central[hh_central["year"] == max_year]
    for r, g in hh_end.groupby("discount_rate"):
        summ[f"pv_household_food_{rate_key(r)}_B"] = g.set_index("scenario")["cum_pv_cost_usd"] / 1e9
    summ["household_food_per_adult_usd_yr"] = (hh_central.groupby("scenario")["adult_delta_usd_day"].first()
                                               * food_costs.DAYS_PER_YEAR)
    summ = summ.reset_index()

    config.save(wv, "welfare_values")
    config.save(coverage, "burden_age_coverage")
    config.save(traj, "welfare_trajectory")
    config.save(bands, "welfare_value_bands")
    config.save(summ, "economic_summary")
    config.save(hh, "household_food_trajectory")
    config.save(sav, "economic_impact_by_outcome")
    log.info("PV over %d years ($B):\n%s", max_year,
             summ.set_index("scenario")[[c for c in summ.columns if c.startswith("pv_")
                                         and ("_3pct_B" in c or "_7pct_B" in c)
                                         and "_yr" not in c and "instant" not in c
                                         and "household" not in c]].round(1).to_string())


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
