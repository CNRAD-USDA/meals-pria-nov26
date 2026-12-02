"""End-to-end model checks: hand calculations, ranges, and internal consistency."""

import numpy as np
import pandas as pd
import pytest

from ria import bridge, ledger
from ria.crosscutting import admin, equipment
from ria.reporting.tables import Reporter

MEALS = {"NSLP": 4_860_835_143, "SBP": 2_562_820_292}


def total(results, scenario, category=None, provision_id=None, program=None):
    L = results.ledger[results.ledger["scenario"].eq(scenario)]
    if category:
        L = L[L["category"].eq(category)]
    if provision_id:
        L = L[L["provision_id"].eq(provision_id)]
    if program:
        L = L[L["program"].eq(program)]
    return L["cost_usd"].sum()


def test_all_lines_within_horizon_and_categories(results):
    L = results.ledger
    assert set(L["fiscal_year"]) == set(results.ctx.years)
    assert set(L["category"]) <= set(ledger.CATEGORIES)
    assert not L["cost_usd"].isna().any()


def test_scenarios_are_ordered_by_total_and_by_category(results):
    for cat in ledger.CATEGORIES + [None]:
        lo, mid, hi = (total(results, s, cat) for s in ("low", "central", "high"))
        assert lo <= mid + 1e-6 <= hi + 2e-6, cat


def test_section5_hand_calculation(results):
    per_meal = (0.06 + 0.05474) * 400.85 / 251.1
    full = MEALS["NSLP"] * 0.46184277105662636 * per_meal
    assert total(results, "central", provision_id="5") == pytest.approx(full * (0.25 + 1 + 1))


def test_section7_central_is_midpoint_of_two_sbp_estimates(results):
    mma = MEALS["SBP"] * 0.30
    est_i, est_ii = 0.731 - 0.396 - 0.320, 0.731 - 0.396 - 0.274
    detail = {s: results.detail("s7", "sbp_detail", s) for s in ("low", "central", "high")}
    assert detail["low"].iloc[3]["Annual cost ($M)"] == pytest.approx(mma * est_i / 1e6)
    assert detail["high"].iloc[3]["Annual cost ($M)"] == pytest.approx(mma * est_ii / 1e6)
    assert detail["central"].iloc[3]["Annual cost ($M)"] == pytest.approx(mma * (est_i + est_ii) / 2 / 1e6)
    # the CACFP/SFSP pieces are identical across scenarios, so the total SBP stream is the midpoint too
    sbp = {s: total(results, s, provision_id="7", program="SBP") for s in ("low", "central", "high")}
    assert sbp["central"] == pytest.approx((sbp["low"] + sbp["high"]) / 2)


def test_section11_purchase_to_plate_premium(results, ctx):
    cats = results.detail("s11", "categories").set_index("Category")
    factor = 322.876 / 239.125  # CPI-U food at home, 2017/2018 cycle -> Oct 2026
    # bread pair by hand: whole wheat vs white bread, 28 g per oz-eq
    pairs = results.detail("s11", "price_pairs")
    bread = pairs[pairs["refined_food"].eq("Bread, white")].iloc[0]
    assert bread["Gap ($/oz-eq)"] == pytest.approx((0.490388 - 0.37792) * 0.28 * factor)
    assert (pairs["Gap ($/oz-eq)"] > 0).all()  # directly priced pairs: whole grain costs more
    weights = cats.drop("Weighted average")["Weight"]
    assert weights.sum() == pytest.approx(1.0)
    premium = cats.loc["Weighted average", "Gap ($/oz-eq)"]
    oz = results.detail("s11", "oz_eq").set_index("Grain type").loc["Weighted average", "Oz-eq per serving"]
    assert 1.0 < oz < 2.5  # Food Buying Guide crediting of a lunch grain item
    shares = [0.27, 0.27, 0.77, 0.77, 0.77]
    assert total(results, "central", provision_id="11", program="NSLP") == pytest.approx(
        MEALS["NSLP"] * oz * premium * sum(shares))


