"""Derive the adult relative risks that are not taken directly from a paper.

Rebuilds the added-sugars, sodium -> stroke and fruit -> type 2 diabetes rows of
config/relative_risks.csv from their sources, so the values are reproducible:

* added sugars -> CHD, stroke, type 2 diabetes: Wang et al. (2023)
  Supplementary Table S5 gives effects of sugar from sugar-sweetened beverages
  per g/d by age group (data/parameters/wang2023_table_s5.csv, transcribed).
  Log RRs and their CI bounds are averaged with GBD 2023 US DALY weights for
  ages 25+ and scaled to 10 g/d. Ischemic stroke stands in for all stroke.
* added sugars -> obesity-related cancers: Wang's BMI pathway. 10 g/d raises
  BMI by 10 x (normal-weight slope x share BMI < 25 + overweight slope x share
  BMI >= 25), with the share from NHANES adults 25+ (exam weights, 2015-2023);
  times Wang's site RRs per 5 kg/m2 averaged with GBD DALY weights by site.
* sodium -> stroke: Wang S5 (from Miller et al. 2022), DALY-weighted by age.
* fruit -> type 2 diabetes: Li et al. (2014), 0.93 (0.88-0.99) per serving of
  fruit a day, standardised to 106 g; per 100 g = RR^(100/106).

Usage:
  python -m smcra.data_import.derive_rrs           # print derived vs registry values
  python -m smcra.data_import.derive_rrs --write   # write them to config/relative_risks.csv
"""

from __future__ import annotations

import argparse
import csv
import io

import numpy as np
import pandas as pd

from .. import config

AGES = ["25-34", "35-44", "45-54", "55-64", "65-74", "75+"]
WANG_CSV = config.PARAMS_DIR / "wang2023_table_s5.csv"
GBD_CAUSE = {"CHD": "Ischemic heart disease", "ischemic_stroke": "Stroke", "stroke": "Stroke",
             "diabetes": "Diabetes mellitus type 2"}
GBD_SITE = {"esophageal_cancer": "Esophageal cancer", "stomach_cancer_cardia": "Stomach cancer",
            "pancreatic_cancer": "Pancreatic cancer", "breast_cancer": "Breast cancer",
            "uterine_cancer": "Uterine cancer", "ovarian_cancer": "Ovarian cancer",
            "prostate_cancer_advanced": "Prostate cancer", "kidney_cancer": "Kidney cancer"}
LI_2014 = (0.93, 0.88, 0.99)  # per serving of fruit/day (BMJ Open 2014)
LI_SERVING_G = 106.0
DECIMALS = 4


def _age_group(name: str) -> str:
    lo = int(name.split("-")[0].split("+")[0].split(" ")[0])
    for bound, label in ((35, "25-34"), (45, "35-44"), (55, "45-54"), (65, "55-64"), (75, "65-74")):
        if lo < bound:
            return label
    return "75+"


def gbd_dalys() -> pd.DataFrame:
    frames = [pd.read_csv(p) for p in sorted(config.GBD_DIR.glob("*.csv"))]
    if not frames:
        raise FileNotFoundError(f"No GBD download in {config.GBD_DIR}")
    g = pd.concat(frames, ignore_index=True)
    g = g[g["measure_name"].str.startswith("DALYs")].copy()
    g["age_group"] = g["age_name"].map(_age_group)
    return g


def overweight_share() -> float:
    """Exam-weighted share of NHANES adults 25+ with BMI >= 25, cycles pooled."""
    parts = []
    for cycle in config.CYCLES:
        demo = pd.read_sas(config.NHANES_DIR / f"DEMO_{cycle}.xpt", format="xport")
        bmx = pd.read_sas(config.NHANES_DIR / f"BMX_{cycle}.xpt", format="xport")
        x = demo.merge(bmx, on="SEQN")
        x = x[(x["RIDAGEYR"] >= 25) & x["BMXBMI"].notna() & (x["WTMEC2YR"] > 0)]
        parts.append(pd.DataFrame({"ow": (x["BMXBMI"] >= 25).astype(float), "w": x["WTMEC2YR"] / x["WTMEC2YR"].sum()}))
    p = pd.concat(parts)
    return float(np.average(p["ow"], weights=p["w"]))


def derive() -> dict[tuple[str, str], tuple[float, float, float]]:
    """{(pathway, outcome): (rr, lower, upper)} in the registry's units."""
    wang = pd.read_csv(WANG_CSV)
    g = gbd_dalys()
    out = {}

    def age_weighted(exposure: str, outcome: str, scale: float) -> tuple[float, float, float]:
        rows = wang[(wang["exposure"] == exposure) & (wang["outcome"] == outcome)].set_index("age_group").loc[AGES]
        d = g[g["cause_name"] == GBD_CAUSE[outcome]].groupby("age_group")["val"].sum().reindex(AGES)
        w = (d / d.sum()).to_numpy()
        return tuple(float(np.exp(scale * np.dot(w, np.log(rows[c].to_numpy())))) for c in ("rr", "lower", "upper"))

    out[("as", "CHD")] = age_weighted("ssb_added_sugar", "CHD", 10)
    out[("as", "stroke")] = age_weighted("ssb_added_sugar", "ischemic_stroke", 10)
    out[("as", "T2_diabetes")] = age_weighted("ssb_added_sugar", "diabetes", 10)
    out[("sodium", "stroke")] = age_weighted("sodium", "stroke", 1)

    p_ow = overweight_share()
    slope = wang[wang["exposure"] == "added_sugar"].set_index("outcome")
    sites = wang[wang["exposure"] == "BMI"].set_index("outcome")
    d = g[g["cause_name"].isin(GBD_SITE.values()) & g["age_group"].isin(AGES)].groupby("cause_name")["val"].sum()
    w = {k: d[v] / d.sum() for k, v in GBD_SITE.items()}
    vals = []
    for col in ("rr", "lower", "upper"):
        dbmi = 10 * ((1 - p_ow) * slope.loc["BMI_normal_weight", col] + p_ow * slope.loc["BMI_overweight", col])
        lnrr = sum(w[k] * np.log(sites.loc[k, col]) for k in GBD_SITE)
        vals.append(float(np.exp(dbmi / 5 * lnrr)))
    out[("as", "obesity_cancer")] = tuple(vals)

    out[("fruit", "T2_diabetes")] = tuple(v ** (100 / LI_SERVING_G) for v in LI_2014)
    return {k: tuple(round(x, DECIMALS) for x in v) for k, v in out.items()}


def registry() -> pd.DataFrame:
    return pd.read_csv(config.RELATIVE_RISKS_CSV)


def write(values: dict) -> None:
    path = config.RELATIVE_RISKS_CSV
    rows = list(csv.DictReader(io.open(path, encoding="utf-8", newline="")))
    for r in rows:
        k = (r["pathway"], r["outcome"])
        if r["set"] == "base" and k in values:
            r["rr"], r["lower"], r["upper"] = (f"{x:g}" for x in values[k])
    with io.open(path, "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--write", action="store_true", help="write the derived values to config/relative_risks.csv")
    args = ap.parse_args(argv)
    values = derive()
    reg = registry()
    base = reg[reg["set"] == "base"].set_index(["pathway", "outcome"])
    for k, v in values.items():
        cur = tuple(base.loc[k, ["rr", "lower", "upper"]]) if k in base.index else None
        print(f"{k[0]:>7} -> {k[1]:<15} derived {v}  registry {cur}")
    if args.write:
        write(values)
        print(f"Wrote {config.RELATIVE_RISKS_CSV}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
