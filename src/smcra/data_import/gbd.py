"""Build data/parameters/dalys_by_stratum.csv (DALYs, YLLs, YLDs by outcome x
sex x race/ethnicity) from a GBD Results Tool download and the CDC WONDER
deaths by age (mortality_by_stratum_age.csv).

The GBD Results Tool serves data only to a signed-in IHME account, so the
download is manual (https://vizhub.healthdata.org/gbd-results/):
  Measure  DALYs, YLLs, YLDs        Metric   Number
  Cause    Ischemic heart disease; Stroke; Diabetes mellitus type 2; Colon and
           rectum cancer; Esophageal, Stomach, Pancreatic, Breast, Uterine,
           Ovarian, Prostate and Kidney cancer
  Location United States of America Sex      Male, Female
  Age      25-29 ... 90-94, 95+ (five-year groups)   Year  latest
Save the CSV in data/raw/gbd/ (every .csv there is read).

GBD does not report US burden by race/ethnicity. Each outcome x sex x ten-year
age band x measure is split across the five race/ethnicity groups in
proportion to that band's CDC WONDER deaths, then summed over age. Splitting
YLDs by deaths is an approximation.
"""

from __future__ import annotations

import logging
import re

import pandas as pd

from .. import config

log = logging.getLogger(__name__)

CAUSE_MAP = {
    "ischemic heart disease": "CHD",
    "stroke": "stroke",
    "diabetes mellitus type 2": "T2_diabetes",
    "colon and rectum cancer": "colorectal_ca",
    **{c: "obesity_cancer" for c in [
        "esophageal cancer", "stomach cancer", "pancreatic cancer", "breast cancer",
        "uterine cancer", "ovarian cancer", "prostate cancer", "kidney cancer"]},
}


def _age_band(s: str) -> str | None:
    m = re.match(r"^(\d+)", str(s))
    if not m:
        return None
    lo = int(m.group(1))
    if lo < 25:
        return None
    if lo >= 85:
        return "85+"
    b = lo - (lo - 25) % 10
    return f"{b}-{b + 9}"


def _col(df: pd.DataFrame, stem: str) -> str:
    for c in (f"{stem}_name", stem):
        if c in df.columns:
            return c
    raise ValueError(f"GBD file has no '{stem}' column")


def main() -> None:
    files = sorted(config.GBD_DIR.rglob("*.csv"))
    if not files:
        raise FileNotFoundError(f"No GBD CSV in {config.GBD_DIR}; see this module's docstring.")
    raw = pd.concat([pd.read_csv(f, dtype=str) for f in files], ignore_index=True)
    g = pd.DataFrame({
        "measure": raw[_col(raw, "measure")], "location": raw[_col(raw, "location")],
        "sex": raw[_col(raw, "sex")], "age": raw[_col(raw, "age")],
        "cause": raw[_col(raw, "cause")].str.strip().str.lower(),
        "metric": raw[_col(raw, "metric")], "year": raw["year"].astype(int),
        "val": raw["val"].astype(float)})
    if set(g["metric"].str.lower()) != {"number"}:
        raise ValueError("GBD file must contain the 'Number' metric only")
    if set(g["location"]) != {"United States of America"}:
        raise ValueError("GBD file must contain the United States only")
    g["measure_key"] = g["measure"].str.extract(r"^(DALY|YLL|YLD)", flags=re.I)[0].str.lower() + "s"
    g["outcome"] = g["cause"].map(CAUSE_MAP)
    g["RIAGENDR"] = g["sex"].str.lower().map({"male": 1, "female": 2})
    g["age_group"] = g["age"].map(_age_band)
    unused = sorted(set(g.loc[g["outcome"].isna(), "cause"]))
    if unused:
        log.warning("Ignoring GBD causes not used by the model: %s", unused)
    year = g["year"].max()
    g = g[(g["year"] == year) & g["outcome"].notna() & g["measure_key"].notna()
          & g["RIAGENDR"].notna() & g["age_group"].notna()]
    missing = {"dalys", "ylls", "ylds"} - set(g["measure_key"])
    if missing:
        raise ValueError(f"GBD file is missing measures {missing}")

    by_age = g.groupby(["outcome", "RIAGENDR", "age_group", "measure_key"], as_index=False)["val"].sum()

    deaths = pd.read_csv(config.PARAMS_DIR / "mortality_by_stratum_age.csv")
    deaths["share"] = deaths["observed_deaths"] / deaths.groupby(
        ["outcome", "RIAGENDR", "age_group"])["observed_deaths"].transform("sum")
    sex_share = deaths.groupby(["outcome", "RIAGENDR", "race_eth"], as_index=False)["observed_deaths"].sum()
    sex_share["share_all"] = sex_share["observed_deaths"] / sex_share.groupby(
        ["outcome", "RIAGENDR"])["observed_deaths"].transform("sum")

    alloc = by_age.merge(deaths[["outcome", "RIAGENDR", "age_group", "race_eth", "share"]],
                         on=["outcome", "RIAGENDR", "age_group"], how="left")
    alloc = alloc.merge(sex_share[["outcome", "RIAGENDR", "race_eth", "share_all"]],
                        on=["outcome", "RIAGENDR", "race_eth"], how="left")
    alloc["share"] = alloc["share"].where(alloc["share"].notna(), alloc["share_all"])
    alloc["value"] = alloc["val"] * alloc["share"]

    stratum = (alloc.pivot_table(index=["outcome", "RIAGENDR", "race_eth"], columns="measure_key",
                                 values="value", aggfunc="sum", fill_value=0)
               .add_prefix("observed_").reset_index())
    stratum.columns.name = None
    stratum = stratum[["outcome", "RIAGENDR", "race_eth", "observed_dalys", "observed_ylls",
                       "observed_ylds"]]
    for m in ("dalys", "ylls", "ylds"):
        a = by_age.loc[by_age["measure_key"] == m, "val"].sum()
        b = stratum[f"observed_{m}"].sum()
        if abs(a - b) / a > 1e-3:
            raise ValueError(f"Race allocation did not preserve the {m} total")
    gap = (stratum["observed_ylls"] + stratum["observed_ylds"] - stratum["observed_dalys"]).abs() \
        / stratum["observed_dalys"]
    if (gap > 0.01).any():
        log.warning("YLL + YLD differs from DALYs by > 1%% in %d strata", int((gap > 0.01).sum()))
    stratum[["observed_dalys", "observed_ylls", "observed_ylds"]] = \
        stratum[["observed_dalys", "observed_ylls", "observed_ylds"]].round().astype("int64")
    stratum = stratum.sort_values(["outcome", "RIAGENDR", "race_eth"])
    stratum.to_csv(config.PARAMS_DIR / "dalys_by_stratum.csv", index=False)
    by_age.rename(columns={"measure_key": "measure", "val": "value"}).assign(gbd_year=year) \
        .to_csv(config.PARAMS_DIR / "gbd_burden_by_age.csv", index=False)
    tot = stratum.groupby("outcome")[["observed_dalys", "observed_ylls", "observed_ylds"]].sum()
    tot["yld_share"] = tot["observed_ylds"] / tot["observed_dalys"]
    log.info("GBD %d burden written (%d strata):\n%s", year, len(stratum), tot.round(3).to_string())


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
