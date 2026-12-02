"""Cost side of the benefit-cost analysis and the break-even calculation.

Costs are INCREMENTAL program costs for years 1-5 (FY 2027-2031) from
program_costs.csv, which the RIA cost model writes with low, central and high
columns in constant October 2026 dollars (``python -m ria``). Every dollar value
in the analysis -- costs, welfare values, cost-of-illness and household food
costs -- is in the analysis price basis (``analysis_price_basis`` in
config/assumptions.csv; see ``smcra.prices``), so costs are used as written.
A cost file in another constant-dollar basis is converted with CPI-U; a file
without a constant ``dollar_basis`` is rejected. The year-5 cost is held flat
after year 5. The OMB 3%/7% rates are real, so the analysis is in real terms
throughout.
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from . import config, prices

log = logging.getLogger(__name__)

def warn_if_stale(tbl: pd.DataFrame, name: str) -> bool:
    """Warn when a cost file was written from RIA inputs that have since changed.
    Returns True when the file matches the current inputs."""
    from ria.bridge import inputs_fingerprint
    written = tbl["inputs_fingerprint"].astype(str).unique() if "inputs_fingerprint" in tbl else []
    current = inputs_fingerprint()
    if len(written) == 1 and written[0] == current:
        return True
    log.warning("%s was written from different RIA inputs than the current ones (or has no fingerprint); "
                "rerun `python -m ria` so the cost-benefit results use the current costs.", name)
    return False


def warn_if_participation_stale() -> bool:
    """Warn when step 3's dietary changes used different participation or grain-day
    (Section 10) values than config/assumptions.csv now holds. Returns True when they match."""
    used = config.load("participation_used", required=False)
    current = config.STEP3_SETTINGS
    if used is not None and all(k in used and np.isclose(float(used[k].iloc[0]), v) for k, v in current.items()):
        return True
    log.warning("The dietary changes were computed with different participation or grain-day (Section 10) "
                "values than the current registry; rerun the cost-benefit model from step 3 "
                "(`python -m smcra --from 3`).")
    return False


def program_costs(scenario: str = "central") -> np.ndarray:
    """Years 1-5 incremental program cost for a cost scenario, as written by
    the RIA cost model (``python -m ria``)."""
    tbl = pd.read_csv(config.PROGRAM_COSTS_CSV).sort_values("year")
    warn_if_stale(tbl, "program_costs.csv")
    if list(tbl["year"]) != [1, 2, 3, 4, 5]:
        raise ValueError("program_costs.csv must have years 1-5")
    column = f"cost_{scenario}_usd"
    if column not in tbl:
        raise KeyError(f"program_costs.csv has no {column!r}; rerun `python -m ria` to rebuild it")
    return tbl[column].to_numpy(dtype=float)


def cost_basis() -> str:
    """Price basis of program_costs.csv (e.g. '2026-10'), from its
    ``dollar_basis`` column ('constant 2026-10')."""
    tbl = pd.read_csv(config.PROGRAM_COSTS_CSV)
    bases = tbl["dollar_basis"].astype(str).unique() if "dollar_basis" in tbl else []
    if len(bases) != 1 or not bases[0].startswith("constant "):
        raise ValueError("program_costs.csv must be in constant dollars (dollar_basis 'constant YYYY-MM'); "
                         "rebuild it with `python -m ria`")
    return bases[0].split()[-1]


def real_program_costs(scenario: str = "central") -> np.ndarray:
    """Years 1-5 cost in the analysis price basis (October 2026 dollars)."""
    return program_costs(scenario) * prices.factor("CPI_U", cost_basis())


def cost_stream(cost_5yr_real: np.ndarray, years: np.ndarray, rate: float,
                escalation: float = 0.0) -> tuple[np.ndarray, np.ndarray]:
    """Annual real cost and its cumulative PV on the trajectory's year grid
    (year 0 has no cost)."""
    years = np.asarray(years)
    cost = np.where(years == 0, 0.0,
                    np.where(years <= 5, cost_5yr_real[np.clip(years, 1, 5) - 1],
                             cost_5yr_real[4] * (1 + escalation) ** (years - 5)))
    pv = cost / (1 + rate) ** years
    return cost, np.cumsum(pv)


def breakeven(years: np.ndarray, cum_benefit: np.ndarray, cum_cost: np.ndarray) -> np.ndarray:
    """First crossing of cumulative net benefit from negative to non-negative,
    linearly interpolated. cum_benefit may be 1-D or (n_draws x T); NaN where
    there is no break-even inside the window."""
    b = np.atleast_2d(cum_benefit)
    net = b - np.asarray(cum_cost)[None, :]
    cross = (net[:, 1:] >= 0) & (net[:, :-1] < 0)
    has = cross.any(axis=1)
    idx = cross.argmax(axis=1)
    rows = np.arange(len(b))
    n0, n1 = net[rows, idx], net[rows, idx + 1]
    y0, y1 = years[idx], years[idx + 1]
    with np.errstate(divide="ignore", invalid="ignore"):
        out = y0 + (0 - n0) / (n1 - n0) * (y1 - y0)
    out = np.where(has, out, np.nan)
    return out if np.ndim(cum_benefit) > 1 else out[0]
