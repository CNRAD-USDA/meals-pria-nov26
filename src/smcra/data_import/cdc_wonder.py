"""Pull cause-specific deaths from CDC WONDER (Underlying Cause of Death,
2018-2024, Single Race, database D158) and write:

  data/parameters/mortality_by_stratum.csv      outcome x sex x race (CRA input)
  data/parameters/mortality_by_age.csv          outcome x age band (coverage ramp)
  data/parameters/mortality_by_stratum_age.csv  outcome x sex x race x age
                                                (GBD race split, smcra.data_import.gbd)

Deaths are annual averages over 2018, 2019, 2022, 2023 and 2024 (2020-2021,
the pandemic peak, are skipped), ages 25+. WONDER suppresses cells with fewer
than 10 deaths; they are imputed as 5 and the imputed share is recorded.
One query per outcome, 60 s apart, as WONDER asks of API users.

API reference: https://wonder.cdc.gov/wonder/help/WONDER-API.html
"""

from __future__ import annotations

import logging
import time
from xml.sax.saxutils import escape

import pandas as pd
import requests
from lxml import etree

from .. import config

log = logging.getLogger(__name__)

URL = "https://wonder.cdc.gov/controller/datarequest/D158"
YEARS = ["2018", "2019", "2022", "2023", "2024"]
AGES = ["25-34", "35-44", "45-54", "55-64", "65-74", "75-84", "85+"]
DISEASES = {
    "CHD": ["I20-I25"],
    "stroke": ["I60-I69"],
    "T2_diabetes": ["E11"],
    "colorectal_ca": ["C18", "C19", "C20"],
    "obesity_cancer": ["C15", "C16", "C25", "C50", "C54", "C56", "C61", "C64"],
}
ALL_VALUES = ["V4", "V5", "V51", "V52", "V7", "V11", "V12", "V17", "V18", "V19", "V20",
              "V21", "V22", "V23", "V24", "V25", "V42", "V43", "V44", "V45"]


def request_xml(icd: list[str]) -> str:
    p: dict[str, list[str]] = {}

    def put(k, *v):
        p[k] = list(v)

    put("accept_datause_restrictions", "true")
    put("O_ucd", "D158.V2")
    p["F_D158.V2"] = icd
    put("I_D158.V2", " ".join(icd))
    put("V_D158.V2", "")
    put("O_V2_fmode", "freg")
    p["F_D158.V1"] = YEARS
    p["V_D158.V1"] = YEARS
    put("I_D158.V1", " ".join(YEARS))
    put("O_V1_fmode", "freg")
    put("O_location", "D158.V9")
    for v in ("V9", "V10", "V27", "V30", "V31"):
        put(f"F_D158.{v}", "*All*")
        put(f"V_D158.{v}", "")
        put(f"O_{v}_fmode", "freg")
    for v in ("V9", "V10", "V27"):
        put(f"I_D158.{v}", "*All* (The United States)")
    for v in ALL_VALUES:
        put(f"V_D158.{v}", "*All*")
    put("V_D158.V6", "00")
    p["V_D158.V5"] = AGES
    put("B_1", "D158.V7")
    put("B_2", "D158.V17")
    put("B_3", "D158.V42")
    put("B_4", "D158.V5")
    put("B_5", "*None*")
    put("M_1", "D158.M1")
    put("M_2", "D158.M2")
    put("M_3", "D158.M3")
    for k, v in dict(O_age="D158.V5", O_race="D158.V42", O_urban="D158.V19", O_aar="aar_none",
                     O_aar_pop="0000", O_rate_per="100000", O_precision="1", O_show_totals="false",
                     O_show_zeros="true", O_show_suppressed="true", O_timeout="300", O_mmode="on",
                     O_javascript="on").items():
        put(k, v)
    put("action-Send", "Send")
    body = "".join("<parameter><name>{}</name>{}</parameter>".format(
        k, "".join(f"<value>{escape(x)}</value>" for x in v)) for k, v in p.items())
    return f"<request-parameters>{body}</request-parameters>"


