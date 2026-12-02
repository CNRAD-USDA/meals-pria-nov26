"""Cross-cutting preparation labor.

Production-labor difference per lunch = SNMCS SY 2014-15 production labor -
Cost Study II SY 2005-06 production labor, both converted to the analysis
price basis with the state and local service-occupation ECI. Production labor
= median reported labor per meal x the production share (SNMCS Table 2.6,
79.1%; Cost Study II, 1 - the 18.1% administrative share, Exhibit 3.6).
Breakfast: a share of the lunch difference per meal, drawn uniform 0-1 in the
Monte Carlo (see differences and monte_carlo).

NSLP and SBP: labor = meals x exposure share x share of the difference x the
difference. Exposure (share of meals the rule changes in a way that adds
preparation) and the share of the difference are uncertain, so they are
sampled (``labor_exposure_share``, lunches: uniform 46.2-77%;
``labor_exposure_share_sbp``, breakfasts: uniform 30-75%;
``labor_share_of_difference``: triangular 25/50/100%) and the low, central and
high estimates are the 5th percentile, median and 95th percentile of each
product (``labor_mc_percentile``). Breakfast exposure sits at the same point of
its range as lunch exposure in each draw, so a high-exposure draw is high for
both meals.

CACFP and SFSP: breakfasts whose added meat/meat alternate needs preparation
(item range by scenario) x the same percentiles of the share of difference x
breakfast share draws x the breakfast difference.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from ..context import Context
from ..ledger import LABOR, OPERATOR, SFA

NAME = "Cross-cutting preparation labor"


def production_labor(ctx: Context) -> dict[str, dict[str, float]]:
    """Production labor per meal (analysis dollars) in each study, by meal."""
    A = ctx.A
    return {meal: {"snmcs": A.usd(f"labor_snmcs_{meal}_cost") * A.share("labor_snmcs_production_share"),
                   "coststudy": A.usd(f"labor_coststudy_{meal}_cost") * A.share("labor_coststudy_production_share")}
            for meal in ("lunch", "breakfast")}


def differences(ctx: Context) -> dict[str, float]:
    """Production-labor difference per meal (analysis dollars) for lunch and breakfast.

    Lunch: SNMCS minus Cost Study II production labor per lunch. Breakfast, by
    ``labor_breakfast_method``:
      * share_of_lunch: the lunch difference per meal; the share of it that
        applies to breakfast (``labor_breakfast_share_of_lunch``, uniform 0 to
        1) is drawn in the Monte Carlo (see monte_carlo). The direct breakfast
        difference is about zero (slightly negative), but the rule likely
        changes breakfast more than the 2010 standards had by SY 2014-15, so
        the study comparison may understate it;
      * difference: the same subtraction for breakfasts (fails when negative);
      * proportional_to_lunch: the lunch difference as a share of SNMCS
        production labor per lunch, applied to SNMCS production labor per
        breakfast (the same proportional increase)."""
    p = production_labor(ctx)
    lunch = p["lunch"]["snmcs"] - p["lunch"]["coststudy"]
    if lunch < 0:
        raise ValueError("Production-labor difference for lunch is negative; check index and source values")
    method = breakfast_method(ctx)
    if method == "share_of_lunch":
        breakfast = lunch
    elif method == "difference":
        breakfast = p["breakfast"]["snmcs"] - p["breakfast"]["coststudy"]
        if breakfast < 0:
            raise ValueError(f"Production-labor difference for breakfast is negative ({breakfast:.3f}); use "
                             "labor_breakfast_method = share_of_lunch or proportional_to_lunch")
    else:  # proportional_to_lunch
        breakfast = lunch / p["lunch"]["snmcs"] * p["breakfast"]["snmcs"]
    return {"lunch": lunch, "breakfast": breakfast}


BREAKFAST_METHODS = {"share_of_lunch", "difference", "proportional_to_lunch"}


def breakfast_method(ctx: Context) -> str:
    """The breakfast method; one value for all scenarios (the range is in the Monte Carlo)."""
    A = ctx.A
    methods = {A.text("labor_breakfast_method", s) for s in ("low", "central", "high")}
    if len(methods) != 1:
        raise ValueError("labor_breakfast_method must be the same in every scenario; vary "
                         "labor_breakfast_share_of_lunch instead")
    method = methods.pop()
    if method not in BREAKFAST_METHODS:
        raise ValueError(f"Unknown labor_breakfast_method {method!r}")
    return method


def _position(x: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Where each draw sits in [lo, hi] (0-1); the middle when the range is a single value."""
    return np.full_like(x, 0.5) if hi <= lo else (x - lo) / (hi - lo)


