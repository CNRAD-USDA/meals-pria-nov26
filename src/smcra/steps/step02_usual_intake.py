"""Step 02 - person-day totals and (optionally) NCI usual-intake distributions.

Always writes data/processed/children_person_day.parquet and
adults_person_day.parquet (one row per person per recall day); steps 05, 07
and 10 use the adult file for mean energy intake.

The usual-intake distributions are estimated with the NCI method
(MIXTRAN/DISTRIB), for which there is no Python implementation, with the R
package nciusual (v0.5.0 or later):

* R/usual_intake.R: children's usual intakes for the descriptive Table 1;
* R/adult_wholegrain_usual.R: adults' usual whole-grain intake by sex x
  race/ethnicity, for the nonlinear whole-grain dose-response sensitivity
  (steps 07 and 09).

The base case uses neither. If Rscript or nciusual is not available the step
logs a message and skips them; outputs from an earlier run are reused, and
otherwise Table 1 and the nonlinear sensitivity are omitted. Rscript is taken
from the PATH, else from the newest default Windows install
(C:/Program Files/R/R-*/bin). Set SMCRA_SKIP_R=1 to skip deliberately.
"""

from __future__ import annotations

import glob
import logging
import re
import os
import shutil
import subprocess
from pathlib import Path

import pandas as pd

from .. import config

log = logging.getLogger(__name__)

KEYS = ["SEQN", "cycle", "day", "RIDAGEYR", "RIAGENDR", "race_eth", "SDMVSTRA",
        "SDMVPSU", "WTDRD1", "WTDR2D", "weekend"]


def person_day_children(df: pd.DataFrame) -> pd.DataFrame:
    d = df.assign(
        school_as_g=df["added_sugars_g"] * df["is_school"],
        school_wholegrain_g=df["whole_grain_g"] * df["is_school"],
        school_juice_cupeq=df["juice_cup_eq"] * df["is_school"],
        fried_fat_school_g=df["fat_g"] * df["is_fried_school"],
    )
    out = d.groupby(KEYS + ["grade_group"], as_index=False, dropna=False).agg(
        total_added_sugars_g=("added_sugars_g", "sum"),
        total_sodium_mg=("sodium_mg", "sum"),
        total_wholegrain_g=("whole_grain_g", "sum"),
        total_fruit_cupeq=("fruit_cup_eq", "sum"),
        total_juice_cupeq=("juice_cup_eq", "sum"),
        total_kcal=("energy_kcal", "sum"),
        school_as_g=("school_as_g", "sum"),
        school_wholegrain_g=("school_wholegrain_g", "sum"),
        school_juice_cupeq=("school_juice_cupeq", "sum"),
        fried_fat_school_g=("fried_fat_school_g", "sum"),
    )
    return out


def person_day_adults(df: pd.DataFrame) -> pd.DataFrame:
    return df.groupby(KEYS + ["age_group_adult"], as_index=False, dropna=False).agg(
        total_added_sugars_g=("added_sugars_g", "sum"),
        total_sodium_mg=("sodium_mg", "sum"),
        total_wholegrain_g=("whole_grain_g", "sum"),
        total_fruit_cupeq=("fruit_cup_eq", "sum"),
        total_juice_cupeq=("juice_cup_eq", "sum"),
        total_kcal=("energy_kcal", "sum"),
        total_satfat_g=("satfat_g", "sum"),
    )


def find_rscript() -> str | None:
    """Rscript on the PATH, else the newest default Windows install."""
    found = shutil.which("Rscript")
    if found:
        return found
    versioned = []
    for p in glob.glob("C:/Program Files/R/R-*/bin/Rscript.exe"):
        m = re.fullmatch(r"R-(\d+)\.(\d+)\.(\d+)", Path(p).parts[-3])
        if m:  # skip folders such as R-devel that have no plain version number
            versioned.append((tuple(int(x) for x in m.groups()), p))
    return max(versioned)[1] if versioned else None


R_SCRIPTS = [  # script, log name, output, what is omitted if it fails
    ("usual_intake.R", "usual_intake_R.log", "usual_intake_summary.csv", "Table 1"),
    ("adult_wholegrain_usual.R", "adult_wholegrain_usual_R.log", "adult_wholegrain_usual.csv",
     "the nonlinear whole-grain sensitivity"),
]


def run_r() -> bool:
    if os.environ.get("SMCRA_SKIP_R"):
        log.info("SMCRA_SKIP_R set: skipping the NCI usual-intake steps (Table 1, nonlinear whole-grain "
                 "sensitivity); earlier outputs are reused if they match the current inputs.")
        return False
    rscript = find_rscript()
    if rscript is None:
        log.warning("Rscript not found: skipping NCI usual-intake distributions. Table 1 and the nonlinear "
                    "whole-grain sensitivity use earlier outputs if they match the current inputs, else are "
                    "omitted; the base case does not depend on them. See docs/user_guide.md.")
        return False
    ok = True
    for name, log_name, output, omitted in R_SCRIPTS:
        script = config.R_DIR / name
        r_log = config.LOG_DIR / log_name
        log.info("Running %s (NCI MIXTRAN/DISTRIB via nciusual); progress in %s", script, r_log)
        with open(r_log, "w", encoding="utf-8") as fh:
            res = subprocess.run([rscript, str(script), str(config.PROCESSED_DIR)],
                                 stdout=fh, stderr=subprocess.STDOUT, text=True)
        if res.returncode != 0:
            tail = "\n".join(r_log.read_text(encoding="utf-8", errors="replace").splitlines()[-15:])
            log.warning("R step %s failed (see %s); %s will be omitted. Last lines:\n%s",
                        name, r_log, omitted, tail)
            ok = False
            continue
        config.record_r_inputs(output)
    return ok


def main() -> None:
    config.ensure_dirs()
    kids = config.load("nhanes_children")
    adults = config.load("nhanes_adults")
    kpd = person_day_children(kids)
    apd = person_day_adults(adults)
    config.save(kpd, "children_person_day")
    config.save(apd, "adults_person_day")
    # CSV copies for the R step
    kpd.to_csv(config.PROCESSED_DIR / "children_person_day.csv", index=False)
    apd.to_csv(config.PROCESSED_DIR / "adults_person_day.csv", index=False)
    log.info("Person-days: %d children, %d adults", len(kpd), len(apd))
    for v in ["total_added_sugars_g", "total_wholegrain_g", "total_fruit_cupeq",
              "total_juice_cupeq", "school_as_g", "fried_fat_school_g"]:
        log.info("  %-22s %5.1f%% of child person-days > 0, mean %.2f",
                 v, 100 * (kpd[v] > 0).mean(), kpd[v].mean())
    run_r()


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