def query(icd: list[str]) -> bytes:
    for attempt in range(4):
        r = requests.post(URL, data={"request_xml": request_xml(icd),
                                     "accept_datause_restrictions": "true"}, timeout=300)
        if r.status_code == 200:
            return r.content
        log.warning("WONDER HTTP %d; retrying", r.status_code)
        time.sleep(10 * 2 ** attempt)
    raise RuntimeError(f"CDC WONDER failed: HTTP {r.status_code}\n{r.text[:1000]}")


def parse(raw: bytes, outcome: str) -> pd.DataFrame:
    """Rows are <r> of <c> cells; label cells (attribute l) span rows, so a row
    with k labels supplies the LAST k grouping variables."""
    doc = etree.fromstring(raw)
    rows = doc.findall(".//data-table/r")
    if not rows:
        msgs = " | ".join(m.text or "" for m in doc.iter("message"))
        raise RuntimeError(f"No data rows for {outcome}: {msgs}")
    dims = ["sex", "hispanic", "race", "age"]
    cur = [None] * 4
    out = []
    for r in rows:
        cells = r.findall("c")
        labels = [c.get("l") for c in cells if c.get("l") is not None]
        vals = [c.get("v") for c in cells if c.get("l") is None]
        if labels:
            cur[4 - len(labels):] = labels
        out.append(dict(zip(dims, cur), deaths=vals[0]))
    df = pd.DataFrame(out)
    df["outcome"] = outcome
    return df


def main() -> None:
    frames = []
    for i, (outcome, icd) in enumerate(DISEASES.items()):
        if i:
            log.info("waiting 60 s between WONDER queries")
            time.sleep(60)
        log.info("Querying %s (%s)", outcome, ", ".join(icd))
        frames.append(parse(query(icd), outcome))
    df = pd.concat(frames, ignore_index=True)
    df["RIAGENDR"] = df["sex"].str.lower().map({"male": 1, "female": 2})
    df = df[df["RIAGENDR"].notna()].copy()
    df["RIAGENDR"] = df["RIAGENDR"].astype(int)
    hisp = df["hispanic"].str.lower().str.startswith("hispanic or latino")
    race = df["race"].str.lower()
    df["race_eth"] = "Other"
    df.loc[race.str.startswith("white"), "race_eth"] = "NHW"
    df.loc[race.str.startswith("black"), "race_eth"] = "NHB"
    df.loc[race.str.startswith("asian"), "race_eth"] = "NHAsian"
    df.loc[hisp, "race_eth"] = "Hispanic"
    df["age_group"] = df["age"].str.replace("years", "").str.strip()
    df["suppressed"] = df["deaths"].eq("Suppressed")
    df["deaths_n"] = pd.to_numeric(df["deaths"].where(~df["suppressed"], "5").str.replace(",", ""))
    n = len(YEARS)

    def agg(keys, rnd=True):
        g = df.groupby(keys)
        out = pd.DataFrame({"observed_deaths": g["deaths_n"].sum() / n,
                            "imputed_share": g.apply(lambda x: x.loc[x["suppressed"], "deaths_n"].sum()
                                                     / x["deaths_n"].sum(), include_groups=False)})
        if rnd:
            out["observed_deaths"] = out["observed_deaths"].round().astype(int)
        return out.reset_index()

    agg(["outcome", "RIAGENDR", "race_eth"]).to_csv(config.PARAMS_DIR / "mortality_by_stratum.csv", index=False)
    agg(["outcome", "age_group"]).to_csv(config.PARAMS_DIR / "mortality_by_age.csv", index=False)
    agg(["outcome", "RIAGENDR", "race_eth", "age_group"], rnd=False) \
        .to_csv(config.PARAMS_DIR / "mortality_by_stratum_age.csv", index=False)
    log.info("Wrote mortality_by_stratum/age/stratum_age.csv. Re-run smcra.data_import.gbd "
             "so the GBD race split uses the new deaths.")


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
