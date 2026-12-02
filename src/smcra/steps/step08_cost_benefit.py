"""Step 08 - benefit-cost analysis for the full policy (Scenario VI, all provisions) against
the incremental program cost streams in program_costs.csv (low, central and high cost
estimates written by the RIA cost model, ``python -m ria``).

Reported for mortality (YLL x VSLY), morbidity (YLD x VQALY) and their total,
at 3% and 7%, each as a central estimate with a 95% Monte Carlo interval
(1,000 draws pairing step 07's relative-risk draws with HHS value draws).
The total is the headline; the mortality and morbidity rows show how much of
it each component supplies (each on its own is a partial benefit measure).

Costs are the school program costs plus, when config.COUNT_HOUSEHOLD_DIET_COSTS
is set, treated adults' continued diet costs (food_costs.py), which persist with
the same persistence as the benefits; the program-only results are kept in the
``*_program_only`` fields.

The benefit-side Monte Carlo is run against each cost estimate. The central
cost estimate is written to cba_summary / cba_by_year / cba_streams / cba_band
(as before); all three cost estimates are in cba_cost_range.parquet.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import cba, config, prices, valuation as val

log = logging.getLogger(__name__)


def _analyse(scenario, cost_scenario, real, traj, hh, mc_raw, coverage, wv, growth):
    summary, by_year, streams, band = [], [], [], []
    for rate in config.PRESENTED_RATES:
        t = traj[(traj["scenario"] == scenario) & np.isclose(traj["discount_rate"], rate)]
        years = np.sort(t["year"].unique())
        _, cum_program = cba.cost_stream(real, years, rate)
        h = hh[(hh["scenario"] == scenario) & np.isclose(hh["discount_rate"], rate)]
        if "cost_scenario" in h:
            h = h[h["cost_scenario"] == cost_scenario]
        h = h.sort_values("year")
        cum_hh = h["cum_pv_cost_usd"].to_numpy() if len(h) else np.zeros(len(years))
        # Headline cost: school program costs plus, when enabled, adults' continued
        # diet costs (the diet that produces the persistent benefits).
        cum_cost = cum_program + cum_hh if config.COUNT_HOUSEHOLD_DIET_COSTS else cum_program
        annual_cost = np.diff(np.concatenate([[0.0], cum_cost]))
        paths = val.mc_paths(mc_raw, scenario, coverage, wv, rate, growth)
        for track in val.ALL_TRACKS:
            tt = t[t["track"] == track].sort_values("year")
            B = tt["cum_pv_usd"].to_numpy()
            draws = paths[track]
            end_b, end_c, end_p = B[-1], cum_cost[-1], cum_program[-1]
            mb = draws[:, -1]
            be_draws = cba.breakeven(years, draws, cum_cost)
            be_draws_p = cba.breakeven(years, draws, cum_program)
            summary.append(dict(
                scenario=scenario, cost_scenario=cost_scenario, track=track, discount_rate=rate,
                pv_costs_usd=end_c, pv_program_costs_usd=end_p, pv_household_usd=cum_hh[-1],
                household_costs_counted=config.COUNT_HOUSEHOLD_DIET_COSTS,
                pv_benefits_usd=end_b,
                pv_benefits_lo=val.q(mb, .025), pv_benefits_hi=val.q(mb, .975),
                npv_usd=end_b - end_c, npv_lo=val.q(mb - end_c, .025), npv_hi=val.q(mb - end_c, .975),
                bcr=end_b / end_c, bcr_lo=val.q(mb / end_c, .025), bcr_hi=val.q(mb / end_c, .975),
                prob_bcr_gt_1=float(np.mean(mb / end_c > 1)),
                breakeven_yr=cba.breakeven(years, B, cum_cost),
                breakeven_lo=val.q(be_draws, .025), breakeven_hi=val.q(be_draws, .975),
                frac_no_breakeven=float(np.mean(np.isnan(be_draws))),
                npv_program_only_usd=end_b - end_p,
                bcr_program_only=end_b / end_p,
                breakeven_program_only_yr=cba.breakeven(years, B, cum_program),
                breakeven_program_only_lo=val.q(be_draws_p, .025),
                breakeven_program_only_hi=val.q(be_draws_p, .975),
                price_basis=prices.analysis_basis()))
            for i, y in enumerate(years):
                if y == 0:
                    continue
                by_year.append(dict(
                    scenario=scenario, cost_scenario=cost_scenario, track=track, discount_rate=rate, year=int(y),
                    pv_costs_usd=cum_cost[i], pv_benefits_usd=B[i],
                    pv_benefits_lo=val.q(draws[:, i], .025), pv_benefits_hi=val.q(draws[:, i], .975),
                    npv_usd=B[i] - cum_cost[i],
                    npv_lo=val.q(draws[:, i] - cum_cost[i], .025),
                    npv_hi=val.q(draws[:, i] - cum_cost[i], .975),
                    bcr=B[i] / cum_cost[i], bcr_lo=val.q(draws[:, i] / cum_cost[i], .025),
                    bcr_hi=val.q(draws[:, i] / cum_cost[i], .975)))
            band.append(pd.DataFrame(dict(
                track=track, discount_rate=rate, year=years,
                lo=np.quantile(draws, .025, axis=0), hi=np.quantile(draws, .975, axis=0))))
        streams.append(pd.DataFrame(dict(
            scenario=scenario, discount_rate=rate, year=years,
            cost_pv_annual_usd=annual_cost, cum_pv_cost_usd=cum_cost,
            cum_pv_program_cost_usd=cum_program, cum_pv_household_usd=cum_hh,
            **{f"benefit_pv_annual_{k}_usd": t[t["track"] == k].sort_values("year")["pv_annual_usd"].to_numpy()
               for k in val.ALL_TRACKS},
            **{f"cum_pv_benefit_{k}_usd": t[t["track"] == k].sort_values("year")["cum_pv_usd"].to_numpy()
               for k in val.ALL_TRACKS})))
    return (pd.DataFrame(summary), pd.DataFrame(by_year), pd.concat(streams, ignore_index=True),
            pd.concat(band, ignore_index=True))


def main(scenario: str = config.FOCAL_SCENARIO) -> None:
    cba.warn_if_participation_stale()
    params = val.econ_params()
    wv = config.load("welfare_values")
    coverage = config.load("burden_age_coverage")
    traj = config.load("welfare_trajectory")
    mc_raw = config.load("mc_raw_results")
    hh = config.load("household_food_trajectory")
    growth = val.get_param(params, "welfare_value_real_growth")

    costs, results = {}, {}
    for cs in config.COST_SCENARIOS:
        costs[cs] = cba.real_program_costs(cs)
        log.info("Program costs years 1-5, %s estimate ($M, %s): %s", cs, prices.basis_label(),
                 np.round(costs[cs] / 1e6, 1))
        results[cs] = _analyse(scenario, cs, costs[cs], traj, hh, mc_raw, coverage, wv, growth)

    summary, by_year, streams, band = results["central"]
    config.save(summary, "cba_summary")
    config.save(by_year, "cba_by_year")
    config.save(streams, "cba_streams")
    config.save(band, "cba_band")
    config.save(pd.concat([r[0] for r in results.values()], ignore_index=True), "cba_cost_range")
    config.save(pd.DataFrame(dict(
        year=np.arange(1, 6), real_usd=costs["central"],
        **{f"real_{cs}_usd": costs[cs] for cs in config.COST_SCENARIOS})), "cba_costs")
    rng = pd.concat([r[0] for r in results.values()], ignore_index=True)
    show = rng[rng["track"] == "total"].assign(pv_cost_B=lambda d: d["pv_costs_usd"] / 1e9,
                                               pv_B=lambda d: d["pv_benefits_usd"] / 1e9,
                                               npv_B=lambda d: d["npv_usd"] / 1e9)
    log.info("Scenario %s cost-benefit (total benefits) by cost estimate:\n%s", scenario,
             show[["cost_scenario", "discount_rate", "pv_cost_B", "pv_B", "npv_B", "bcr", "breakeven_yr"]]
             .round(2).to_string(index=False))


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
