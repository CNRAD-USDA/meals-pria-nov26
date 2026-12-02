"""Refresh the household food-cost inputs (all public):

  data/reference/ppnap_prices.csv
                         USDA ERS Purchase to Plate National Average Prices,
                         2015/2016 and 2017/2018 releases (price per 100 g);
                         shared reference data (RIA Section 11 uses it)
  cpi_food_at_home.csv   BLS CPI-U food at home (CUUR0000SAF11), annual;
                         only refreshed when BLS_CONTACT_EMAIL is set,
                         because BLS refuses requests without a contact
  population_by_age.csv  Census Vintage 2024 population by single year of age
"""

from __future__ import annotations

import io
import logging
import os
import zipfile

import pandas as pd
import requests

from .. import config

log = logging.getLogger(__name__)

PPNAP_URL = ("https://www.ers.usda.gov/media/6557/"
             "purchase-to-plate-national-average-prices-for-nhanes-csv-format.zip")
CPI_URL = "https://download.bls.gov/pub/time.series/cu/cu.data.11.USFoodBeverage"
CENSUS_URL = ("https://www2.census.gov/programs-surveys/popest/datasets/2020-2024/national/asrh/"
              "nc-est2024-agesex-res.csv")
UA = "school-meal-cra parameter refresh (non-commercial research)"


def get(url: str, ua: str = UA) -> bytes:
    r = requests.get(url, timeout=300, headers={"User-Agent": ua})
    r.raise_for_status()
    return r.content


def main() -> None:
    z = zipfile.ZipFile(io.BytesIO(get(PPNAP_URL)))
    name = next(n for n in z.namelist() if "average_prices" in n.lower() and n.endswith(".csv"))
    pp = pd.read_csv(z.open(name), dtype=str, encoding="cp1252")
    pp = pp[pp["year"].isin(["2015/2016", "2017/2018"])]
    out = pd.DataFrame(dict(ppnap_cycle=pp["year"], food_code=pd.to_numeric(pp["food_code"], errors="coerce"),
                            food_description=pp["food_description"],
                            method_description=pp["method_description"],
                            price_100g_nominal=pd.to_numeric(pp["price_100gm"], errors="coerce")))
    out = out.dropna(subset=["food_code", "price_100g_nominal"]) \
        .drop_duplicates(["ppnap_cycle", "food_code"]).sort_values(["ppnap_cycle", "food_code"])
    out.to_csv(config.PPNAP_PRICES_CSV, index=False, encoding="utf-8")
    log.info("PP-NAP: %d priced food codes", len(out))

    contact = os.environ.get("BLS_CONTACT_EMAIL")
    if contact:
        raw = get(CPI_URL, f"{UA} {contact}").decode()
        cpi = pd.read_csv(io.StringIO(raw), sep="\t", dtype=str)
        cpi.columns = [c.strip() for c in cpi.columns]
        cpi = cpi.apply(lambda s: s.str.strip())
        cpi = cpi[(cpi["series_id"] == "CUUR0000SAF11") & (cpi["period"] == "M13")]
        cpi = pd.DataFrame(dict(year=cpi["year"].astype(int), cpi_food_at_home=cpi["value"].astype(float),
                                series_id=cpi["series_id"]))
        cpi[cpi["year"] >= 2010].to_csv(config.PARAMS_DIR / "cpi_food_at_home.csv", index=False)
        log.info("CPI-U food at home refreshed")
    else:
        log.info("BLS_CONTACT_EMAIL not set: keeping the committed cpi_food_at_home.csv")

    pop = pd.read_csv(io.BytesIO(get(CENSUS_URL)))
    col = sorted(c for c in pop.columns if c.startswith("POPESTIMATE"))[-1]
    pop = pop[(pop["SEX"] == 0) & (pop["AGE"] != 999)]
    pd.DataFrame(dict(age=pop["AGE"], population=pop[col], pop_year=int(col[-4:]))) \
        .to_csv(config.PARAMS_DIR / "population_by_age.csv", index=False)
    log.info("Population by age: %s", col)


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
