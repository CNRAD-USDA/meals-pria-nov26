"""Paths, scenario definitions and model-wide settings.

Policy and behavioral assumptions (added-sugars limits, persistence, discount
rates, school ages, whether adult diet costs count) are read from the shared
assumptions registry, ``config/assumptions.csv`` (rows in section
"cost-benefit", plus the shared ``s1_grain_added_sugars_limit_g`` and
``discount_rate_*``). Published valuation parameters (HHS values, cost of
illness) are in ``config/valuation_parameters.csv``. What remains here are
model settings (paths, scenario labels, Monte Carlo draws and seeds, report
horizons) and physical constants.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from ria.assumptions import SCENARIOS as _LEVELS
from ria.assumptions import Assumptions

log = logging.getLogger(__name__)

_A = ASSUMPTIONS = Assumptions.load()  # the single assumptions registry shared with the RIA cost model

# Repository layout (see README.md): src/smcra/config.py -> repo root is 2 up.
REPO_ROOT = Path(__file__).resolve().parents[2]
ROOT = REPO_ROOT
R_DIR = Path(__file__).resolve().parent / "R"
DATA_DIR = REPO_ROOT / "data" / "cost_benefit"
RAW_DIR = DATA_DIR / "raw"
NHANES_DIR = RAW_DIR / "nhanes"
FPED_DIR = RAW_DIR / "fped"
GBD_DIR = RAW_DIR / "gbd"
PARAMS_DIR = DATA_DIR / "parameters"
PROCESSED_DIR = DATA_DIR / "processed"
OUTPUT_DIR = REPO_ROOT / "outputs" / "cost_benefit"
TABLE_DIR = OUTPUT_DIR / "tables"
FIG_DIR = OUTPUT_DIR / "figures"
LOG_DIR = OUTPUT_DIR / "logs"
VALUATION_PARAMS_CSV = REPO_ROOT / "config" / "valuation_parameters.csv"
# Written by the RIA cost model (`python -m ria`): constant-dollar program
# costs by low/central/high scenario. This is the only cost input to the CBA.
PROGRAM_COSTS_CSV = PARAMS_DIR / "program_costs.csv"
# Also written by the RIA: full-implementation annual food cost of each provision
# that changes what children eat (carried into adulthood; see food_costs.py).
HOUSEHOLD_DIET_COSTS_CSV = PARAMS_DIR / "household_diet_costs.csv"
RELATIVE_RISKS_CSV = REPO_ROOT / "config" / "relative_risks.csv"
# Nonlinear whole-grain dose-response curves (sensitivity only; Aune 2016 Table S13)
# and the adults' usual whole-grain intake they are averaged over (written by
# R/adult_wholegrain_usual.R in step 02).
NONLINEAR_RR_CSV = REPO_ROOT / "config" / "relative_risks_nonlinear.csv"
ADULT_WG_USUAL_CSV = PROCESSED_DIR / "adult_wholegrain_usual.csv"
# Count adults' continued diet costs as a cost in the headline benefit-cost results
# (the benefits assume the diet persists, so its cost does too). Table 8b then shows
# program costs only.
COUNT_HOUSEHOLD_DIET_COSTS = bool(_A.value("cba_count_adult_diet_costs"))
SCHOOL_AGES = (int(_A.num("cba_school_youngest_age")), int(_A.num("cba_school_oldest_age")))
# Shared with the RIA cost model (Section 11 whole-grain prices).
PPNAP_PRICES_CSV = REPO_ROOT / "data" / "reference" / "ppnap_prices.csv"
COST_SCENARIOS = _LEVELS  # low, central, high (shared with the RIA)


# R-step outputs and the processed input each is computed from. A sidecar
# <output>.inputs (a hash of the input) is written when the R step succeeds, so
# an output left over from different NHANES inputs is detected, not reused.
R_OUTPUTS = {
    "usual_intake_summary.csv": "children_person_day.csv",
    "adult_wholegrain_usual.csv": "adults_person_day.csv",
}


def file_fingerprint(path: Path) -> str:
    import hashlib
    return hashlib.sha256(Path(path).read_bytes().replace(b"\r\n", b"\n")).hexdigest()[:16]


def record_r_inputs(output_name: str) -> None:
    """After an R step succeeds, record the fingerprint of the input it used."""
    src = PROCESSED_DIR / R_OUTPUTS[output_name]
    (PROCESSED_DIR / f"{output_name}.inputs").write_text(file_fingerprint(src) + "\n", encoding="utf-8")


def r_output_current(output_name: str) -> bool:
    """True if an R-step output exists and was computed from the current processed input."""
    out, src = PROCESSED_DIR / output_name, PROCESSED_DIR / R_OUTPUTS[output_name]
    side = PROCESSED_DIR / f"{output_name}.inputs"
    if not out.exists():
        return False
    if not (side.exists() and src.exists()):
        log.warning("%s has no record of the inputs it was computed from; rerun step 02 with R to rebuild it. "
                    "It is not used.", output_name)
        return False
    if side.read_text(encoding="utf-8").strip() != file_fingerprint(src):
        log.warning("%s was computed from a different %s than the current one; rerun step 02 with R to rebuild "
                    "it. It is not used.", output_name, R_OUTPUTS[output_name])
        return False
    return True


def ensure_dirs() -> None:
    for d in (NHANES_DIR, FPED_DIR, GBD_DIR, PROCESSED_DIR, TABLE_DIR, FIG_DIR, LOG_DIR):
        d.mkdir(parents=True, exist_ok=True)


# ── Intermediate data I/O ───────────────────────────────────────────────────
def save(df: pd.DataFrame, name: str) -> Path:
    """Write a processed dataset as parquet under data/processed/."""
    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    path = PROCESSED_DIR / f"{name}.parquet"
    df.to_parquet(path, index=False)
    return path


def load(name: str, required: bool = True) -> pd.DataFrame | None:
    path = PROCESSED_DIR / f"{name}.parquet"
    if not path.exists():
        if required:
            raise FileNotFoundError(
                f"{path} not found. Run the pipeline step that writes it first "
                "(see docs/user_guide.md, 'Pipeline steps')."
            )
        return None
    return pd.read_parquet(path)


# ── NHANES cycles ───────────────────────────────────────────────────────────
# Three standard 2-year cycles, pooled with weights divided by 3.
CYCLES = {"I": "2015-2016", "J": "2017-2018", "L": "2021-2023"}
CYCLE_START_YEAR = {"I": 2015, "J": 2017, "L": 2021}
# FPED per-100 g database used for each cycle. FPED 2021-2023 has not been
# released, so cycle L uses the 2017-March 2020 file.
CYCLE_FPED = {"I": "1516", "J": "1720", "L": "1720"}

# ── Scenarios ───────────────────────────────────────────────────────────────
# Single provisions plus one fully inclusive combination, labelled with Roman
# numerals. The code refers to scenarios only through these constants, so
# relabelling is a change here. The pooled-limit variants (suffix "-pooled")
# are sensitivity runs of the added-sugars rule.
SUGAR, WHOLE_GRAIN, JUICE, FRIED, BREAKFAST, ALL = "I", "II", "III", "IV", "V", "VI"
POOLED = "-pooled"
SUGAR_POOLED, ALL_POOLED = SUGAR + POOLED, ALL + POOLED
SCENARIOS = [SUGAR, WHOLE_GRAIN, JUICE, FRIED, BREAKFAST, ALL]
COMPONENTS = [SUGAR, WHOLE_GRAIN, JUICE, FRIED, BREAKFAST]
# RIA sections whose food cost corresponds to each scenario's dietary change
# (used to carry diet costs into adulthood; see food_costs.py).
_PROVISIONS = {SUGAR: ("1",), WHOLE_GRAIN: ("11", "10"), JUICE: ("8",), FRIED: ("5",), BREAKFAST: ("7",)}
# Section 10 (vegetables for grains) offsets the Section 11 cost, as the grain days reduce Scenario II.
SCENARIO_PROVISIONS = {**_PROVISIONS,
                       ALL: tuple(p for c in COMPONENTS for p in _PROVISIONS[c]),
                       SUGAR_POOLED: _PROVISIONS[SUGAR],
                       ALL_POOLED: tuple(p for c in COMPONENTS for p in _PROVISIONS[c])}
SCENARIO_LABELS = {
    SUGAR: f"{SUGAR}: Added-sugars limits",
    WHOLE_GRAIN: f"{WHOLE_GRAIN}: 100% whole grains",
    JUICE: f"{JUICE}: Juice to whole fruit",
    FRIED: f"{FRIED}: Fried food replacement",
    BREAKFAST: f"{BREAKFAST}: Breakfast meat/meat alternate",
    ALL: f"{ALL}: All provisions ({'+'.join(COMPONENTS)})",
    SUGAR_POOLED: f"{SUGAR}: Added-sugars limits (pooled weekly limit)",
    ALL_POOLED: f"{ALL}: All provisions (pooled weekly limit)",
}
FOCAL_SCENARIO = ALL

OUTCOMES = ["CHD", "stroke", "T2_diabetes", "colorectal_ca", "obesity_cancer"]
OUTCOME_LABELS = {
    "CHD": "Coronary heart disease",
    "stroke": "Stroke",
    "T2_diabetes": "Type 2 diabetes",
    "colorectal_ca": "Colorectal cancer",
    "obesity_cancer": "Obesity-related cancers",
}
RACE_ETH = ["NHW", "NHB", "Hispanic", "NHAsian", "Other"]
GRADE_GROUPS = ["elementary", "middle", "high"]

# ── Added-sugars rule (Scenario I) ──────────────────────────────────────────
# Grain items in reimbursable meals: added-sugars limit per item (same value as RIA Section 1).
AS_CAP_GRAIN_G = _A.num("s1_grain_added_sugars_limit_g")
# Competitive (a la carte / non-meal) school foods: limit per item.
AS_CAP_COMPETITIVE_G = _A.num("cba_competitive_added_sugars_cap_g")
# Weekly limits on added sugars as a share of the meal's calories.
AS_WEEKLY_LIMIT_LUNCH = _A.num("cba_weekly_added_sugars_limit_lunch")
AS_WEEKLY_LIMIT_BREAKFAST = _A.num("cba_weekly_added_sugars_limit_breakfast")
KCAL_PER_G_SUGAR = 4.0  # physical constant
# Food categories never reduced (their sugars still count toward the limit).
AS_PROTECTED_CATEGORIES = tuple(_A.items("cba_protected_food_categories"))

# Grain items that the combined scenario makes both lower in sugar (I) and
# whole grain (II): their sugar reduction is counted under the whole-grain
# pathway only, because the whole-grain relative risks rest largely on
# carbohydrate quality (fibre, glycaemic load) and were not required to be
# adjusted for sugar (Micha et al. 2017). "independent" counts both pathways
# (one-way sensitivity arm).
GRAIN_OVERLAP = _A.text("cba_grain_overlap")

# ── Participation (RIA switch, shared registry) ─────────────────────────────
# Full-effect NSLP and SBP participation relative to the baseline (1 = no change).
# Children who leave the program get no dietary change, so each school lunch
# (breakfast) item's change is scaled by NSLP (SBP) participation; competitive
# foods are not scaled. Central values at full effect: benefits follow a cohort
# ramp from year 0, not the RIA's fiscal-year phase-in. CACFP, SFSP and SMP are
# not in the benefit model (school-age children's school meals only).
PARTICIPATION = {"lunch": _A.share("participation_nslp"), "breakfast": _A.share("participation_sbp")}

# ── Vegetables in place of grains (RIA Section 10) ──────────────────────────
# Share of school lunches (breakfasts) that still serve a grain item; on the other
# days a vegetable replaces it, so no whole-grain change is credited for that meal
# (Scenario II). Central values: 3.5 of 5 lunches and 4.5 of 5 breakfasts. The added
# vegetables are not credited (the model has no vegetable pathway).
_SCHOOL_DAYS = _A.num("s10_school_days_per_week")
GRAIN_DAY_SHARE = {"lunch": _A.num("s10_grain_days_per_week_nslp") / _SCHOOL_DAYS,
                   "breakfast": _A.num("s10_grain_days_per_week_sbp") / _SCHOOL_DAYS}

# Settings step 3 applies; step 8 warns if the registry has changed since.
STEP3_SETTINGS = {**{f"participation_{k}": v for k, v in PARTICIPATION.items()},
                  **{f"grain_day_share_{k}": v for k, v in GRAIN_DAY_SHARE.items()}}

# ── Persistence ─────────────────────────────────────────────────────────────
# Fraction of a childhood dietary change carried into adult diet.
PERSISTENCE_BASE = _A.num("cba_persistence")
PERSISTENCE_ONE_WAY = tuple(_A.num("cba_persistence", level) for level in _LEVELS)
PERSISTENCE_SWEEP = tuple(round(0.01 * i, 2) for i in range(1, 36))

# ── Monte Carlo ─────────────────────────────────────────────────────────────
N_SIMS = 1000
MC_SEED = 42
CBA_SEED = 2026

# Discount rates reported in the welfare and cost-benefit tables (OMB A-4).
# Shared with the RIA; HHS publishes VSLY/VQALY only at 3% and 7%, so other
# rates fail clearly in valuation.welfare_values.
PRESENTED_RATES = (_A.num("discount_rate_a"), _A.num("discount_rate_b"))
CBA_HORIZON_YEARS = (5, 10, 15, 20, 25, 50, 75)
CBA_FIG_HORIZON = 75

# Unit conversions
G_PER_CUPEQ_JUICE = 248.0   # 8 fl oz 100% juice
G_PER_CUPEQ_FRUIT = 120.0   # whole fruit
KCAL_PER_G_FAT = 9.0
TSP_EQ_TO_G_SUGAR = 4.2
G_PER_OZEQ_GRAIN = 28.35
