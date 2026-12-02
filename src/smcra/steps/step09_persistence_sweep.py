"""Step 09 - break-even year, NPV and BCR across persistence levels 1%-35%.

For every persistence level the adult CRA is re-run at point-estimate RRs,
the benefit trajectory rebuilt, and compared with the program cost stream,
for each scenario x discount rate x track (mortality, morbidity, total).
Intervals here come from VALUE draws only (10,000 comonotonic triangular
draws of VSLY/VQALY on the HHS band at that rate), so the sweep isolates
persistence; step 08 reports the joint RR + value interval.

Also values the nonlinear whole-grain dose-response sensitivity (CHD and
stroke; see adult_cra.pifs) at base persistence, next to the linear base case,
with the same value-draw intervals.

Writes persistence_sweep.parquet and wholegrain_nonlinear_cba.parquet.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import adult_cra, cba, config, food_costs, valuation as val

log = logging.getLogger(__name__)

N_VALUE_DRAWS = 10_000


def main() -> None:
    params = val.econ_params()
    means = config.load("mean_changes_by_stratum")
    means = means[means["scenario"].isin(config.SCENARIOS)]
    kcal = float(config.load("adult_kcal")["adult_kcal"].iloc[0])
    burden = adult_cra.load_burden()
    wv = config.load("welfare_values")
    coverage = config.load("burden_age_coverage")
    growth = val.get_param(params, "welfare_value_real_growth")
    pop = pd.read_csv(config.PARAMS_DIR / "population_by_age.csv")
    real = cba.real_program_costs("central")
    years = np.sort(coverage["year"].unique())
    rates = sorted(wv["discount_rate"].unique())

    pre = {}
    for r in rates:
        _, cum = val.unit_paths(coverage, r, growth)
        _, cum_cost = cba.cost_stream(real, years, r)
        vd = val.value_draws(wv, r, N_VALUE_DRAWS, config.CBA_SEED)
        pre[r] = (cum, cum_cost, vd)

    def evaluate(cra: pd.DataFrame, hh: pd.DataFrame, **labels) -> list[dict]:
        rows = []
        for r in rates:
            cum, cum_cost, vd = pre[r]
            units = {k: val.burden_matrix(cra, s["burden"]).to_numpy() @ cum for k, s in val.TRACKS.items()}
            scen = val.burden_matrix(cra, "ylls").index
            v_c = {k: val.value(wv, s["metric"], r) for k, s in val.TRACKS.items()}
            for i, s in enumerate(scen):
                h = (hh[(hh["scenario"] == s) & np.isclose(hh["discount_rate"], r)]
                     .sort_values("year")["cum_pv_cost_usd"].to_numpy())
                h = h if len(h) else np.zeros(len(years))
                # Diet costs persist with the diet: same persistence as the benefits.
                total_cost = cum_cost + h if config.COUNT_HOUSEHOLD_DIET_COSTS else cum_cost
                central = {k: units[k][i] * v_c[k] for k in val.TRACKS}
                central["total"] = central["mortality"] + central["morbidity"]
                ends = {
                    "mortality": units["mortality"][i, -1] * vd["VSLY"],
                    "morbidity": units["morbidity"][i, -1] * vd["VQALY"],
                }
                ends["total"] = ends["mortality"] + ends["morbidity"]
                for track in val.ALL_TRACKS:
                    B = central[track]
                    if track == "total":
                        draw_paths = (np.outer(vd["VSLY"], units["mortality"][i])
                                      + np.outer(vd["VQALY"], units["morbidity"][i]))
                    else:
                        metric = val.TRACKS[track]["metric"]
                        draw_paths = np.outer(vd[metric], units[track][i])
                    be = cba.breakeven(years, draw_paths, total_cost)
                    c_end = total_cost[-1]
                    rows.append(dict(
                        scenario=s, **labels, track=track, discount_rate=r,
                        breakeven_yr=cba.breakeven(years, B, total_cost),
                        breakeven_lo=val.q(be, .025), breakeven_hi=val.q(be, .975),
                        frac_no_breakeven=float(np.mean(np.isnan(be))),
                        pv_benefits_usd=B[-1], pv_benefits_lo=val.q(ends[track], .025),
                        pv_benefits_hi=val.q(ends[track], .975), pv_costs_usd=c_end,
                        npv_usd=B[-1] - c_end, bcr=B[-1] / c_end,
                        bcr_lo=val.q(ends[track] / c_end, .025), bcr_hi=val.q(ends[track] / c_end, .975),
                        pv_program_costs_usd=cum_cost[-1], pv_household_usd=h[-1],
                        breakeven_program_only_yr=cba.breakeven(years, B, cum_cost)))
        return rows

    rows = []
    for p in config.PERSISTENCE_SWEEP:
        cra = adult_cra.run(means, burden, p, kcal)
        hh = food_costs.trajectory(means, p, pop, rates, years, cost_scenarios=("central",))
        rows += evaluate(cra, hh, persistence=p)
        log.info("  persistence %2.0f%% done", 100 * p)
    out = pd.DataFrame(rows)
    config.save(out, "persistence_sweep")

    # Nonlinear whole-grain dose-response (sensitivity), next to the linear base case.
    nonlinear = adult_cra.nonlinear_wg_inputs()
    if nonlinear is None:
        log.warning("Adult whole-grain usual intake not found (R step 02); the nonlinear "
                    "whole-grain sensitivity is omitted.")
    else:
        p = config.PERSISTENCE_BASE
        hh = food_costs.trajectory(means, p, pop, rates, years, cost_scenarios=("central",))
        nl_rows = []
        for label, kw in (("linear", {}), ("nonlinear", {"nonlinear_wg": nonlinear})):
            cra = adult_cra.run(means, burden, p, kcal, **kw)
            tot = cra.groupby("scenario")[[f"{m}_averted" for m in adult_cra.MEASURES]].sum()
            for row in evaluate(cra, hh, dose_response=label, persistence=p):
                row.update(tot.loc[row["scenario"]].to_dict())
                nl_rows.append(row)
        nl = pd.DataFrame(nl_rows)
        config.save(nl, "wholegrain_nonlinear_cba")
        show = nl[(nl["scenario"] == config.FOCAL_SCENARIO) & (nl["track"] == "total") & (nl["discount_rate"] > 0)]
        log.info("Whole-grain dose-response, scenario %s, total benefit:\n%s", config.FOCAL_SCENARIO,
                 show[["dose_response", "discount_rate", "deaths_averted", "pv_benefits_usd", "bcr"]]
                 .round(2).to_string(index=False))
    f = out[(out["scenario"] == config.FOCAL_SCENARIO) & (out["track"] == "total")
            & out["persistence"].isin([0.05, 0.10, 0.15, 0.25, 0.35]) & (out["discount_rate"] > 0)]
    log.info("Break-even year, scenario %s, total benefit:\n%s", config.FOCAL_SCENARIO,
             f[["persistence", "discount_rate", "breakeven_yr", "breakeven_lo", "breakeven_hi", "bcr"]]
             .round(2).to_string(index=False))


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
