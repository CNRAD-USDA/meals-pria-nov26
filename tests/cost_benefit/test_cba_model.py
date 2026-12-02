"""Unit tests for the model logic that does not need NHANES data.

Run with:  python -m pytest tests
"""

import numpy as np
import pandas as pd
import pytest

from smcra import adult_cra, cba, config, rr, scenarios, valuation


def items(rows):
    base = dict(SEQN=1, grade_group="elementary", RIAGENDR=1, race_eth="NHW", cycle="J", day=1,
                WTDRD1=1000.0, is_school=True, is_reimbursable=True, meal_type="lunch",
                energy_kcal=0.0, added_sugars_g=0.0, food_category="other")
    return pd.DataFrame([{**base, **r} for r in rows])


def test_grain_cap_then_weekly_limit_protects_dairy():
    df = items([
        dict(food_category="grain", added_sugars_g=15, energy_kcal=250),
        dict(food_category="milk", added_sugars_g=12, energy_kcal=130),
        dict(food_category="other", added_sugars_g=4, energy_kcal=220),
    ])
    out = scenarios.added_sugars_cuts(df)
    # grain capped at 10 g -> 5 g removed by the item cap
    assert out["as_cut_item_cap"].tolist() == [5, 0, 0]
    # meal: 600 kcal, 5% limit = 7.5 g; after cap 26 g; reducible 14 g < excess 18.5
    assert out["as_cut_meal_limit"].tolist() == pytest.approx([10, 0, 4])
    # milk is never reduced
    assert out.loc[1, "as_cut_total"] == 0


def test_weekly_limit_partial_cut_is_proportional():
    df = items([
        dict(food_category="grain", added_sugars_g=6, energy_kcal=400, meal_type="breakfast"),
        dict(food_category="other", added_sugars_g=4, energy_kcal=100, meal_type="breakfast"),
    ])
    out = scenarios.added_sugars_cuts(df)
    # 500 kcal x 8% / 4 = 10 g limit; 10 g eaten -> nothing to cut
    assert out["as_cut_total"].sum() == pytest.approx(0)
    df.loc[0, "added_sugars_g"] = 8           # 12 g -> 2 g excess, split 8:4
    out = scenarios.added_sugars_cuts(df)
    assert out["as_cut_meal_limit"].tolist() == pytest.approx([2 * 8 / 12, 2 * 4 / 12])


def test_limit_pools_meals_across_a_childs_recall_days():
    df = items([
        dict(day=1, food_category="other", added_sugars_g=10, energy_kcal=400),
        dict(day=2, food_category="other", added_sugars_g=0, energy_kcal=400),
    ])
    out = scenarios.added_sugars_cuts(df)
    # 800 kcal x 5% / 4 = 10 g: the pooled meals meet the limit
    assert out["as_cut_total"].sum() == pytest.approx(0)


def test_competitive_cap():
    df = items([dict(food_category="competitive", is_reimbursable=False, meal_type="none",
                     added_sugars_g=8, energy_kcal=200)])
    assert scenarios.added_sugars_cuts(df)["as_cut_total"].iloc[0] == pytest.approx(3)


def test_combine_drops_h_juice_when_c_present():
    keys = dict(SEQN=[1], grade_group=["high"], RIAGENDR=[2], race_eth=["NHB"], cycle=["L"], day=[1])
    c = pd.DataFrame({**keys, **{k: [0.0] for k in scenarios.DELTA_COLS}, "scenario": [config.JUICE]})
    h = c.copy()
    c["delta_juice_cupeq"] = 0.5
    h["delta_juice_cupeq"] = 0.2
    h["scenario"] = config.BREAKFAST
    assert scenarios.combine([c, h], config.ALL)["delta_juice_cupeq"].iloc[0] == pytest.approx(0.5)
    assert scenarios.combine([h], "X")["delta_juice_cupeq"].iloc[0] == pytest.approx(0.2)


def _day(scenario, **vals):
    keys = dict(SEQN=[1], grade_group=["high"], RIAGENDR=[2], race_eth=["NHB"], cycle=["L"], day=[1])
    cols = {k: [0.0] for k in scenarios.DELTA_COLS + scenarios.TAG_COLS}
    cols.update({k: [v] for k, v in vals.items()})
    return pd.DataFrame({**keys, **cols, "scenario": [scenario]})


