"""Participation switch: no effect at the defaults; when set, it scales food and
labor costs, phases in from the start month and reports lost federal revenue."""

import csv
import shutil

import pytest

from ria import ledger, model, paths, reimbursement
from ria.assumptions import Assumptions
from ria.context import Context
from ria.crosscutting import participation
from ria.inputs import Inputs
from ria.reporting.tables import Reporter


def test_defaults_change_nothing(results):
    for s in ("low", "central", "high"):
        path = results.detail("participation", "path", s)
        assert (path["Participation"] == 1).all()
        assert results.detail("participation", "adjustments", s).empty
        assert (reimbursement.participation_revenue(results, s)["Lost federal revenue ($)"] == 0).all()
    assert not results.ledger["component"].str.startswith("Participation change").any()
    table = Reporter(results).participation().data
    assert (table.filter(like="Lost federal revenue").to_numpy() == 0).all()


@pytest.mark.parametrize("start, first_fy, share", [("2028-07", 2028, 0.25), ("2028-10", 2029, 1.0),
                                                    ("2029-01", 2029, 0.75), ("2028-09", 2028, 1 / 12)])
def test_start_month_sets_first_fiscal_year_share(start, first_fy, share):
    assert participation._start(start) == (first_fy, pytest.approx(share))


@pytest.fixture(scope="module")
def changed(tmp_path_factory):
    """NSLP participation falls to 95% from July 2028, linearly over 2 years."""
    cfg = tmp_path_factory.mktemp("participation") / "config"
    shutil.copytree(paths.CONFIG_DIR, cfg)
    rows = list(csv.DictReader(open(cfg / "assumptions.csv", encoding="utf-8", newline="")))
    values = {"participation_nslp": "0.95", "participation_step_in": "linear", "participation_step_years": "2"}
    for r in rows:
        if r["id"] in values:
            r["low"] = r["central"] = r["high"] = values[r["id"]]
    with open(cfg / "assumptions.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    return model.run(Context(Assumptions.load(config_dir=cfg), Inputs()))


def test_phase_in_is_linear_and_blended_by_month(changed):
    p = changed.detail("participation", "path").set_index(["Program", "Fiscal year"])["Participation"]
    # July 2028 start, 2-year linear: program year 0 at 50%, year 1+ at 100%
    assert p[("NSLP", 2027)] == 1
    assert p[("NSLP", 2028)] == pytest.approx(1 - 0.05 * 0.25 * 0.5)
    assert p[("NSLP", 2029)] == pytest.approx(1 - 0.05 * (0.25 * 1 + 0.75 * 0.5))
    assert p[("NSLP", 2030)] == pytest.approx(0.95)
    assert p[("SBP", 2030)] == 1


def test_food_and_labor_scale_and_other_costs_do_not(changed, results):
    base = results.ledger[results.ledger["scenario"].eq("central")]
    new = changed.ledger[changed.ledger["scenario"].eq("central")]
    p = changed.detail("participation", "path").set_index(["Program", "Fiscal year"])["Participation"]
    for cat in (ledger.FOOD, ledger.LABOR):
        for year in changed.ctx.years:
            b = base[base["category"].eq(cat) & base["program"].eq("NSLP") & base["fiscal_year"].eq(year)]
            n = new[new["category"].eq(cat) & new["program"].eq("NSLP") & new["fiscal_year"].eq(year)]
            assert n["cost_usd"].sum() == pytest.approx(b["cost_usd"].sum() * p[("NSLP", year)])
    for cat in (ledger.EQUIPMENT, ledger.ADMIN, ledger.REFORMULATION):
        assert new[new["category"].eq(cat)]["cost_usd"].sum() == pytest.approx(
            base[base["category"].eq(cat)]["cost_usd"].sum())


def test_lost_reimbursements_are_booked_as_lost_revenue(changed, results):
    """Fewer meals cost SFAs their reimbursements: a reduction in federal transfers realized as a cost."""
    rev = reimbursement.participation_revenue(changed, "central").set_index(["Program", "Fiscal year"])
    lunches = changed.ctx.inputs.meal_count("NSLP", "Lunch")
    rate = reimbursement.revenue_per_meal(changed).set_index("Program").loc["NSLP", "Revenue per meal ($)"]
    assert rev.loc[("NSLP", 2030), "Lost federal revenue ($)"] == pytest.approx(lunches * 0.05 * rate)
    assert rev.loc[("SBP", 2030), "Lost federal revenue ($)"] == 0
    new = changed.ledger[changed.ledger["scenario"].eq("central")]
    booked = new[new["component"].eq(participation.LOST_REIMBURSEMENT)]
    assert set(booked["category"]) == {ledger.LOST_REVENUE}
    assert set(booked["payer"]) == {ledger.SFA} and set(booked["program"]) == {"NSLP"}
    assert booked["cost_usd"].sum() == pytest.approx(rev["Net lost revenue ($)"].sum())
    # booked net of the food no longer bought (SNMCS median food cost per lunch)
    food = changed.ctx.A.usd("participation_food_cost_nslp")
    assert rev.loc[("NSLP", 2030), "Net lost revenue ($)"] == pytest.approx(lunches * 0.05 * (rate - food))
    assert 0 < food < rate
    base = results.ledger[results.ledger["scenario"].eq("central")]
    smart_snacks = new[new["category"].eq(ledger.LOST_REVENUE)]["cost_usd"].sum() - booked["cost_usd"].sum()
    assert smart_snacks == pytest.approx(base[base["category"].eq(ledger.LOST_REVENUE)]["cost_usd"].sum())


def test_reimbursement_gap_counts_the_loss_once(changed):
    gap = reimbursement.gap(changed, "central").set_index(["Program", "Fiscal year"])
    rev = reimbursement.participation_revenue(changed, "central").set_index(["Program", "Fiscal year"])
    lunches = changed.ctx.inputs.meal_count("NSLP", "Lunch")
    assert gap.loc[("NSLP", 2030), "Meals"] == pytest.approx(lunches)     # baseline meals
    assert gap.loc[("NSLP", 2030), f"{ledger.LOST_REVENUE} ($)"] >= rev.loc[("NSLP", 2030), "Net lost revenue ($)"]


def test_accounting_statement_shows_the_transfer(changed):
    data = Reporter(changed).accounting_statement().data
    transfers = data[data["Category"].str.startswith("Transfers")]
    assert len(transfers) == 2 and (transfers["Central estimate"] > 0).all()


def test_cacfp_food_cost_is_meal_weighted(ctx):
    from ria import meal_revenue
    rev = meal_revenue.revenue_per_meal(ctx).set_index("Program")["Revenue per meal ($)"]
    food = participation.avoided_food_cost_per_meal(ctx, "central", rev)
    costs = [ctx.A.usd(f"participation_food_cost_cacfp_{m}") for m in ("breakfast", "lunch", "supper", "snack")]
    assert min(costs) < food["CACFP"] < max(costs)
    assert (food < rev).all()
