"""Cost side and price basis of the cost-benefit model: reading the RIA cost
file, the October 2026 dollar basis, and a step-08 smoke test on synthetic
benefit data."""

import numpy as np
import pandas as pd
import pytest

from smcra import cba, config, prices, valuation as val

CPI_OCT26, CPI_2025 = 337.511, 322.115


def _write(path, basis):
    pd.DataFrame({"year": [1, 2, 3, 4, 5], "fiscal_year": range(2027, 2032),
                  "cost_low_usd": [1e8] * 5, "cost_central_usd": [2e8] * 5, "cost_high_usd": [4e8] * 5,
                  "dollar_basis": basis, "note": ""}).to_csv(path, index=False)


@pytest.fixture
def cost_file(tmp_path, monkeypatch):
    path = tmp_path / "program_costs.csv"
    _write(path, "constant 2026-10")
    monkeypatch.setattr(config, "PROGRAM_COSTS_CSV", path)
    return path


def test_analysis_basis_is_shared_with_the_ria_registry():
    assert prices.analysis_basis() == "2026-10"
    assert prices.basis_label() == "October 2026 dollars"


def test_reads_each_cost_scenario(cost_file):
    assert cba.program_costs("low")[0] == 1e8
    assert cba.program_costs("high")[-1] == 4e8
    with pytest.raises(KeyError):
        cba.program_costs("medium")


def test_october_2026_costs_are_used_as_written(cost_file):
    np.testing.assert_allclose(cba.real_program_costs("central"), 2e8)


def test_other_constant_basis_is_converted_and_nominal_rejected(cost_file):
    _write(cost_file, "constant 2025")
    np.testing.assert_allclose(cba.real_program_costs("central"), 2e8 * CPI_OCT26 / CPI_2025)
    _write(cost_file, "nominal")
    with pytest.raises(ValueError):
        cba.real_program_costs("central")


def test_welfare_values_are_converted_to_october_2026():
    params = val.econ_params()
    wv = val.welfare_values(params)  # also checks the source values against HHS Table 3
    assert val.value(wv, "VSLY", 0.03) == pytest.approx(611000 * CPI_OCT26 / CPI_2025)
    assert (wv["value_usd"] > wv["source_value_usd"]).all()


def test_every_dollar_parameter_has_a_price_basis():
    params = val.econ_params()
    usd = params[params["unit"].astype(str).str.contains("USD")]
    missing = usd.loc[usd["price_basis"].isna(), "parameter"].tolist()
    assert not missing, missing
    for name in usd["parameter"]:
        assert prices.param_factor(params, name) > 1.0  # all source years are before October 2026


def test_cost_of_illness_uses_medical_care_cpi():
    params = val.econ_params()
    assert val.get_usd(params, "diabetes_direct_cost_B") == pytest.approx(306.6 * 595.467 / 546.553, rel=1e-4)


def test_committed_cost_file_is_written_by_the_ria_model():
    tbl = pd.read_csv(config.PROGRAM_COSTS_CSV)
    assert {"cost_low_usd", "cost_central_usd", "cost_high_usd"} <= set(tbl.columns)
    assert tbl["dollar_basis"].eq("constant 2026-10").all()
    assert (tbl["cost_low_usd"] <= tbl["cost_central_usd"]).all()
    assert (tbl["cost_central_usd"] <= tbl["cost_high_usd"]).all()


def test_step08_runs_for_each_cost_scenario(cost_file, monkeypatch):
    from smcra.steps import step08_cost_benefit as s08
    years = np.arange(0, 11)
    traj = pd.concat([pd.DataFrame({"scenario": config.FOCAL_SCENARIO, "discount_rate": r, "year": years,
                                    "track": t, "pv_annual_usd": 5e8, "cum_pv_usd": 5e8 * years})
                      for r in config.PRESENTED_RATES for t in val.ALL_TRACKS])
    saved = {}
    monkeypatch.setattr(config, "load", lambda name, required=True: {
        "welfare_trajectory": traj, "household_food_trajectory": pd.DataFrame(
            columns=["scenario", "discount_rate", "year", "cum_pv_cost_usd"])}.get(name, pd.DataFrame()))
    monkeypatch.setattr(config, "save", lambda df, name: saved.__setitem__(name, df))
    monkeypatch.setattr(val, "econ_params", lambda: pd.DataFrame(
        {"parameter": ["welfare_value_real_growth"], "value": [0.0]}))
    monkeypatch.setattr(val, "mc_paths", lambda *a, **k: {t: np.tile(5e8 * years, (20, 1)) for t in val.ALL_TRACKS})
    s08.main()
    rng = saved["cba_cost_range"]
    assert set(rng["cost_scenario"]) == {"low", "central", "high"}
    assert rng["price_basis"].eq("2026-10").all()
    tot = rng[(rng["track"] == "total") & np.isclose(rng["discount_rate"], 0.03)].set_index("cost_scenario")
    assert tot.loc["low", "pv_costs_usd"] < tot.loc["central", "pv_costs_usd"] < tot.loc["high", "pv_costs_usd"]
    assert tot.loc["low", "bcr"] > tot.loc["central", "bcr"] > tot.loc["high", "bcr"]
    assert (saved["cba_summary"]["cost_scenario"] == "central").all()


