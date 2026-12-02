"""Relative risks (RRs) for the diet-disease pathways, per unit of exposure.

Each RR carries its 95% CI; the Monte Carlo samples it as log-normal,
exp(N(log RR, sigma)) with sigma = (log upper - log lower) / (2 x 1.96).
Values, CIs and sources are in config/relative_risks.csv; derivations are
documented in docs/cost_benefit/methods.md, section 6.
"""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from . import config


@dataclass(frozen=True)
class RR:
    rr: float
    lower: float
    upper: float
    unit: str
    source: str

    @property
    def sigma(self) -> float:
        if self.upper <= self.lower:
            return 0.0
        return (np.log(self.upper) - np.log(self.lower)) / (2 * 1.96)

    def draw(self, rng: np.random.Generator, n: int | None = None):
        return np.exp(rng.normal(np.log(self.rr), self.sigma, n))


# ── Evidence parameters, loaded from config/relative_risks.csv ─────────────
# One row per (set, pathway, outcome): rr (or mean slope), 95% CI, unit, source.
#   base             adult RRs used in every scenario
#   wg_conservative  whole-grain sensitivity arm (least-protective CI end)
#   juice_null       juice sensitivity arm (no effect)
#   childhood        childhood BMI and blood-pressure slopes (reported, not monetised)
# Pathway keys: as (added sugars), sodium, wg (whole grains), fruit, juice,
# satfat, fried, yogurt, pm (processed meat); units are in the file.


def _load() -> pd.DataFrame:
    table = pd.read_csv(config.RELATIVE_RISKS_CSV)
    bad = table[(table["lower"] > table["rr"]) | (table["rr"] > table["upper"])]
    if not bad.empty:
        raise ValueError(f"relative_risks.csv: estimate outside its CI for {bad[['set', 'pathway', 'outcome']].values.tolist()}")
    return table


def _set(table: pd.DataFrame, name: str) -> dict[str, dict[str, RR]]:
    out: dict[str, dict[str, RR]] = {}
    for r in table[table["set"].eq(name)].itertuples():
        out.setdefault(r.pathway, {})[r.outcome] = RR(float(r.rr), float(r.lower), float(r.upper), r.unit, r.source)
    return out


def _slope(table: pd.DataFrame, pathway: str) -> dict:
    r = table[table["set"].eq("childhood") & table["pathway"].eq(pathway)].iloc[0]
    return dict(mean=float(r["rr"]), se=(float(r["upper"]) - float(r["lower"])) / (2 * 1.96), unit=r["unit"])


_TABLE = _load()
RR_BASE: dict[str, dict[str, RR]] = _set(_TABLE, "base")
RR_WG_CONSERVATIVE = _set(_TABLE, "wg_conservative")["wg"]
RR_JUICE_NULL = _set(_TABLE, "juice_null")["juice"]
ADDED_SUGARS_BMI = _slope(_TABLE, "added_sugars")
SODIUM_SBP = _slope(_TABLE, "sodium")


def point_rrs(overrides: dict | None = None) -> dict[str, dict[str, float]]:
    """{pathway: {outcome: rr}} at point estimates, with optional table
    overrides ({pathway: {outcome: RR}})."""
    table = {k: dict(v) for k, v in RR_BASE.items()}
    for k, v in (overrides or {}).items():
        table[k] = dict(v)
    return {k: {o: r.rr for o, r in v.items()} for k, v in table.items()}


def draw_rrs(rng: np.random.Generator, n: int) -> list[dict[str, dict[str, float]]]:
    """n independent joint draws of every adult RR."""
    draws = {k: {o: r.draw(rng, n) for o, r in v.items()} for k, v in RR_BASE.items()}
    return [{k: {o: float(a[i]) for o, a in v.items()} for k, v in draws.items()}
            for i in range(n)]


def nonlinear_curves(pathway: str = "wg") -> dict[str, dict[str, np.ndarray]]:
    """{outcome: {"g": intake grid (g/day), "rr": RR vs no intake}} from
    config/relative_risks_nonlinear.csv (sensitivity only)."""
    t = pd.read_csv(config.NONLINEAR_RR_CSV)
    t = t[t["pathway"].eq(pathway)]
    bad = t[(t["lower"] > t["rr"]) | (t["rr"] > t["upper"])]
    if not bad.empty:
        raise ValueError(f"relative_risks_nonlinear.csv: estimate outside its CI at {bad[['outcome', 'g_per_day']].values.tolist()}")
    out = {}
    for outcome, g in t.sort_values("g_per_day").groupby("outcome"):
        if g["g_per_day"].iloc[0] != 0 or g["rr"].iloc[0] != 1:
            raise ValueError(f"relative_risks_nonlinear.csv: {outcome} curve must start at RR 1 at 0 g/day")
        out[outcome] = {"g": g["g_per_day"].to_numpy(float), "rr": g["rr"].to_numpy(float)}
    return out


def rr_table_rows() -> list[dict]:
    rows = []
    for pathway, outcomes in RR_BASE.items():
        for outcome, r in outcomes.items():
            rows.append(dict(pathway=pathway, outcome=outcome, rr=r.rr, lower=r.lower,
                             upper=r.upper, unit=r.unit, source=r.source))
    return rows
