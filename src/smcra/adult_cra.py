"""Adult comparative risk assessment, shared by the point estimate (step 05),
the Monte Carlo and one-way arms (step 07) and the persistence sweep (10):

  childhood dietary change x persistence -> adult intake change
    -> potential impact fraction (PIF) per pathway and outcome
    -> joint PIF (multiplicative) per stratum
    -> grade groups collapsed into adult sex x race strata
    -> x observed burden (deaths, YLLs, YLDs, DALYs) = burden averted

Mean-shift PIF: for an exposure change d and an RR per unit, PIF = 1 - RR^d,
where d is the signed change in the exposure (negative for a reduction).
"""

from __future__ import annotations

import logging

import numpy as np
import pandas as pd

from . import config, rr as rrmod

log = logging.getLogger(__name__)

MEASURES = ["deaths", "ylls", "ylds", "dalys"]
STRATA = ["RIAGENDR", "race_eth"]
DALY_TOLERANCE = 0.01


# ── Burden ──────────────────────────────────────────────────────────────────
def load_burden() -> pd.DataFrame:
    """Outcome x sex x race rows: observed deaths (CDC WONDER) and DALYs,
    YLLs and YLDs (GBD). Stops if the YLL/YLD split is missing."""
    mort = pd.read_csv(config.PARAMS_DIR / "mortality_by_stratum.csv")
    dalys = pd.read_csv(config.PARAMS_DIR / "dalys_by_stratum.csv")
    need = ["observed_dalys", "observed_ylls", "observed_ylds"]
    for c in need:
        if c not in dalys.columns:
            raise ValueError(f"dalys_by_stratum.csv has no {c} column")
        dalys[c] = pd.to_numeric(dalys[c], errors="coerce")
    blank = dalys[dalys[need].isna().any(axis=1)]
    if len(blank):
        raise ValueError(
            f"dalys_by_stratum.csv: {len(blank)} rows have no YLL/YLD values. Run "
            "`python -m smcra.data_import.gbd` to build them from the GBD download "
            "(docs/user_guide.md, 'Disease burden').")
    gap = (dalys["observed_ylls"] + dalys["observed_ylds"] - dalys["observed_dalys"]).abs() \
        / dalys["observed_dalys"].clip(lower=1)
    if (gap > DALY_TOLERANCE).any():
        raise ValueError("dalys_by_stratum.csv: YLL + YLD differs from DALYs by more than 1%")
    burden = mort[["outcome", "RIAGENDR", "race_eth", "observed_deaths"]].merge(
        dalys[["outcome", "RIAGENDR", "race_eth"] + need],
        on=["outcome", "RIAGENDR", "race_eth"], how="outer")
    if burden[["observed_deaths", "observed_dalys"]].isna().any().any():
        log.warning("Some burden strata appear in only one of the mortality/DALY files; "
                    "the missing measure is treated as zero.")
    return burden.fillna({c: 0 for c in ["observed_deaths"] + need})


def mean_adult_kcal(adults_pd: pd.DataFrame, fallback: float = 2000.0) -> float:
    ok = adults_pd["total_kcal"].notna() & adults_pd["WTDRD1"].notna()
    if not ok.any():
        return fallback
    k = float(np.average(adults_pd.loc[ok, "total_kcal"], weights=adults_pd.loc[ok, "WTDRD1"]))
    return k if k > 0 else fallback


# ── Exposure changes ────────────────────────────────────────────────────────
def adult_exposure_changes(means: pd.DataFrame, persistence: float, adult_kcal: float,
                           grain_overlap: str = config.GRAIN_OVERLAP) -> pd.DataFrame:
    """Signed adult exposure changes in each RR's unit (negative = less).

    grain_overlap: in a combination with both the sugar rule and 100% whole
    grains, the sugar cut on grain items also converted to whole grain
    (mean_delta_as_grain_overlap_gd) is counted under whole grains only
    ("whole_grain", base case) or under both pathways ("independent")."""
    m = means
    p = persistence
    out = m[["scenario", "grade_group", "RIAGENDR", "race_eth", "pop_wt"]].copy()
    as_credit = m["mean_delta_added_sugars_gd"]
    if grain_overlap == "whole_grain" and "mean_delta_as_grain_overlap_gd" in m:
        as_credit = as_credit - m["mean_delta_as_grain_overlap_gd"].fillna(0)
    elif grain_overlap not in ("whole_grain", "independent"):
        raise ValueError(f"grain_overlap must be 'whole_grain' or 'independent', not {grain_overlap!r}")
    out["x_as"] = -as_credit * p / 10.0
    out["x_sodium"] = -m["mean_delta_sodium_mgd"] * p / 1000.0
    out["x_wg"] = m["mean_delta_wholegrain_gd"] * p / 30.0
    out["x_fruit"] = m["mean_delta_fruit_cupeq_d"] * p * config.G_PER_CUPEQ_FRUIT / 100.0
    out["x_juice"] = -m["mean_delta_juice_cupeq_d"] * p * config.G_PER_CUPEQ_JUICE / 100.0
    # satfat: g/day -> % of energy; sign: positive delta = reduction
    out["x_satfat"] = -m["mean_delta_satfat_gd"] * p * config.KCAL_PER_G_FAT / adult_kcal * 100
    # fried servings/day -> servings/week
    out["x_fried"] = -m["mean_delta_fried_servings_d"] * p * 7
    out["x_yogurt"] = m["mean_delta_yogurt_gd"] * p / 50.0
    out["x_pm"] = m["mean_delta_procmeat_gd"] * p / 50.0
    return out


