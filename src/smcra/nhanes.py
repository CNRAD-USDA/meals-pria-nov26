"""Download, read and harmonise NHANES and FPED files.

NHANES public files are SAS transport (.xpt) files served from
https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/<start year>/DataFiles/<TABLE>.xpt.
They are cached under data/raw/nhanes/ so a re-run does not download again.
FPED per-100 g food databases (FPED_1516.xls, FPED_1720.xls) are downloaded
from USDA ARS into data/raw/fped/ in the same way.
"""

from __future__ import annotations

import logging
import os
import time
from pathlib import Path

import numpy as np
import pandas as pd
import requests

from . import config

log = logging.getLogger(__name__)

NHANES_URL = "https://wwwn.cdc.gov/Nchs/Data/Nhanes/Public/{year}/DataFiles/{table}.xpt"
FPED_URL = "https://www.ars.usda.gov/ARSUserFiles/80400530/apps/FPED_{key}.xls"
USER_AGENT = "school-meal-cra (non-commercial research; python requests)"


def _download(url: str, dest: Path, tries: int = 4) -> Path:
    dest.parent.mkdir(parents=True, exist_ok=True)
    last = None
    for attempt in range(tries):
        try:
            with requests.get(url, stream=True, timeout=300,
                              headers={"User-Agent": USER_AGENT}) as r:
                r.raise_for_status()
                ctype = r.headers.get("content-type", "")
                if "html" in ctype.lower():
                    raise RuntimeError(f"{url} returned an HTML page, not a data file")
                tmp = dest.with_suffix(dest.suffix + ".part")
                with open(tmp, "wb") as fh:
                    for chunk in r.iter_content(1 << 20):
                        fh.write(chunk)
                tmp.replace(dest)
                return dest
        except requests.HTTPError as exc:
            if exc.response is not None and 400 <= exc.response.status_code < 500:
                raise RuntimeError(f"{url}: HTTP {exc.response.status_code}") from exc
            last = exc
            wait = 5 * 2 ** attempt
            log.warning("Download failed (%s); retrying in %ds", exc, wait)
            time.sleep(wait)
        except Exception as exc:  # network errors: retry with backoff
            last = exc
            wait = 5 * 2 ** attempt
            log.warning("Download failed (%s); retrying in %ds", exc, wait)
            time.sleep(wait)
    raise RuntimeError(f"Could not download {url}: {last}")


def nhanes_table(table: str, cycle: str, required: bool = True) -> pd.DataFrame | None:
    """Return one NHANES table (e.g. 'DEMO', 'DR1IFF') for a cycle suffix."""
    name = f"{table}_{cycle}"
    path = config.NHANES_DIR / f"{name}.xpt"
    if not path.exists():
        url = NHANES_URL.format(year=config.CYCLE_START_YEAR[cycle], table=name)
        log.info("Downloading %s", url)
        try:
            _download(url, path)
        except RuntimeError:
            if required:
                raise
            log.warning("%s is not available", name)
            return None
    df = pd.read_sas(path, format="xport")
    if "SEQN" not in df.columns:
        raise ValueError(f"{name} has no SEQN column")
    df["SEQN"] = df["SEQN"].astype("int64")
    return df


# ── Individual foods ────────────────────────────────────────────────────────
def _standardise_food(df: pd.DataFrame, day: int) -> pd.DataFrame:
    p = f"DR{day}"
    rename = {
        f"{p}FS": "food_source",
        f"{p}IFDCD": "food_code",
        f"{p}IGRMS": "grams",
        f"{p}ISUGR": "total_sugars",
        f"{p}ISODI": "sodium_mg",
        f"{p}IKCAL": "energy_kcal",
        f"{p}ITFAT": "fat_g",
        f"{p}ISFAT": "satfat_g",
        f"{p}_030Z": "meal_occasion",
        f"{p}DAY": "day_of_week",
        f"{p}DRSTZ": "recall_status",
    }
    keep = ["SEQN", "WTDRD1", "WTDR2D"] + [c for c in rename if c in df.columns]
    out = df[keep].rename(columns=rename)
    out["day"] = day
    return out


def food_items(cycle: str) -> pd.DataFrame:
    frames = []
    for day in (1, 2):
        df = nhanes_table(f"DR{day}IFF", cycle)
        frames.append(_standardise_food(df, day))
    out = pd.concat(frames, ignore_index=True)
    out["food_code"] = out["food_code"].astype("int64")
    out["cycle"] = cycle
    return out