def test_section11_sbp_phase_two(results, ctx):
    """Breakfast: 67% of SBP breakfasts switch a grain item to 100% whole grain from FY 2029 (phase 2)."""
    sbp = results.detail("s11", "sbp_stream", "central").set_index("Fiscal year")
    oz = results.detail("s11", "sbp_oz_eq").set_index("Grain type").loc["Weighted average", "Oz-eq per serving"]
    premium = results.detail("s11", "sbp_categories").set_index("Category").loc["Weighted average", "Gap ($/oz-eq)"]
    assert sbp.loc[[2027, 2028], "Food cost ($M)"].sum() == 0
    full = MEALS["SBP"] * 0.67 * oz * premium
    assert sbp.loc[2029, "Food cost ($M)"] * 1e6 == pytest.approx(full)
    assert total(results, "central", provision_id="11", program="SBP") == pytest.approx(3 * full)
    # breakfast premium weights only the breakfast grain categories (no crackers, pretzels or pita)
    assert "Crackers" not in set(results.detail("s11", "sbp_categories")["Category"])
    high = results.detail("s11", "sbp_stream", "high")
    assert (high.loc[high["Required share"] > 0, "Oz-eq per breakfast"] == 1.8).all()


def test_section13_has_no_costs_after_horizon(results):
    s13 = results.ledger[results.ledger["provision_id"].eq("13")]
    assert s13["fiscal_year"].max() == 2031
    assert s13["cost_usd"].le(0).all()


def test_labor_monte_carlo_percentiles(ctx):
    import numpy as np
    from ria.crosscutting import labor
    diff = labor.differences(ctx)
    # 100% of the difference, both studies at Oct 2026 wage levels (state and local service-occupation ECI)
    eci = 193.428
    # Cost Study II production share = 1 - 18.1% administrative (Exhibit 3.6)
    lunch_2014 = 1.58 * eci / 126.6 * 0.791
    assert diff["lunch"] == pytest.approx(lunch_2014 - 0.96 * eci / 99.1 * 0.819)
    assert diff["lunch"] == pytest.approx(0.375, abs=0.001)
    # the direct breakfast difference is slightly negative, so breakfast uses the lunch difference per meal
    # times a breakfast share drawn uniform 0-1 in the Monte Carlo
    breakfast_2014 = 1.03 * eci / 126.6 * 0.791
    assert breakfast_2014 - 0.81 * eci / 99.1 * 0.819 < 0
    assert diff["breakfast"] == pytest.approx(diff["lunch"])
    rng = np.random.default_rng(2026)
    share = rng.triangular(0.25, 0.50, 1.00, 10_000)
    lunch = rng.uniform(0.462, 0.77, 10_000)
    breakfast = 0.30 + 0.45 * (lunch - 0.462) / (0.77 - 0.462)  # same point of the 30-75% range
    b_share = rng.uniform(0.0, 1.0, 10_000)  # drawn last
    for scenario, q in (("low", 5), ("central", 50), ("high", 95)):
        f = labor.factors(ctx, scenario)
        assert f["lunch"] == pytest.approx(np.percentile(share * lunch, q))
        assert f["breakfast"] == pytest.approx(np.percentile(share * breakfast * b_share, q))
        assert f["provider_breakfast"] == pytest.approx(np.percentile(share * b_share, q))
    for meal in ("lunch", "breakfast", "provider_breakfast"):
        assert labor.factors(ctx, "low")[meal] < labor.factors(ctx, "central")[meal] < labor.factors(ctx, "high")[meal]