PATHWAYS = ["as", "sodium", "wg", "fruit", "juice", "satfat", "fried", "yogurt", "pm"]
WG_GRAMS_PER_UNIT = 30.0  # x_wg is in units of 30 g/day


# ── Nonlinear whole-grain dose-response (sensitivity) ───────────────────────
def load_adult_wg_usual(required: bool = True) -> dict[tuple[int, str], np.ndarray] | None:
    """{(sex, race/ethnicity): percentiles 1-99 of adults' usual whole-grain
    intake, g/day} from the NCI step (R/adult_wholegrain_usual.R)."""
    path = config.ADULT_WG_USUAL_CSV
    if not config.r_output_current(path.name):
        if required:
            raise FileNotFoundError(f"{path} is missing or was computed from other inputs: run step 02 with R "
                                    "and nciusual installed")
        return None
    t = pd.read_csv(path)
    t = t[t["subgroup"].ne("Overall")]
    if not t["converged"].all():
        raise ValueError("adult_wholegrain_usual.csv: MIXTRAN did not converge")
    cols = [f"p{i}" for i in range(1, 100)]
    out = {}
    for r in t.itertuples():
        sex, race = str(r.subgroup).split("|")
        out[(int(float(sex)), race)] = t.loc[r.Index, cols].to_numpy(float)
    return out


def nonlinear_wg_pif(delta_g: np.ndarray, usual: np.ndarray, curve: dict[str, np.ndarray]) -> np.ndarray:
    """PIF for a shift of delta_g g/day added to a usual-intake distribution
    (rows of percentiles, equally weighted): 1 - E[RR(X + d)] / E[RR(X)], with
    log RR interpolated linearly between curve points and held flat beyond."""
    log_rr = np.log(curve["rr"])
    rr_at = lambda x: np.exp(np.interp(x, curve["g"], log_rr))  # noqa: E731
    base = rr_at(usual).mean(axis=1)
    shifted = rr_at(usual + delta_g[:, None]).mean(axis=1)
    return 1 - shifted / base


def nonlinear_wg_inputs() -> dict | None:
    """Curves and adult usual-intake percentiles for the sensitivity, or None
    if the usual-intake file has not been produced."""
    usual = load_adult_wg_usual(required=False)
    return None if usual is None else {"curves": rrmod.nonlinear_curves("wg"), "usual": usual}


def pifs(exposure: pd.DataFrame, rrs: dict[str, dict[str, float]],
         nonlinear_wg: dict | None = None) -> pd.DataFrame:
    """Long table: one row per stratum x outcome with per-pathway and joint
    PIFs. A harmful change (e.g. the breakfast scenario's processed meat) gives a negative
    PIF, i.e. excess burden.

    nonlinear_wg (sensitivity): {"curves": {outcome: curve}, "usual": {(sex, race):
    percentiles}}. For the outcomes it has a curve for, the whole-grain PIF
    averages the nonlinear RR over the adult stratum's usual-intake distribution
    instead of the mean-shift 1 - RR^x."""
    if nonlinear_wg is not None:
        keys = list(zip(exposure["RIAGENDR"].astype(float).astype(int), exposure["race_eth"]))
        missing = sorted(set(keys) - set(nonlinear_wg["usual"]))
        if missing:
            raise KeyError(f"adult whole-grain usual intake has no stratum for {missing}")
        usual_rows = np.vstack([nonlinear_wg["usual"][k] for k in keys])
    rows = []
    for outcome in config.OUTCOMES:
        df = exposure.copy()
        df["outcome"] = outcome
        one_minus = np.ones(len(df))
        for pw in PATHWAYS:
            r = rrs.get(pw, {}).get(outcome)
            if r is None:
                df[f"pif_{pw}"] = 0.0
                continue
            if pw == "wg" and nonlinear_wg is not None and outcome in nonlinear_wg["curves"]:
                delta_g = df["x_wg"].to_numpy() * WG_GRAMS_PER_UNIT
                pif = nonlinear_wg_pif(delta_g, usual_rows, nonlinear_wg["curves"][outcome])
                df["pif_wg"] = pif
                one_minus = one_minus * (1 - pif)
                continue
            pif = 1 - np.power(r, df[f"x_{pw}"].to_numpy())
            df[f"pif_{pw}"] = pif
            one_minus = one_minus * (1 - pif)
        df["pif_joint"] = 1 - one_minus
        rows.append(df)
    return pd.concat(rows, ignore_index=True)