def monte_carlo(ctx: Context) -> pd.DataFrame:
    """Draws of the per-meal labor factors.

    lunch_factor = share of difference x lunch exposure; breakfast_factor = share
    of difference x breakfast exposure x breakfast share of the lunch
    difference; provider_breakfast_factor (CACFP, SFSP) = share of difference x
    breakfast share. Breakfast exposure sits at the same point of its range as
    lunch exposure in each draw. The breakfast share is drawn last, so the other
    draws do not change with it."""
    A = ctx.A
    rng = np.random.default_rng(int(A.num("labor_mc_seed")))
    n = int(A.num("labor_mc_draws"))
    share = A.draw("labor_share_of_difference", rng, n)
    lunch = A.draw("labor_exposure_share", rng, n)
    position = _position(lunch, A.num("labor_exposure_share", "low"), A.num("labor_exposure_share", "high"))
    b_lo, b_hi = A.num("labor_exposure_share_sbp", "low"), A.num("labor_exposure_share_sbp", "high")
    breakfast = b_lo + (b_hi - b_lo) * position
    b_share = (A.draw("labor_breakfast_share_of_lunch", rng, n) if breakfast_method(ctx) == "share_of_lunch"
               else np.ones(n))
    return pd.DataFrame({"share_of_difference": share, "exposure_lunch": lunch, "exposure_breakfast": breakfast,
                         "breakfast_share_of_lunch": b_share,
                         "lunch_factor": share * lunch, "breakfast_factor": share * breakfast * b_share,
                         "provider_breakfast_factor": share * b_share})


def factors(ctx: Context, scenario: str) -> dict[str, float]:
    """Scenario percentile of each per-meal labor factor."""
    draws = monte_carlo(ctx)
    q = ctx.A.num("labor_mc_percentile", scenario)
    return {"lunch": float(np.percentile(draws["lunch_factor"], q)),
            "breakfast": float(np.percentile(draws["breakfast_factor"], q)),
            "provider_breakfast": float(np.percentile(draws["provider_breakfast_factor"], q)),
            "percentile": q}


def increments(ctx: Context, scenario: str) -> dict[str, float]:
    """Average added labor per NSLP lunch and SBP breakfast (analysis dollars)."""
    f = factors(ctx, scenario)
    return {meal: diff * f[meal] for meal, diff in differences(ctx).items()}


def run(ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
    A, meals = ctx.A, ctx.inputs
    diff, f = differences(ctx), factors(ctx, scenario)
    eligible = {}
    for program, items_param in (("CACFP", "labor_cacfp_eligible_items"), ("SFSP", "labor_sfsp_eligible_items")):
        p = program.lower()
        item_share = sum(A.share(f"s7_{p}_share_{i.lower().replace(' ', '_')}", scenario)
                         for i in A.items(items_param, scenario))
        eligible[program] = (meals.meal_count(program, "Breakfast")
                             * A.share(f"s7_{p}_added_mma_share", scenario) * item_share)
    lines = [  # program, meals, labor per meal, schedule, payer
        ("NSLP", meals.meal_count("NSLP", "Lunch"), diff["lunch"] * f["lunch"], "labor_nslp_sbp", SFA),
        ("SBP", meals.meal_count("SBP", "Breakfast"), diff["breakfast"] * f["breakfast"], "labor_nslp_sbp", SFA),
        ("CACFP", eligible["CACFP"], diff["breakfast"] * f["provider_breakfast"], "labor_cacfp", OPERATOR),
        ("SFSP", eligible["SFSP"], diff["breakfast"] * f["provider_breakfast"], "labor_sfsp", OPERATOR),
    ]
    rows = []
    for program, n, per_meal, schedule, payer in lines:
        full = n * per_meal
        ledger.add_stream({y: full * s for y, s in A.schedule(schedule, scenario).items()}, LABOR,
                          provision_id="labor", provision=NAME, program=program, payer=payer,
                          component="Production labor")
        rows.append({"Program": program, "Meals": n, "Labor per meal ($)": per_meal,
                     "Full-implementation labor ($M)": full / 1e6})
    mc = pd.DataFrame([{
        "Scenario": scenario, "Percentile": f["percentile"],
        "Lunch production-labor difference ($)": diff["lunch"],
        "Breakfast production-labor difference before the breakfast share ($)": diff["breakfast"],
        "NSLP lunch factor (exposure x share of difference)": f["lunch"],
        "SBP breakfast factor (exposure x share of difference x breakfast share)": f["breakfast"],
        "Provider breakfast factor (share of difference x breakfast share)": f["provider_breakfast"],
    }])
    return {"inputs": pd.DataFrame(rows), "monte_carlo": mc}
