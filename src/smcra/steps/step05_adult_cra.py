"""Step 05 - adult comparative risk assessment at point-estimate relative
risks and base-case persistence (25%).

Writes adult_cra_results.parquet (stratum detail) and cra_summary.parquet
(scenario x outcome: deaths, YLLs, YLDs, DALYs averted per year at steady
state, plus the burden-weighted mean PIF).
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from .. import adult_cra, config

log = logging.getLogger(__name__)


def main() -> None:
    means = config.load("mean_changes_by_stratum")
    adults_pd = config.load("adults_person_day")
    kcal = adult_cra.mean_adult_kcal(adults_pd)
    log.info("Mean adult energy intake %.0f kcal/day (saturated-fat unit conversion)", kcal)
    burden = adult_cra.load_burden()

    detail = adult_cra.run(means, burden, config.PERSISTENCE_BASE, kcal, detail=True)
    summary = adult_cra.summarise(detail)
    mean_pif = (detail.groupby(["scenario", "outcome"])
                .apply(lambda g: np.average(g["pif_joint"], weights=g["observed_deaths"].clip(lower=1e-9)),
                       include_groups=False).rename("mean_pif").reset_index())
    summary = summary.merge(mean_pif, on=["scenario", "outcome"])
    summary["persistence"] = config.PERSISTENCE_BASE
    config.save(detail, "adult_cra_results")
    config.save(summary, "cra_summary")
    config.save(pd.DataFrame({"adult_kcal": [kcal]}), "adult_kcal")
    tot = summary.groupby("scenario")[[f"{m}_averted" for m in adult_cra.MEASURES]].sum()
    log.info("Annual burden averted at steady state:\n%s", tot.round(0).to_string())


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