def collapse_to_adult_strata(p: pd.DataFrame, extra: list[str] | None = None) -> pd.DataFrame:
    """Every grade group maps to the same adult population, so the adult PIF
    is the child-population-weighted mean over grade groups."""
    keys = ["scenario", "outcome"] + STRATA + (extra or [])
    w = p["pop_wt"].to_numpy()
    tmp = p[keys].copy()
    tmp["wx"] = p["pif_joint"].to_numpy() * w
    tmp["w"] = w
    g = tmp.groupby(keys, as_index=False)[["wx", "w"]].sum()
    g["pif_joint"] = g["wx"] / g["w"]
    return g[keys + ["pif_joint"]]


def apply_to_burden(pif_adult: pd.DataFrame, burden: pd.DataFrame) -> pd.DataFrame:
    out = pif_adult.merge(burden, on=["outcome"] + STRATA, how="left")
    for m in MEASURES:
        out[f"{m}_averted"] = out["pif_joint"] * out[f"observed_{m}"].fillna(0)
    return out


def summarise(averted: pd.DataFrame, extra: list[str] | None = None) -> pd.DataFrame:
    keys = ["scenario", "outcome"] + (extra or [])
    return averted.groupby(keys, as_index=False)[[f"{m}_averted" for m in MEASURES]].sum()


def run(means: pd.DataFrame, burden: pd.DataFrame, persistence: float, adult_kcal: float,
        rrs: dict | None = None, detail: bool = False,
        grain_overlap: str = config.GRAIN_OVERLAP, nonlinear_wg: dict | None = None) -> pd.DataFrame:
    """Scenario x outcome totals of deaths, YLLs, YLDs and DALYs averted
    (annual, at steady state), or the stratum detail with detail=True.
    nonlinear_wg: see pifs (whole-grain dose-response sensitivity)."""
    rrs = rrs or rrmod.point_rrs()
    exp = adult_exposure_changes(means, persistence, adult_kcal, grain_overlap)
    averted = apply_to_burden(collapse_to_adult_strata(pifs(exp, rrs, nonlinear_wg)), burden)
    return averted if detail else summarise(averted)


def run_many(means: pd.DataFrame, burden: pd.DataFrame, persistence: float, adult_kcal: float,
             rr_draws: list[dict]) -> pd.DataFrame:
    """Vectorised Monte Carlo: one RR set per draw; returns sim_id x scenario
    x outcome burden averted."""
    exp = adult_exposure_changes(means, persistence, adult_kcal)
    weights = exp["pop_wt"].to_numpy()
    strat = exp[["scenario"] + STRATA].copy()
    # grouping index for collapsing grade groups
    gkey = strat.astype(str).agg("|".join, axis=1)
    codes, uniq = pd.factorize(gkey)
    wsum = np.bincount(codes, weights=weights)
    first = strat.groupby(codes).first().reset_index(drop=True)
    burden_idx = {o: burden[burden["outcome"] == o].set_index(STRATA) for o in config.OUTCOMES}

    n = len(rr_draws)
    scen = first["scenario"].to_numpy()
    scen_codes, scen_names = pd.factorize(scen)
    # G x S indicator for summing adult strata into scenarios
    ind = np.zeros((len(scen), len(scen_names)))
    ind[np.arange(len(scen)), scen_codes] = 1.0
    # G' x G indicator for collapsing grade-group rows into adult strata
    collapse = np.zeros((len(exp), len(uniq)))
    collapse[np.arange(len(exp)), codes] = weights
    collapse /= wsum[None, :]

    frames = []
    for outcome in config.OUTCOMES:
        one_minus = np.ones((n, len(exp)))
        for pw in PATHWAYS:
            r = np.array([d.get(pw, {}).get(outcome, np.nan) for d in rr_draws])
            if np.isnan(r).all():
                continue
            x = exp[f"x_{pw}"].to_numpy()
            one_minus *= np.power(r[:, None], x[None, :])
        pif_adult = (1 - one_minus) @ collapse                # n x G
        b = burden_idx[outcome].reindex(pd.MultiIndex.from_frame(first[STRATA])).fillna(0)
        cols = {}
        for m in MEASURES:
            cols[f"{m}_averted"] = ((pif_adult * b[f"observed_{m}"].to_numpy()[None, :]) @ ind).ravel()
        df = pd.DataFrame(cols)
        df.insert(0, "outcome", outcome)
        df.insert(0, "scenario", np.tile(scen_names, n))
        df.insert(0, "sim_id", np.repeat(np.arange(1, n + 1), len(scen_names)))
        frames.append(df)
    return pd.concat(frames, ignore_index=True)
