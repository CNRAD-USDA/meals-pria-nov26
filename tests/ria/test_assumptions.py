"""The assumptions registry: validation, midpoints, price conversion, hygiene."""

import pandas as pd
import pytest

from ria.assumptions import Assumptions, PriceIndexes


def test_registry_loads_and_every_entry_is_used(results):
    # the results fixture ran the whole model; the report reads the discounting parameters
    from ria import bridge
    from ria.reporting.tables import Reporter
    Reporter(results).all()
    bridge.household_diet_costs(results)
    cba_rows = set(results.ctx.A.table.query("section == 'cost-benefit'")["id"])
    unused = [u for u in results.ctx.A.unused() if u not in cba_rows]
    assert unused == [], "Remove unused rows from config/ or use them"


def test_cost_benefit_registry_rows_are_used_by_the_cost_benefit_model(ctx):
    from pathlib import Path
    source = "".join(p.read_text(encoding="utf-8") for p in Path("src/smcra").rglob("*.py"))
    rows = ctx.A.table.query("section == 'cost-benefit'")["id"]
    assert len(rows) > 0
    assert [r for r in rows if f'"{r}"' not in source] == []


def test_midpoint_central_is_average_of_low_and_high(ctx):
    A = ctx.A
    assert A.num("s7_sbp_pattern_ii_share", "central") == pytest.approx(0.5)


def test_price_conversion_uses_registry_basis(ctx):
    A = ctx.A
    # SNMCS Oct-2014 value inflated with CPI-U FAFH Oct 2014 -> Oct 2026
    assert A.usd("s5_nonfried_chicken_increment") == pytest.approx(0.06 * 400.85 / 251.1)
    # Values already in October 2026 dollars are unchanged
    assert A.usd("s7_sbp_muffin_cost") == pytest.approx(0.396)


def test_every_dollar_value_records_its_price_basis(ctx):
    t = ctx.A.table
    usd = t[t["unit"].str.contains("USD")]
    assert usd["price_basis"].str.strip().ne("").all(), usd.loc[usd["price_basis"].eq(""), "id"].tolist()
    for pid in usd["id"]:  # every basis converts to October 2026
        assert ctx.A.price_factor(pid) > 0


def test_ppi_levels_are_on_one_base(ctx):
    """Regression: Oct 2012/2013 PPI were once entered on a different base (117.5/117.3)."""
    p = ctx.A.prices
    assert p.level("PPI_WPUFD4111", "2012-10") == pytest.approx(200.9)
    assert p.level("PPI_WPUFD4111", "2013-10") == pytest.approx(204.4)
    assert ctx.A.price_factor("equip_kits_median_need_per_sfa") == pytest.approx(287.881 / 203.1)


def _registry(tmp_path, ctx, edit):
    table = ctx.A.table.reset_index(drop=True).copy()
    edit(table)
    cfg = tmp_path / "config"
    cfg.mkdir()
    table.to_csv(cfg / "assumptions.csv", index=False)
    ctx.A.schedules.to_csv(cfg / "schedules.csv", index=False)
    return cfg


def test_validation_rejects_misordered_range(tmp_path, ctx):
    def edit(t):
        t.loc[t["id"].eq("labor_share_of_difference"), ["low", "high"]] = ["1.0", "0.25"]
    with pytest.raises(ValueError, match="low <= central <= high"):
        Assumptions.load(_registry(tmp_path, ctx, edit))


def test_validation_rejects_duplicates(tmp_path, ctx):
    def edit(t):
        t.loc[len(t)] = t.iloc[0]
    with pytest.raises(ValueError, match="Duplicate"):
        Assumptions.load(_registry(tmp_path, ctx, edit))


def test_schedules_cover_horizon(ctx):
    for name in ctx.A.schedules["schedule"].unique():
        assert list(ctx.A.schedule(name)) == ctx.years