def test_grain_overlap_recorded_only_with_whole_grains():
    a = _day(config.SUGAR, delta_added_sugars_g=3.0, as_on_converted_grain_g=2.0)
    b = _day(config.WHOLE_GRAIN, delta_wholegrain_g=10.0)
    both = scenarios.combine([a, b], config.ALL).iloc[0]
    assert both["delta_added_sugars_g"] == pytest.approx(3.0)       # intake change kept
    assert both["delta_as_grain_overlap_g"] == pytest.approx(2.0)   # overlap flagged
    alone = scenarios.combine([a], "X").iloc[0]
    assert alone["delta_as_grain_overlap_g"] == pytest.approx(0.0)


def test_overlap_counted_under_whole_grains_only():
    means = pd.DataFrame(dict(
        scenario=[config.ALL], grade_group=["high"], RIAGENDR=[1], race_eth=["NHW"], pop_wt=[1.0],
        mean_delta_added_sugars_gd=[3.0], mean_delta_as_grain_overlap_gd=[2.0],
        **{c: [0.0] for c in ["mean_delta_sodium_mgd", "mean_delta_wholegrain_gd",
                              "mean_delta_fruit_cupeq_d", "mean_delta_juice_cupeq_d",
                              "mean_delta_satfat_gd", "mean_delta_fried_servings_d",
                              "mean_delta_yogurt_gd", "mean_delta_procmeat_gd"]}))
    x_wg = adult_cra.adult_exposure_changes(means, 1.0, 2000.0, "whole_grain")["x_as"].iloc[0]
    x_ind = adult_cra.adult_exposure_changes(means, 1.0, 2000.0, "independent")["x_as"].iloc[0]
    assert x_wg == pytest.approx(-(3.0 - 2.0) / 10)
    assert x_ind == pytest.approx(-3.0 / 10)


def test_pastry_sugar_capped_when_combined_with_sugar_rule():
    mix = pd.DataFrame(dict(role=["displaced"], component=["toaster_pastry"], oz_eq_share=[0.5],
                            added_sugars_g_removed_per_breakfast=[7.0],
                            juice_cupeq_removed_per_breakfast=[0.0], grain_item=["TRUE"],
                            waste_fraction=[0.0]))
    df = items([dict(meal_type="breakfast")])
    h = scenarios.scenario_h(df, mix)
    assert h["delta_added_sugars_g"].iloc[0] == pytest.approx(7.0)       # V alone: 14 g pastry
    a = _day(config.SUGAR)
    combo = scenarios.combine([a, h], config.ALL).iloc[0]
    assert combo["delta_added_sugars_g"] == pytest.approx(5.0)           # capped at 10 g -> half = 5


def test_breakeven_interpolates_first_crossing():
    years = np.arange(6)
    cost = np.array([0, 10, 20, 30, 40, 50.0])
    ben = np.array([0, 0, 10, 30, 60, 90.0])
    assert cba.breakeven(years, ben, cost) == pytest.approx(3.0)
    ben2 = np.array([0, 0, 5, 20, 45, 90.0])
    # net -10 at year 3, +5 at year 4 -> 3 + 10/15
    assert cba.breakeven(years, ben2, cost) == pytest.approx(3 + 10 / 15)
    assert np.isnan(cba.breakeven(years, np.zeros(6), cost))


def test_pif_juice_in_base_case():
    rrs = rr.point_rrs()
    assert rrs["juice"]["T2_diabetes"] == pytest.approx(1.028)
    exp = pd.DataFrame(dict(scenario=[config.JUICE], grade_group=["high"], RIAGENDR=[1], race_eth=["NHW"],
                            pop_wt=[1.0], **{f"x_{p}": [0.0] for p in adult_cra.PATHWAYS}))
    exp["x_juice"] = -1.0
    p = adult_cra.pifs(exp, rrs)
    t2d = p[p["outcome"] == "T2_diabetes"].iloc[0]
    assert t2d["pif_joint"] == pytest.approx(1 - 1.028 ** -1)