def test_labor_monte_carlo_handles_a_single_value_exposure_range(tmp_path):
    import csv
    import shutil
    import numpy as np
    from ria import paths
    from ria.assumptions import Assumptions
    from ria.context import Context
    from ria.crosscutting import labor
    from ria.inputs import Inputs
    cfg = tmp_path / "config"
    shutil.copytree(paths.CONFIG_DIR, cfg)
    rows = list(csv.DictReader(open(cfg / "assumptions.csv", encoding="utf-8", newline="")))
    for r in rows:
        if r["id"] == "labor_exposure_share":
            r["low"] = r["central"] = r["high"] = "0.6"
    with open(cfg / "assumptions.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    draws = labor.monte_carlo(Context(Assumptions.load(config_dir=cfg), Inputs()))
    assert np.isfinite(draws.to_numpy(float)).all()
    assert np.allclose(draws["exposure_breakfast"], (0.30 + 0.75) / 2)  # middle of the breakfast range


def test_kits_equipment_benchmark_matches_documentation(results):
    info = {s: results.detail("equipment", "inputs", s).iloc[0] for s in ("central", "high")}
    assert info["central"]["KITS median benchmark need ($M)"] == pytest.approx(492.6, abs=1)
    assert info["high"]["KITS median benchmark need ($M)"] == pytest.approx(2549.7, abs=2)


def test_food_and_labor_comparison_is_ten_percent_of_school_food_and_labor(results):
    L = results.ledger[results.ledger["scenario"].eq("low")]
    school = L[L["program"].isin(["NSLP", "SBP"])]
    base = school[(school["category"].eq(ledger.FOOD) & school["provision_id"].isin(["5", "7", "11"]))
                  | school["category"].eq(ledger.LABOR)]["cost_usd"].sum()
    info = results.detail("equipment", "inputs", "low").iloc[0]
    assert info["Five-year SFA cost, share of food and labor ($M)"] * 1e6 == pytest.approx(0.10 * base)


def test_sfa_equipment_books_the_item_method(results):
    L = results.ledger
    for s in ("low", "central", "high"):
        booked = L[L["scenario"].eq(s) & L["category"].eq(ledger.EQUIPMENT) & L["program"].eq("NSLP/SBP")]
        info = results.detail("equipment", "inputs", s).iloc[0]
        assert info["SFA method"] == "kits_items"
        assert booked["cost_usd"].sum() / 1e6 == pytest.approx(
            info["Five-year SFA cost, rule-relevant KITS items ($M)"])
    need = {s: results.detail("equipment", "inputs", s).iloc[0]["Item-based need ($M)"]
            for s in ("low", "central", "high")}
    assert need["low"] < need["central"] < need["high"]


def test_item_scale_is_shortage_share_over_kits_share(ctx):
    assert equipment.item_scale(ctx, "central") == pytest.approx(0.17 / 0.88)
    assert equipment.item_scale(ctx, "low") == equipment.item_scale(ctx, "high") == 1.0


def test_equipment_timing_spreads_capital_and_phases_recurring():
    t = equipment.timing(100.0, 0.25, 2027, 2, 2028, [2027, 2028, 2029])
    assert t == {2027: (12.5, 37.5), 2028: (12.5, 75.0), 2029: (0.0, 75.0)}


def test_admin_cost_hand_calculation(results):
    factor, months = admin.wage_growth("2025-05", "2026-10")
    assert len(months) == 17
    # gaps: Oct 2025 interpolated between 4.2 and 4.0; Oct 2026 carries Sep 2026 forward
    used = months.set_index("Month")["Used (%)"]
    assert used["2025-10"] == pytest.approx(4.1) and used["2026-10"] == pytest.approx(3.9)
    staff = 39.62 * factor * 1.33
    hours_staff = -20720 + 51034 + 42508 - 25 - 763 + 288
    expected = hours_staff * staff + (-11162) * 7.25 * 1.33
    assert total(results, "central", ledger.ADMIN, provision_id="admin") / 5 == pytest.approx(expected)
    assert 1.05 < factor < 1.06


def test_icr_hours_total_matches_table_9(ctx):
    assert ctx.inputs.icr_burden_hours["burden_hours_change"].sum() == 61_160


def test_software_update_is_one_time_administrative_staff_time(results):
    factor, _ = admin.wage_growth("2025-05", "2026-10")
    for scenario, hours, load in (("low", 8, 1.33), ("central", 20, 1.33), ("high", 40, 2.0)):
        wage = 39.62 * factor * load
        L = results.ledger[results.ledger["scenario"].eq(scenario) & results.ledger["provision_id"].eq("software")]
        assert set(L["category"]) == {ledger.ADMIN}
        assert L.loc[L["cost_usd"] > 0, "fiscal_year"].unique().tolist() == [2027]
        assert L["cost_usd"].sum() == pytest.approx(hours * wage * 18_473)


def test_discounting():
    years, costs = [2027, 2028], [100.0, 100.0]
    assert ledger.present_value(years, costs, 0.03, 2026) == pytest.approx(100 / 1.03 + 100 / 1.03 ** 2)
    assert ledger.annualized(years, costs, 0.07, 2026) == pytest.approx(100.0)


def test_bridge_totals_equal_ledger(results):
    pc = bridge.program_costs(results)
    for s in ("low", "central", "high"):
        assert pc[f"cost_{s}_usd"].sum() == pytest.approx(total(results, s))
    assert list(pc["year"]) == [1, 2, 3, 4, 5]
    assert pc["dollar_basis"].eq("constant 2026-10").all()


def test_report_tables_total_rows_match_ledger(results):
    tables = {t.key: t for t in Reporter(results).all()}
    for s in ("low", "central", "high"):
        t = tables[f"summary_{s}"].data
        assert t.iloc[-1]["Total"] * 1e6 == pytest.approx(total(results, s))
    food = tables["food_by_provision_central"].data
    assert food.iloc[-1]["Total"] * 1e6 == pytest.approx(total(results, "central", ledger.FOOD))
    admin_t = tables["admin"].data
    assert admin_t.iloc[-1]["Change in burden hours"] == 61_160


def test_word_and_excel_writers(results, tmp_path):
    from ria.reporting.excel import write_excel
    from ria.reporting.word import write_word
    from docx import Document
    tables = Reporter(results).all()
    doc = write_word(tables, tmp_path / "t.docx", "Title", "Subtitle.")
    assert len(Document(doc).tables) == len(tables)
    xl = write_excel(results, tables, tmp_path / "t.xlsx")
    assert "Cost ledger" in pd.ExcelFile(xl).sheet_names


def test_juice_milk_share_range(results):
    fruit, milk = 0.016 * 400.85 / 251.1, 0.044 * 400.85 / 251.1
    servings = 1.21e9 + 1.95e9 + 0.192e9 + 0.03e9
    for scenario, milk_share in (("low", 0.0), ("central", 0.10), ("high", 0.20)):
        per = (1 - milk_share) * fruit + milk_share * milk
        L = results.ledger[results.ledger["scenario"].eq(scenario) & results.ledger["provision_id"].eq("8")]
        full = L[L["fiscal_year"].eq(2030)]["cost_usd"].sum()
        assert full == pytest.approx(servings * per)


def test_admin_ranges_scale_hours_and_staff_loading(results):
    def icr(s):
        return total(results, s, ledger.ADMIN, provision_id="admin") / 5
    factor, _ = admin.wage_growth("2025-05", "2026-10")
    staff_hours, household = 72_322, -11_162 * 7.25 * 1.33
    assert icr("low") == pytest.approx(0.75 * (staff_hours * 39.62 * factor * 1.33 + household))
    assert icr("high") == pytest.approx(1.25 * (staff_hours * 39.62 * factor * 2.0 + household))


def test_prep_labor_items_range(ctx):
    from ria.crosscutting.labor import run as labor_run
    from ria.ledger import Ledger
    eligible = {}
    for s in ("low", "central", "high"):
        out = labor_run(ctx, s, Ledger(s))["inputs"].set_index("Program")
        eligible[s] = out.loc["CACFP", "Meals"]
    cacfp = 369_180_371 * 0.78
    assert eligible["low"] == pytest.approx(cacfp * 0.15)
    assert eligible["central"] == pytest.approx(cacfp * 0.21)
    assert eligible["high"] == pytest.approx(cacfp * 0.62)


def test_reformulation_scaled_to_affected_formulas(results, ctx):
    detail = results.detail("s1", "reformulation_items")
    excluded = {"RTE Cereal (cold, dry)", "Breakfast cereals (cooked)"}
    assert not set(detail["Grain Type"]) & excluded
    # products between the 10 g limit and the 15 g ceiling, by grain type, from the catalog summary
    cat = ctx.inputs.grain_catalog_by_type.set_index("grain_type")
    assert (detail.set_index("Grain Type")["Products"]
            == cat.loc[detail["Grain Type"], "sugars_between_limit_and_ceiling"]).all()
    summary = results.detail("s1", "reformulation_summary").iloc[0]
    assert summary["Products reformulated"] == (cat["sugars_between_limit_and_ceiling"].sum()
                                                 - cat.loc[sorted(excluded), "sugars_between_limit_and_ceiling"].sum())
    costs = ctx.inputs.reformulation_costs
    # the FDA run has one cost per formula across categories; scale by formulas per product
    per_formula = (costs["Mid Cost"] / costs["Formulas"]).round(2).unique()
    assert len(per_formula) == 1
    assert (detail["Formulas per product"] < 1).all()
    expected = (detail["Products"] * detail["Formulas per product"] * per_formula[0] * 337.511 / 179.9).sum()
    assert total(results, "central", ledger.REFORMULATION) == pytest.approx(expected, rel=1e-6)


def test_section11_low_uses_bread_gap_on_28g_ounce_equivalent(results):
    bread = (2.814 - 1.830) * 322.876 / 321.047 * 28 / 453.592
    oz = results.detail("s11", "oz_eq", "low").set_index("Grain type").loc["Weighted average", "Oz-eq per serving"]
    shares = [0.27, 0.27, 0.77, 0.77, 0.77]
    assert total(results, "low", provision_id="11", program="NSLP") == pytest.approx(
        MEALS["NSLP"] * oz * bread * sum(shares))
    assert total(results, "low", provision_id="11") < total(results, "central", provision_id="11")


def test_smart_snacks_is_lost_revenue_not_food(results):
    s6 = results.ledger[results.ledger["provision_id"].eq("6")]
    assert set(s6["category"]) == {ledger.LOST_REVENUE}


def test_section11_high_prices_meal_pattern_ounce_equivalents(results):
    central = results.detail("s11", "stream", "central")
    high = results.detail("s11", "stream", "high")
    assert (high["Oz-eq per lunch"] == 2.0).all()
    assert (central["Oz-eq per lunch"] < 2.0).all()
    food = {s: total(results, s, ledger.FOOD, provision_id="11", program="NSLP") for s in ("central", "high")}
    assert food["high"] == pytest.approx(food["central"] * 2.0 / central["Oz-eq per lunch"].iloc[0])


def test_section11_high_adds_whole_grain_reformulation_as_industry_cost(results):
    info = results.detail("s11", "whole_grain_reformulation", "high").iloc[0]
    assert info["Included"] and info["Products"] > 0
    low_central = results.detail("s11", "whole_grain_reformulation", "central").iloc[0]
    assert not low_central["Included"]
    hi = results.ledger[results.ledger["scenario"].eq("high") & results.ledger["provision_id"].eq("11")]
    recouped = hi[hi["component"].str.contains("eformulation")]
    assert set(recouped["category"]) == {ledger.REFORMULATION} and set(recouped["payer"]) == {ledger.INDUSTRY}
    assert not (hi["category"].eq(ledger.FOOD) & hi["component"].str.contains("eformulation")).any()
    assert recouped["cost_usd"].sum() == pytest.approx(info["Total ($M)"] * 1e6)
    # lunch products: half with each phase (FY 2027, FY 2029); breakfast-only products with phase 2 (FY 2029)
    by_year = recouped.groupby("fiscal_year")["cost_usd"].sum()
    assert info["Breakfast-only products"] > 0
    assert by_year[2029] > by_year[2027] > 0 and by_year[[2028, 2030, 2031]].sum() == 0


def test_reimbursement_rates_and_gap(results):
    from ria import reimbursement
    r = reimbursement.rates(results).set_index("Program")
    assert r.loc["NSLP", "SY 2026-27 reimbursement per meal ($)"] == pytest.approx(
        17_418_117_647.21 / 4_781_972_156 * 1.0354)
    g = reimbursement.gap(results, "central")
    combo = g[g["Program"].eq("NSLP and SBP")]
    parts = g[g["Program"].isin(["NSLP", "SBP"])]
    assert combo["Added costs ($)"].sum() == pytest.approx(parts["Added costs ($)"].sum())
    L = results.ledger
    sfa = L[L["scenario"].eq("central") & L["payer"].eq(ledger.SFA) & L["category"].isin(reimbursement.COST_CATEGORIES)]
    assert combo["Added costs ($)"].sum() == pytest.approx(sfa["cost_usd"].sum())


def test_kits_item_need_counts_only_rule_relevant_items(ctx):
    items, need = equipment.item_need(ctx, "central")
    assert set(items["Tier"]) == {"direct", "possible"}
    catalog = ctx.inputs.kits_equipment_items
    excluded = set(catalog.loc[catalog["rule_relevant"].eq("no"), "item"])
    assert not excluded & set(items["Item"])
    school = items[items["Kitchen"].eq("school")]
    assert (school["Units"] == ctx.A.num("school_count_public_sfas")).all()
    factor = ctx.A.prices.factor("PPI_WPUFD4111", "2012-11", ctx.A.analysis_basis)
    expected = ((catalog["share_needing"] * catalog["unit_cost"])[catalog["rule_relevant"].eq("yes")
                & catalog["kitchen"].eq("school")].sum() * ctx.A.num("school_count_public_sfas")
                + (catalog["share_needing"] * catalog["unit_cost"])[catalog["rule_relevant"].eq("yes")
                & catalog["kitchen"].eq("central")].sum()
                * ctx.A.num("sfa_count_public") * ctx.A.share("equip_kits_central_kitchen_share")) * factor
    assert need == pytest.approx(expected * equipment.item_scale(ctx, "central"))
    high_items, _ = equipment.item_need(ctx, "high")
    assert set(high_items["Tier"]) == {"direct"}
    low_items, _ = equipment.item_need(ctx, "low")
    assert (low_items.loc[low_items["Kitchen"].eq("school"), "Units"] == ctx.A.num("sfa_count_public")).all()


def test_itemized_recurring_costs(ctx):
    import pandas as pd
    A = ctx.A
    items = pd.DataFrame([
        {"Need ($)": 1000.0, "Unit cost ($)": 100.0, "Life class": "durable", "Energy use": "combi_oven"},
        {"Need ($)": 200.0, "Unit cost ($)": 10.0, "Life class": "smallwares", "Energy use": ""},
    ])
    out = equipment.itemized(ctx, "central", items, 2027, 2)
    assert sum(out[equipment.CAPITAL].values()) == pytest.approx(1200.0)
    assert out[equipment.CAPITAL][2027] == pytest.approx(600.0)
    life = equipment.life_years(A, "smallwares", "central")
    assert life == 2
    # smallwares bought in 2027 and 2028 are bought again two years later
    assert out[equipment.REPLACEMENT] == pytest.approx({2027: 0, 2028: 0, 2029: 100, 2030: 100, 2031: 100})
    m = A.share("equip_maintenance_share")
    assert out[equipment.MAINTENANCE][2027] == pytest.approx(m * 1000 * 0.25)   # half bought, half a year
    assert out[equipment.MAINTENANCE][2029] == pytest.approx(m * 1000)
    kwh, price = A.num("equip_annual_kwh_combi_oven"), A.usd("equip_electricity_price")
    assert out[equipment.ENERGY][2031] == pytest.approx(10 * kwh * price)


def test_section1_with_no_affected_products_costs_nothing(ctx):
    import pandas as pd
    from ria import reformulation
    from ria.ledger import Ledger
    from ria.provisions.s01_grains_added_sugars import Section
    unit = reformulation.unit_costs(ctx, "central", pd.Series([], dtype=str))
    assert unit.empty and unit["Cost per product ($)"].dtype == float

    class NoneAffected:
        """The real context, but with every grain type excluded from reformulation."""
        def __init__(self, ctx):
            self._ctx = ctx
            self.A = _ExcludeAll(ctx.A, list(ctx.inputs.grain_catalog_by_type["grain_type"]))

        def __getattr__(self, name):
            return getattr(self._ctx, name)

    out = Section().run(NoneAffected(ctx), "central", ledger := Ledger("central"))
    assert out["reformulation_summary"].iloc[0]["Products reformulated"] == 0
    assert ledger.frame()["cost_usd"].sum() == 0


class _ExcludeAll:
    def __init__(self, A, types):
        self._A, self._types = A, types

    def items(self, pid, scenario="central"):
        return self._types if pid == "s1_reformulation_excluded_grain_types" else self._A.items(pid, scenario)

    def __getattr__(self, name):
        return getattr(self._A, name)


def test_cost_files_carry_a_fingerprint_the_cba_checks(results):
    from ria import bridge
    from smcra.cba import warn_if_stale
    costs = bridge.program_costs(results)
    assert (costs["inputs_fingerprint"] == bridge.inputs_fingerprint()).all()
    assert warn_if_stale(costs, "program_costs.csv")
    assert not warn_if_stale(costs.assign(inputs_fingerprint="0" * 16), "program_costs.csv")
    assert not warn_if_stale(costs.drop(columns="inputs_fingerprint"), "program_costs.csv")


def test_placeholders_are_listed_as_final_checks(ctx, tmp_path):
    import csv
    import shutil
    from ria import paths
    from ria.assumptions import Assumptions
    assert ctx.A.final_checks()["status"].str.lower().str.startswith("placeholder").all()
    cfg = tmp_path / "config"
    shutil.copytree(paths.CONFIG_DIR, cfg)
    rows = list(csv.DictReader(open(cfg / "assumptions.csv", encoding="utf-8", newline="")))
    for r in rows:
        if r["id"] == "s6_effective_fy":
            r["status"] = "placeholder - final check: confirm the date"
    with open(cfg / "assumptions.csv", "w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(rows[0]), lineterminator="\n")
        w.writeheader()
        w.writerows(rows)
    assert "s6_effective_fy" in set(Assumptions.load(config_dir=cfg).final_checks()["id"])


def test_smart_snacks_phases_in_by_school_year(results, ctx):
    A = ctx.A
    start, share = int(A.num("s6_effective_fy")), A.share("s6_first_fy_share")
    s = results.detail("s6", "stream", "central").set_index("Fiscal year")["Remaining loss share"]
    rebound = A.share("s6_rebound_increment")
    if start - 1 in s.index:
        assert s[start - 1] == 0
    assert s[start] == pytest.approx(share)
    assert s[start + 1] == pytest.approx((1 - share) + share * (1 - rebound))


def test_section10_offsets_the_whole_grain_premium(results):
    """Vegetable days avoid the Section 11 premium: NSLP 2 / 1.5 / 1 and SBP 1 / 0.5 / 0 days of 5."""
    share = {"low": {"NSLP": 0.4, "SBP": 0.2}, "central": {"NSLP": 0.3, "SBP": 0.1},
             "high": {"NSLP": 0.2, "SBP": 0.0}}
    for s, by_prog in share.items():
        for prog, sh in by_prog.items():
            s11 = total(results, s, ledger.FOOD, provision_id="11", program=prog)
            s10 = total(results, s, ledger.FOOD, provision_id="10", program=prog)
            assert s10 == pytest.approx(-s11 * sh)
    L = results.ledger
    assert set(L.loc[L["provision_id"].eq("10"), "category"]) == {ledger.FOOD}


def test_section7d_nslp_lunch_meat_minimum(results):
    """7D: annual food cost low $371.98M / high $1,044.05M (central midpoint), from July 1, 2029."""
    full = {"low": 371.98e6, "central": (371.98e6 + 1044.05e6) / 2, "high": 1044.05e6}
    for s, f in full.items():
        L = results.ledger[results.ledger["scenario"].eq(s) & results.ledger["provision_id"].eq("7")
                           & results.ledger["program"].eq("NSLP")]
        by_year = L.groupby("fiscal_year")["cost_usd"].sum().reindex([2027, 2028, 2029, 2030, 2031], fill_value=0)
        assert list(by_year) == pytest.approx([0, 0, 0.25 * f, f, f])
        assert set(L["category"]) == {ledger.FOOD} and set(L["payer"]) == {ledger.SFA}


def test_section7d_not_in_adult_diet_costs(results):
    diet = bridge.household_diet_costs(results).set_index("provision_id")
    s7 = results.ledger[results.ledger["scenario"].eq("central") & results.ledger["provision_id"].eq("7")
                        & results.ledger["fiscal_year"].eq(2031)]
    breakfast_only = s7.loc[~s7["program"].eq("NSLP"), "cost_usd"].sum()
    assert diet.loc["7", "annual_cost_central_usd"] == pytest.approx(breakfast_only)