# ── adults' continued diet costs ─────────────────────────────────────────────
def _pop():
    return pd.DataFrame({"age": range(0, 100), "population": 1000.0})


def _diet_file(tmp_path, monkeypatch):
    path = tmp_path / "household_diet_costs.csv"
    pd.DataFrame({"provision_id": ["1", "5", "7", "8", "10", "11"], "provision": "",
                  "annual_cost_low_usd": [0, 10e3, 2e3, 3e3, -1e3, 4e3],
                  "annual_cost_central_usd": [0, 20e3, 4e3, 6e3, -2e3, 8e3],
                  "annual_cost_high_usd": [0, 40e3, 8e3, 12e3, -4e3, 16e3],
                  "fiscal_year": 2031, "dollar_basis": "constant 2026-10"}).to_csv(path, index=False)
    monkeypatch.setattr(config, "HOUSEHOLD_DIET_COSTS_CSV", path)


def test_per_child_diet_cost_maps_provisions_to_scenarios(tmp_path, monkeypatch):
    from smcra import food_costs
    _diet_file(tmp_path, monkeypatch)
    per_child = food_costs.annual_cost_per_child(_pop(), "central")
    children = 14 * 1000.0  # ages 5-18
    assert per_child[config.FRIED] == pytest.approx(20e3 / children)
    # Section 10's offset (vegetable days) reduces the whole-grain diet cost
    assert per_child[config.WHOLE_GRAIN] == pytest.approx((8e3 - 2e3) / children)
    assert per_child[config.SUGAR] == 0.0
    assert per_child[config.ALL] == pytest.approx(36e3 / children)


def test_diet_costs_persist_with_the_same_persistence_as_benefits(tmp_path, monkeypatch):
    from smcra import food_costs
    _diet_file(tmp_path, monkeypatch)
    means = pd.DataFrame({"scenario": [config.ALL]})
    years = np.arange(0, 4)
    hh = food_costs.trajectory(means, 0.25, _pop(), [0.0], years, cost_scenarios=("central",))
    per_adult = 0.25 * 36e3 / 14_000
    # year t: adults aged 19 to 18 + t
    np.testing.assert_allclose(hh["annual_cost_usd"], per_adult * 1000.0 * np.array([0, 1, 2, 3]))
    double = food_costs.trajectory(means, 0.5, _pop(), [0.0], years, cost_scenarios=("central",))
    np.testing.assert_allclose(double["annual_cost_usd"], 2 * hh["annual_cost_usd"])


def test_step08_headline_cost_includes_adult_diet_costs(cost_file, monkeypatch):
    from smcra.steps import step08_cost_benefit as s08
    years = np.arange(0, 11)
    traj = pd.concat([pd.DataFrame({"scenario": config.FOCAL_SCENARIO, "discount_rate": r, "year": years,
                                    "track": t, "pv_annual_usd": 5e8, "cum_pv_usd": 5e8 * years})
                      for r in config.PRESENTED_RATES for t in val.ALL_TRACKS])
    hh = pd.concat([pd.DataFrame({"scenario": config.FOCAL_SCENARIO, "cost_scenario": cs, "discount_rate": r,
                                  "year": years, "cum_pv_cost_usd": 1e7 * years})
                    for cs in config.COST_SCENARIOS for r in config.PRESENTED_RATES])
    saved = {}
    monkeypatch.setattr(config, "load", lambda name, required=True: {
        "welfare_trajectory": traj, "household_food_trajectory": hh}.get(name, pd.DataFrame()))
    monkeypatch.setattr(config, "save", lambda df, name: saved.__setitem__(name, df))
    monkeypatch.setattr(val, "econ_params", lambda: pd.DataFrame(
        {"parameter": ["welfare_value_real_growth"], "value": [0.0]}))
    monkeypatch.setattr(val, "mc_paths", lambda *a, **k: {t: np.tile(5e8 * years, (20, 1)) for t in val.ALL_TRACKS})
    s08.main()
    x = saved["cba_summary"].query("track == 'total'").iloc[0]
    assert x["pv_household_usd"] == pytest.approx(1e8)
    assert x["pv_costs_usd"] == pytest.approx(x["pv_program_costs_usd"] + 1e8)
    assert x["bcr"] < x["bcr_program_only"]