def test_run_many_matches_point_estimate():
    means = pd.DataFrame(dict(
        scenario=[config.ALL, config.ALL], grade_group=["middle", "high"], RIAGENDR=[1, 1], race_eth=["NHW", "NHW"],
        pop_wt=[2.0, 1.0], mean_delta_added_sugars_gd=[2.0, 1.0], mean_delta_sodium_mgd=[0, 0],
        mean_delta_wholegrain_gd=[5.0, 3.0], mean_delta_fruit_cupeq_d=[0.05, 0.02],
        mean_delta_juice_cupeq_d=[0.05, 0.02], mean_delta_satfat_gd=[0.1, -0.1],
        mean_delta_fried_servings_d=[0.1, 0.0], mean_delta_procmeat_gd=[0.3, 0.3],
        mean_delta_yogurt_gd=[3.0, 3.0]))
    burden = pd.DataFrame([dict(outcome=o, RIAGENDR=1, race_eth="NHW", observed_deaths=1000.0,
                                observed_ylls=20000.0, observed_ylds=5000.0, observed_dalys=25000.0)
                           for o in config.OUTCOMES])
    a = adult_cra.run(means, burden, 0.25, 2000.0)
    b = adult_cra.run_many(means, burden, 0.25, 2000.0, [rr.point_rrs()])
    m = a.merge(b, on=["scenario", "outcome"])
    for meas in adult_cra.MEASURES:
        assert m[f"{meas}_averted_x"].to_numpy() == pytest.approx(m[f"{meas}_averted_y"].to_numpy())


def test_triangular_comonotonic_draws():
    u = np.array([0.0, 0.5, 1.0])
    v = valuation.rtriangular_from_u(u, 1.0, 2.0, 4.0)
    assert v[0] == pytest.approx(1.0) and v[-1] == pytest.approx(4.0)
    assert np.all(np.diff(v) > 0)


def test_nonlinear_whole_grain_pif_matches_mean_shift_for_a_log_linear_curve():
    # With log RR linear in intake, E[RR(X + d)] / E[RR(X)] = RR^d whatever the distribution.
    b = np.log(0.81) / 90
    grid = np.arange(0, 301, 15, dtype=float)
    curve = {"g": grid, "rr": np.exp(b * grid)}
    usual = np.vstack([np.linspace(0, 120, 99), np.linspace(5, 60, 99)])
    delta = np.array([2.0, 7.5])
    pif = adult_cra.nonlinear_wg_pif(delta, usual, curve)
    assert pif == pytest.approx(1 - np.exp(b * delta))


def test_nonlinear_whole_grain_pif_is_steeper_at_low_intake():
    curve = rr.nonlinear_curves("wg")["CHD"]
    low, high = np.full((1, 99), 5.0), np.full((1, 99), 150.0)
    d = np.array([2.0])
    assert adult_cra.nonlinear_wg_pif(d, low, curve)[0] > adult_cra.nonlinear_wg_pif(d, high, curve)[0] > 0


def test_nonlinear_curves_come_from_aune_table_s13():
    curves = rr.nonlinear_curves("wg")
    assert set(curves) == {"CHD", "stroke"}
    chd = dict(zip(curves["CHD"]["g"], curves["CHD"]["rr"]))
    assert chd[30] == 0.87 and chd[90] == 0.72 and chd[225] == 0.61
    stroke = dict(zip(curves["stroke"]["g"], curves["stroke"]["rr"]))
    assert stroke[30] == 0.88 and stroke[150] == 0.69


def test_adult_whole_grain_usual_intake_covers_every_burden_stratum():
    usual = adult_cra.load_adult_wg_usual(required=False)
    if usual is None:
        pytest.skip("adult_wholegrain_usual.csv not produced (R step not run)")
    burden = pd.read_csv(config.PARAMS_DIR / "mortality_by_stratum.csv")
    strata = set(zip(burden["RIAGENDR"].astype(int), burden["race_eth"]))
    assert strata <= set(usual)
    assert all((np.diff(p) >= 0).all() and p[0] >= 0 for p in usual.values())


def test_derived_relative_risks_match_their_sources():
    """The added-sugars, sodium -> stroke and fruit -> diabetes RRs are rebuilt by
    `python -m smcra.data_import.derive_rrs`; the registry must match."""
    from smcra.data_import import derive_rrs
    needed = [config.NHANES_DIR / f"{t}_{c}.xpt" for c in config.CYCLES for t in ("DEMO", "BMX")]
    if not all(p.exists() for p in needed) or not list(config.GBD_DIR.glob("*.csv")):
        pytest.skip("NHANES or GBD downloads not present")
    reg = derive_rrs.registry()
    base = reg[reg["set"] == "base"].set_index(["pathway", "outcome"])
    for key, (rr_, lo, hi) in derive_rrs.derive().items():
        assert tuple(base.loc[key, ["rr", "lower", "upper"]]) == pytest.approx((rr_, lo, hi), abs=1e-4), key


