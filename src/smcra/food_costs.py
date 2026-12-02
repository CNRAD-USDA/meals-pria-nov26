"""Household food-cost stream: what treated adults keep paying for the healthier
diet that produces the persistent health benefits.

The benefits assume a share of each child's dietary change (``persistence``)
carries into adulthood. Keeping that diet costs money, so the same share of the
child's food-cost change is carried into adulthood as a cost (commenter
request). The per-child cost comes from the RIA cost model
(``household_diet_costs.csv``, written by ``python -m ria``): the
full-implementation annual food cost of the provisions that change what
children eat, divided by the school-age population. That cost is mapped to each
cost-benefit scenario through ``config.SCENARIO_PROVISIONS``.

    adult cost per year (year t) = persistence x annual cost per child
                                   x adults aged 19 to 18 + t

Costs are in the analysis price basis (October 2026 dollars) at school
purchase prices; adults buying at retail may pay more (see methods).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config

ADULT_START_AGE = config.SCHOOL_AGES[1] + 1  # first year after the oldest school cohort
DAYS_PER_YEAR = 365


def treated_adults(pop_by_age: pd.DataFrame, years, school_oldest: int = config.SCHOOL_AGES[1]) -> np.ndarray:
    return np.array([pop_by_age.loc[(pop_by_age["age"] >= ADULT_START_AGE)
                                    & (pop_by_age["age"] <= school_oldest + t), "population"].sum()
                     for t in years], dtype=float)


def school_age_children(pop_by_age: pd.DataFrame) -> float:
    lo, hi = config.SCHOOL_AGES
    return float(pop_by_age.loc[pop_by_age["age"].between(lo, hi), "population"].sum())


def annual_cost_per_child(pop_by_age: pd.DataFrame, cost_scenario: str = "central") -> dict[str, float]:
    """Annual diet food cost per school-age child for each cost-benefit scenario."""
    tbl = pd.read_csv(config.HOUSEHOLD_DIET_COSTS_CSV, dtype={"provision_id": str})
    from .cba import warn_if_stale
    warn_if_stale(tbl, "household_diet_costs.csv")
    if not tbl["dollar_basis"].eq(f"constant {_basis()}").all():
        raise ValueError("household_diet_costs.csv is not in the analysis price basis; rerun `python -m ria`")
    by_provision = tbl.set_index("provision_id")[f"annual_cost_{cost_scenario}_usd"]
    children = school_age_children(pop_by_age)
    out = {}
    for scenario, provisions in config.SCENARIO_PROVISIONS.items():
        missing = set(provisions) - set(by_provision.index)
        if missing:
            raise KeyError(f"household_diet_costs.csv lacks provisions {sorted(missing)}")
        out[scenario] = float(by_provision.loc[list(provisions)].sum()) / children
    return out


def _basis() -> str:
    from .prices import analysis_basis
    return analysis_basis()


def trajectory(means: pd.DataFrame, persistence: float, pop_by_age: pd.DataFrame,
               rates, years, cost_scenarios=config.COST_SCENARIOS) -> pd.DataFrame:
    """Household diet cost by scenario, cost estimate, discount rate and year."""
    years = np.asarray(years)
    n_treated = treated_adults(pop_by_age, years)
    rows = []
    for cs in cost_scenarios:
        per_child = annual_cost_per_child(pop_by_age, cs)
        for scen in means["scenario"].unique():
            adult_year = per_child.get(scen, 0.0) * persistence
            annual = adult_year * n_treated
            for r in rates:
                pv = annual / (1 + r) ** years
                rows.append(pd.DataFrame(dict(
                    scenario=scen, cost_scenario=cs, discount_rate=r, year=years,
                    adult_delta_usd_day=adult_year / DAYS_PER_YEAR, annual_cost_usd=annual,
                    pv_annual_cost_usd=pv, cum_pv_cost_usd=np.cumsum(pv))))
    return pd.concat(rows, ignore_index=True)