def covariates(cycle: str) -> pd.DataFrame:
    demo = nhanes_table("DEMO", cycle)
    demo = demo[["SEQN", "RIDAGEYR", "RIAGENDR", "RIDRETH3", "SDMVSTRA", "SDMVPSU"]]
    bmx = nhanes_table("BMX", cycle, required=False)
    # 2021-2023 replaced the auscultatory BPX table with oscillometric BPXO
    # and renamed its variables.
    bp_table = "BPXO" if config.CYCLE_START_YEAR[cycle] >= 2021 else "BPX"
    bpx = nhanes_table(bp_table, cycle, required=False)
    if bpx is not None:
        bpx = bpx.rename(columns={"BPXOSY1": "BPXSY1", "BPXODI1": "BPXDI1"})
    cov = demo
    if bmx is not None:
        cov = cov.merge(bmx[["SEQN", "BMXBMI"]], on="SEQN", how="left")
    else:
        cov["BMXBMI"] = np.nan
    if bpx is not None:
        cols = [c for c in ("BPXSY1", "BPXDI1") if c in bpx.columns]
        cov = cov.merge(bpx[["SEQN"] + cols], on="SEQN", how="left")
    for c in ("BPXSY1", "BPXDI1"):
        if c not in cov.columns:
            cov[c] = np.nan
    cov["cycle"] = cycle
    return cov


# ── FPED ────────────────────────────────────────────────────────────────────
FPED_COLUMNS = ["F_TOTAL", "F_JUICE", "G_WHOLE", "G_REFINED", "D_MILK",
                "D_YOGURT", "ADD_SUGARS"]


def load_fped(key: str) -> pd.DataFrame:
    """FPED per-100 g database (key '1516' or '1720'), one row per food code."""
    candidates = [config.FPED_DIR / f"FPED_{key}.xls",
                  config.FPED_DIR / f"FPED_{key}.xlsx",
                  config.FPED_DIR / f"fped_{key}.sas7bdat",
                  config.FPED_DIR / f"FPED_{key}.sas7bdat"]
    path = next((p for p in candidates if p.exists()), None)
    if path is None:
        path = _download(FPED_URL.format(key=key), candidates[0])
    if path.suffix.lower() == ".sas7bdat":
        df = pd.read_sas(path, format="sas7bdat", encoding="latin-1")
    else:
        with open(os.devnull, "w") as devnull:   # xlrd prints harmless OLE2 warnings
            df = pd.read_excel(path, engine_kwargs={"logfile": devnull})
    # Column headers carry a unit suffix ("F_JUICE (cup eq.)"); drop it.
    df.columns = [str(c).split(" (")[0].strip().upper() for c in df.columns]
    if "FOODCODE" not in df.columns:
        raise ValueError(f"{path}: no FOODCODE column; is this the per-100 g database?")
    missing = [c for c in FPED_COLUMNS if c not in df.columns]
    if missing:
        raise ValueError(f"{path}: missing FPED columns {missing}")
    out = df[["FOODCODE", "DESCRIPTION"] + FPED_COLUMNS].rename(
        columns={"FOODCODE": "food_code", "DESCRIPTION": "fndds_description"})
    out["food_code"] = pd.to_numeric(out["food_code"], errors="coerce").astype("Int64")
    out = out.dropna(subset=["food_code"]).drop_duplicates("food_code")
    out["food_code"] = out["food_code"].astype("int64")
    log.info("Loaded FPED %s: %d food codes", path.name, len(out))
    return out


# ── Demographic recodes ─────────────────────────────────────────────────────
def recode_race_eth(ridreth3: pd.Series) -> pd.Series:
    """Five groups matching the CDC WONDER / GBD burden files."""
    return pd.Series(
        np.select(
            [ridreth3 == 3, ridreth3 == 4, ridreth3.isin([1, 2]), ridreth3 == 6],
            ["NHW", "NHB", "Hispanic", "NHAsian"],
            default="Other",
        ),
        index=ridreth3.index,
    )


def grade_group(age: pd.Series) -> pd.Series:
    return pd.Series(
        np.select([age.between(5, 10), age.between(11, 13), age.between(14, 18)],
                  ["elementary", "middle", "high"], default=None),
        index=age.index, dtype="object",
    )


def adult_age_group(age: pd.Series) -> pd.Series:
    bins = [25, 35, 45, 55, 65, 75, 200]
    labels = ["25-34", "35-44", "45-54", "55-64", "65-74", "75+"]
    return pd.cut(age, bins=bins, labels=labels, right=False).astype("object")