def test_cba_word_export_matches_the_workbook(tmp_path):
    import pandas as pd
    from docx import Document
    from smcra import word
    from smcra.excel import NUM1, Table
    t = Table("Table 8b", "Table 8b. Example", pd.DataFrame({"_g": ["A", "A", "B"], "Rate": ["3%", "7%", "3%"],
                                                              "PV ($B)": [1.0, 2.5, 3.25], "_b": [False, True, False]}),
              group_col="_g", bold_col="_b", formats={"PV ($B)": NUM1}, notes=["First note.", "Second."])
    path = word.write_word([t], [], tmp_path / "x.docx")
    doc = Document(path)
    tbl = doc.tables[0]
    texts = [[c.text for c in r.cells] for r in tbl.rows]
    assert texts[0] == ["Rate", "PV ($B)"]
    assert texts[1][0] == "A" and texts[2] == ["3%", "1.0"] and texts[3] == ["7%", "2.5"] and texts[4][0] == "B"
    cap = [p for p in doc.paragraphs if p.style.name == "Caption"][0]
    assert "(workbook Table 8b)" in cap.text and "Example" in cap.text
    assert [p.text for p in doc.paragraphs if p.style.name == "Table Note"] == ["Notes: First note.", "Second."]


def test_participation_is_off_by_default():
    assert config.PARTICIPATION == {"lunch": 1.0, "breakfast": 1.0}


def test_participation_scales_school_meal_changes_only(monkeypatch):
    """Children who leave NSLP/SBP get no dietary change; competitive foods are unaffected."""
    monkeypatch.setattr(config, "PARTICIPATION", {"lunch": 0.9, "breakfast": 0.8})
    df = items([
        dict(food_category="juice", meal_type="lunch", juice_cup_eq=0.5),
        dict(food_category="juice", meal_type="breakfast", juice_cup_eq=0.5),
        dict(food_category="juice", meal_type="none", is_reimbursable=False, juice_cup_eq=0.5),
    ])
    monkeypatch.setattr(scenarios, "APPLY_PLATE_WASTE", False)
    juice = scenarios.scenario_c(df, {})["delta_juice_cupeq"].iloc[0]
    assert juice == pytest.approx(0.5 * 0.9 + 0.5 * 0.8 + 0.5)
    mix = pd.DataFrame(dict(role=["displaced"], component=["juice"], juice_cupeq_removed_per_breakfast=[0.5],
                            added_sugars_g_removed_per_breakfast=[0.0], grain_item=["FALSE"],
                            oz_eq_share=[1.0], waste_fraction=[0.0]))
    h = scenarios.scenario_h(items([dict(meal_type="breakfast")]), mix)
    assert h["delta_juice_cupeq"].iloc[0] == pytest.approx(0.5 * 0.8)


def test_participation_stale_warning(monkeypatch, caplog):
    used = pd.DataFrame([dict(config.STEP3_SETTINGS)])
    monkeypatch.setattr(config, "load", lambda name, required=True: used)
    assert cba.warn_if_participation_stale()
    monkeypatch.setattr(config, "STEP3_SETTINGS", {**config.STEP3_SETTINGS, "participation_lunch": 0.9})
    assert not cba.warn_if_participation_stale()
    assert "participation" in caplog.text


def test_vegetable_days_reduce_whole_grain_change(monkeypatch):
    """Section 10: on vegetable days the grain item is replaced, so only grain days gain whole grain."""
    assert config.GRAIN_DAY_SHARE == pytest.approx({"lunch": 3.5 / 5, "breakfast": 4.5 / 5})
    monkeypatch.setattr(scenarios, "APPLY_PLATE_WASTE", False)
    df = items([dict(food_category="grain", meal_type="lunch", refined_grain_g=10.0),
                dict(food_category="grain", meal_type="breakfast", refined_grain_g=10.0)])
    wg = scenarios.scenario_b(df, {})["delta_wholegrain_g"].iloc[0]
    assert wg == pytest.approx(10 * 3.5 / 5 + 10 * 4.5 / 5)
