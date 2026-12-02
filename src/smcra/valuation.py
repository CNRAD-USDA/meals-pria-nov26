"""Monetary valuation of averted burden.

MORTALITY AND MORBIDITY ARE VALUED SEPARATELY AND ADD UP
  Mortality  = years of life lost (YLL) averted x Value of a Statistical Life
               Year (VSLY)
  Morbidity  = years lived with disability (YLD) averted x Value of a
               Quality-Adjusted Life Year (VQALY)
  Total      = Mortality + Morbidity
Because a DALY is YLL + YLD and each component is priced once, the two
components can be summed without double counting.

TIME PROFILE (burden-weighted cohort ramp)
  The adult CRA gives a steady-state annual effect. Treated children only
  reach the adult burden as they age, so in year t the realised burden of
  outcome o is steady_state_o x coverage_o(t), where coverage_o(t) is the
  share of o's deaths occurring at ages <= 18 + t.

  PV(t) = sum_o burden_o x U_o(t) x value,
  U_o(t) = sum_{tau <= t} coverage_o(tau) (1 + g)^tau / (1 + r)^tau
  with g the HHS real growth in the per-year value (1.117%/yr). Because the
  path is linear in each outcome's burden and in the value, a Monte Carlo
  draw of (burden by outcome, value) gives its whole benefit path exactly.

UNCERTAINTY
  Burden draws come from the step 07 Monte Carlo (joint relative-risk draws;
  YLLs and YLDs from the same draw). Values are drawn from a triangular
  distribution on HHS's low/central/high band for that metric and rate. VSLY
  and VQALY are both HHS's VSL divided by a year count, so one uniform draw
  sets the VSL percentile for both (they move together).
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from . import config, prices

TRACKS = {
    "mortality": dict(metric="VSLY", burden="ylls",
                      label="Mortality (YLL × VSLY)", short="Mortality"),
    "morbidity": dict(metric="VQALY", burden="ylds",
                      label="Morbidity (YLD × VQALY)", short="Morbidity"),
}
TOTAL_LABEL = "Total (mortality + morbidity)"
ALL_TRACKS = ["mortality", "morbidity", "total"]
TRACK_LABELS = {**{k: v["label"] for k, v in TRACKS.items()}, "total": TOTAL_LABEL}
HEADLINE_TRACK = "total"

# HHS 2026 ASPE Standard Values, Table 3 (2025 USD). Asserted on every run.
HHS_TABLE3 = {
    ("VSLY", 0.03): (285000, 611000, 930000),
    ("VSLY", 0.07): (481000, 1030000, 1568000),
    ("VQALY", 0.03): (339000, 726000, 1105000),
    ("VQALY", 0.07): (562000, 1205000, 1834000),
}


# ── Parameters ──────────────────────────────────────────────────────────────
def econ_params() -> pd.DataFrame:
    return pd.read_csv(config.VALUATION_PARAMS_CSV)


def get_param(params: pd.DataFrame, name: str) -> float:
    v = params.loc[params["parameter"] == name, "value"]
    if len(v) != 1:
        raise KeyError(f"valuation_parameters.csv: parameter '{name}' missing or duplicated")
    return float(v.iloc[0])


def welfare_values(params: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for metric in ("VSLY", "VQALY"):
        for key, rate in (("0pct", 0.0), ("3pct", 0.03), ("7pct", 0.07)):
            for level in ("low", "central", "high"):
                pname = f"{metric.lower()}_{key}" + ("" if level == "central" else f"_{level}")
                rows.append(dict(metric=metric, discount_rate=rate, level=level,
                                 param=pname, value_usd=get_param(params, pname)))
    wv = pd.DataFrame(rows)
    bad = []
    for (metric, rate), triple in HHS_TABLE3.items():
        for level, expected in zip(("low", "central", "high"), triple):
            have = value(wv, metric, rate, level)
            if abs(have - expected) > 0.5:
                bad.append(f"{metric} {rate:.0%} {level}: have {have}, expected {expected}")
    if bad:
        raise ValueError("valuation_parameters.csv does not match HHS 2026 Table 3:\n  " + "\n  ".join(bad))
    missing = [r for r in config.PRESENTED_RATES if not any(np.isclose(r, k[1]) for k in HHS_TABLE3)]
    if missing:
        raise ValueError(f"HHS publishes VSLY/VQALY only at 3% and 7%; no values for discount rates {missing}")
    # Checked against HHS in its published dollars (2025 USD); now convert to the
    # analysis price basis (October 2026) like every other dollar value.
    wv["source_value_usd"] = wv["value_usd"]
    wv["value_usd"] = wv["value_usd"] * wv["param"].map(lambda p: prices.param_factor(params, p))
    return wv


def get_usd(params: pd.DataFrame, name: str) -> float:
    """A dollar parameter converted to the analysis price basis."""
    return get_param(params, name) * prices.param_factor(params, name)


def value(wv: pd.DataFrame, metric: str, rate: float, level: str = "central") -> float:
    v = wv.loc[(wv["metric"] == metric) & np.isclose(wv["discount_rate"], rate)
               & (wv["level"] == level), "value_usd"]
    if len(v) != 1:
        raise KeyError(f"No unique {metric} {level} value at {rate}")
    return float(v.iloc[0])


def rtriangular_from_u(u: np.ndarray, lo: float, mode: float, hi: float) -> np.ndarray:
    if hi <= lo:
        return np.full_like(u, mode, dtype=float)
    fc = (mode - lo) / (hi - lo)
    return np.where(u < fc, lo + np.sqrt(u * (hi - lo) * (mode - lo)),
                    hi - np.sqrt((1 - u) * (hi - lo) * (hi - mode)))


def value_draws(wv: pd.DataFrame, rate: float, n: int, seed: int) -> dict[str, np.ndarray]:
    """Comonotonic triangular draws of VSLY and VQALY at one rate."""
    u = np.random.default_rng(seed).uniform(size=n)
    return {m: rtriangular_from_u(u, value(wv, m, rate, "low"), value(wv, m, rate, "central"),
                                  value(wv, m, rate, "high"))
            for m in ("VSLY", "VQALY")}


# ── Coverage ramp ───────────────────────────────────────────────────────────
def coverage_table(max_year: int, school_oldest: int = 18) -> pd.DataFrame:
    age = pd.read_csv(config.PARAMS_DIR / "mortality_by_age.csv")
    age["observed_deaths"] = pd.to_numeric(age["observed_deaths"], errors="coerce")

    def bounds(ag: str):
        ag = ag.replace("years", "").strip()
        if "+" in ag:
            lo = float("".join(ch for ch in ag if ch.isdigit()))
            return lo, lo + 10
        a, b = ag.split("-")
        return float(a), float(b) + 1

    age[["age_lo", "age_hi"]] = age["age_group"].apply(lambda s: pd.Series(bounds(s)))
    rows = []
    for outcome, g in age.groupby("outcome"):
        share = g["observed_deaths"] / g["observed_deaths"].sum()
        for t in range(max_year + 1):
            x = school_oldest + t
            frac = ((x - g["age_lo"]) / (g["age_hi"] - g["age_lo"])).clip(0, 1)
            rows.append(dict(outcome=outcome, year=t, coverage=float((share * frac).sum())))
    return pd.DataFrame(rows)


def unit_paths(coverage: pd.DataFrame, rate: float, growth: float) -> tuple[np.ndarray, np.ndarray]:
    """Annual and cumulative growth-weighted discounted coverage, O x T, in
    config.OUTCOMES order."""
    cov = coverage.pivot(index="outcome", columns="year", values="coverage") \
        .reindex(config.OUTCOMES).fillna(0.0)
    years = cov.columns.to_numpy()
    factor = (1 + growth) ** years / (1 + rate) ** years
    annual = cov.to_numpy() * factor[None, :]
    return annual, np.cumsum(annual, axis=1)


def burden_matrix(cra: pd.DataFrame, measure: str) -> pd.DataFrame:
    """scenario x outcome (config.OUTCOMES order) of steady-state burden."""
    return (cra.pivot_table(index="scenario", columns="outcome", values=f"{measure}_averted",
                            aggfunc="sum")
            .reindex(columns=config.OUTCOMES).fillna(0.0))


# ── Central trajectory ──────────────────────────────────────────────────────
def trajectory(cra: pd.DataFrame, coverage: pd.DataFrame, wv: pd.DataFrame,
               rates, growth: float) -> pd.DataFrame:
    """Long table: track x scenario x discount_rate x year with realised
    burden (undiscounted), annual and cumulative PV (USD, central values)."""
    years = np.sort(coverage["year"].unique())
    cov = coverage.pivot(index="outcome", columns="year", values="coverage") \
        .reindex(config.OUTCOMES).fillna(0.0).to_numpy()
    frames = []
    for rate in rates:
        annual, cum = unit_paths(coverage, rate, growth)
        per_track = {}
        for track, spec in TRACKS.items():
            B = burden_matrix(cra, spec["burden"])
            v = value(wv, spec["metric"], rate)
            realised = B.to_numpy() @ cov
            pv_annual = B.to_numpy() @ annual * v
            pv_cum = B.to_numpy() @ cum * v
            per_track[track] = (B.index, realised, pv_annual, pv_cum)
        idx = per_track["mortality"][0]
        tot = tuple(per_track["mortality"][k] + per_track["morbidity"][k] for k in (1, 2, 3))
        per_track["total"] = (idx,) + tot
        for track, (scen, realised, pva, pvc) in per_track.items():
            for i, s in enumerate(scen):
                frames.append(pd.DataFrame(dict(
                    track=track, scenario=s, discount_rate=rate, year=years,
                    realised_burden=realised[i] if track != "total" else np.nan,
                    pv_annual_usd=pva[i], cum_pv_usd=pvc[i])))
    return pd.concat(frames, ignore_index=True)


# ── Monte Carlo paths ───────────────────────────────────────────────────────
def mc_paths(mc_raw: pd.DataFrame, scenario: str, coverage: pd.DataFrame, wv: pd.DataFrame,
             rate: float, growth: float, seed: int = config.CBA_SEED) -> dict[str, np.ndarray]:
    """Cumulative PV benefit paths, n_draws x T, for each track. Draw i pairs
    the i-th RR draw (burden by outcome) with the i-th value draw."""
    sub = mc_raw[mc_raw["scenario"] == scenario]
    if sub.empty:
        raise ValueError(f"No Monte Carlo draws for scenario {scenario}")
    _, cum = unit_paths(coverage, rate, growth)
    n = sub["sim_id"].nunique()
    vd = value_draws(wv, rate, n, seed)
    out = {}
    for track, spec in TRACKS.items():
        B = (sub.pivot_table(index="sim_id", columns="outcome", values=f"{spec['burden']}_averted",
                             aggfunc="sum").reindex(columns=config.OUTCOMES).fillna(0.0))
        out[track] = (B.to_numpy() @ cum) * vd[spec["metric"]][:, None]
    out["total"] = out["mortality"] + out["morbidity"]
    return out


def deferred_annuity_factor(rate: float, lag: int, horizon: int, growth: float = 0.0) -> float:
    r = (1 + rate) / (1 + growth) - 1
    if abs(r) < 1e-12:
        return float(horizon)
    return ((1 - (1 + r) ** (-horizon)) / r) * (1 + r) ** (-lag)


def q(x, p):
    x = np.asarray(x, dtype=float)
    x = x[np.isfinite(x)]
    return float(np.quantile(x, p)) if x.size else np.nan
