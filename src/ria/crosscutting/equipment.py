"""Cross-cutting equipment and supplies.

SFAs (``equip_sfa_method``; every estimate uses ``kits_items``):
  * ``kits_items``: only the KITS 2012 items tied to the rule's provisions,
    each priced as share of SFAs needing it x unit cost x units (one per school
    or one per SFA), optionally scaled from the 2012 need share to today's
    shortage share. Low = direct + possible items, one per SFA; central = direct
    + possible, one per school, scaled; high = direct items, one per school.
  * ``kits``: the inflated KITS median need per SFA x public SFAs x affected share;
  * ``share_of_food_and_labor``: a share of NSLP/SBP preparation-related food
    costs plus labor.
Recurring costs (``equip_recurring_method``):
  * ``itemized``: the item need is a one-time purchase spread over the startup
    years; short-lived items (smallwares) are bought again at the end of their
    service life; durable items carry annual maintenance and repair as a share
    of purchase cost; ovens and holding cabinets carry annual electricity use.
    Items are in service from the middle of their purchase year.
  * ``split``: the need is split into one-time capital and recurring supplies
    using the School Food Preparation Study cost shares (the KITS median
    benchmark always uses this split).
All three SFA methods are computed on every run and reported for comparison;
only the selected one enters the ledger.
CACFP outlets: knife/cutting-board sets for an affected share of outlets.
Must run after the provisions and labor, because the food-and-labor method reads
the ledger.
"""

from __future__ import annotations

import math

import pandas as pd

from ..context import Context
from ..ledger import EQUIPMENT, FOOD, LABOR, OPERATOR, SCHOOL_MEALS, SFA

NAME = "Cross-cutting equipment and supplies"
SCHOOL_PROGRAMS = {"NSLP", "SBP"}
CAPITAL = "One-time capital equipment"
RECURRING = "Recurring supplies and maintenance"
REPLACEMENT = "Replacement of short-lived items"
MAINTENANCE = "Maintenance and repair"
ENERGY = "Electricity"


def timing(total: float, capital_share: float, start: int, startup_years: int, recurring_full: int,
           years: list[int]) -> dict[int, tuple[float, float]]:
    """(capital, recurring) by year: capital spread evenly over the startup years;
    recurring phases in with startup and is at the full level from ``recurring_full``."""
    capital, recurring = total * capital_share, total * (1 - capital_share)
    out = {}
    for y in years:
        k = y - start
        cap = capital / startup_years if 0 <= k < startup_years else 0.0
        if y < start:
            rec = 0.0
        elif y >= recurring_full:
            rec = recurring
        else:
            rec = recurring * min(k + 1, startup_years) / startup_years
        out[y] = (cap, rec)
    return out


def item_scale(ctx: Context, scenario: str) -> float:
    """Factor applied to the 2012 item shares: 1, or today's shortage share over the
    KITS 2012 need share (``equip_sfa_affected_share`` central / high)."""
    A = ctx.A
    if not A.value("equip_kits_items_scale_to_current", scenario):
        return 1.0
    return A.share("equip_sfa_affected_share", "central") / A.share("equip_sfa_affected_share", "high")


def item_need(ctx: Context, scenario: str) -> tuple[pd.DataFrame, float]:
    """Rule-relevant KITS items: (one row per item, national need in analysis dollars).

    School-kitchen items: share of SFAs needing the item x scale x unit cost x
    units, where units are public schools (``per_school``) or public SFAs
    (``per_sfa``). Central-kitchen items: one per public SFA with a central kitchen.
    """
    A = ctx.A
    tiers = set(A.items("equip_kits_items_tiers", scenario))
    quantity = A.text("equip_kits_items_quantity", scenario)
    if quantity not in {"per_school", "per_sfa"}:
        raise ValueError(f"Unknown equip_kits_items_quantity {quantity!r}")
    school_units = A.num("school_count_public_sfas") if quantity == "per_school" else A.num("sfa_count_public")
    central_units = A.num("sfa_count_public") * A.share("equip_kits_central_kitchen_share", scenario)
    scale = item_scale(ctx, scenario)
    items = ctx.inputs.kits_equipment_items
    items = items[items["rule_relevant"].eq("yes") & items["tier"].isin(tiers)].copy()
    if items.empty:
        raise ValueError(f"No KITS items match equip_kits_items_tiers {sorted(tiers)}")
    items["Unit cost ($)"] = [cost * A.prices.factor(index, basis, A.analysis_basis)
                              for cost, basis, index in zip(items["unit_cost"], items["price_basis"],
                                                            items["price_index"])]
    items["Share needing (applied)"] = items["share_needing"] * scale
    items["Units"] = items["kitchen"].map({"school": school_units, "central": central_units})
    items["Need ($)"] = items["Share needing (applied)"] * items["Unit cost ($)"] * items["Units"]
    frame = items.rename(columns={"item": "Item", "kitchen": "Kitchen", "tier": "Tier",
                                  "share_needing": "Share of SFAs needing (2012)", "provisions": "Provisions",
                                  "reason": "Why it is counted", "life_class": "Life class",
                                  "energy_item": "Energy use"})
    frame = frame[["Item", "Kitchen", "Tier", "Provisions", "Share of SFAs needing (2012)",
                   "Share needing (applied)", "Unit cost ($)", "Units", "Need ($)", "Life class", "Energy use",
                   "Why it is counted"]].reset_index(drop=True)
    return frame, float(frame["Need ($)"].sum())


def itemized(ctx: Context, scenario: str, items: pd.DataFrame, start: int, purchase_years: int
             ) -> dict[str, dict[int, float]]:
    """Cost by component and year for purchased items (``itemized`` recurring method).

    ``items`` needs columns Need ($), Unit cost ($), Life class and Energy use.
    Purchases are spread evenly over ``purchase_years`` from ``start``; an item
    bought in year p is in service for half of p and all later years, and is
    bought again every ``life`` years (rounded) within the horizon.
    """
    A, years = ctx.A, ctx.years
    out = {c: dict.fromkeys(years, 0.0) for c in (CAPITAL, REPLACEMENT, MAINTENANCE, ENERGY)}
    maintenance = A.share("equip_maintenance_share", scenario)
    price = A.usd("equip_electricity_price", scenario)
    buy = {start + k: 1 / purchase_years for k in range(purchase_years)}

    def in_service(y: int) -> float:
        return sum(f * (0.5 if p == y else 1.0) for p, f in buy.items() if p <= y)

    for row in items.itertuples(index=False):
        need = row[items.columns.get_loc("Need ($)")]
        units = need / row[items.columns.get_loc("Unit cost ($)")]
        life_class = row[items.columns.get_loc("Life class")]
        energy = row[items.columns.get_loc("Energy use")]
        life = life_years(A, life_class, scenario)
        kwh = A.num(f"equip_annual_kwh_{energy}", scenario) if energy else 0.0
        for p, f in buy.items():
            if p in out[CAPITAL]:
                out[CAPITAL][p] += need * f
            k = 1
            while (y := p + math.floor(k * life + 0.5)) <= years[-1]:
                if y in out[REPLACEMENT]:
                    out[REPLACEMENT][y] += need * f
                k += 1
        for y in years:
            share = in_service(y)
            if life_class == "durable":
                out[MAINTENANCE][y] += maintenance * need * share
            out[ENERGY][y] += units * share * kwh * price
    return out


def life_years(A, life_class: str, scenario: str) -> float:
    """Service life in years. Smallwares are ranged as replacements per year, so that the
    registry's low <= central <= high order still runs from low cost to high cost."""
    if life_class == "smallwares":
        return 1 / A.num("equip_replacements_per_year_smallwares", scenario)
    return A.num(f"equip_life_years_{life_class}", scenario)


def _add(ledger, stream: dict[int, tuple[float, float]], program: str, payer: str) -> None:
    """Book a ``timing`` (capital, recurring) stream."""
    for y, (cap, rec) in stream.items():
        ledger.add(y, EQUIPMENT, cap, provision_id="equipment", provision=NAME, program=program,
                   payer=payer, component=CAPITAL)
        ledger.add(y, EQUIPMENT, rec, provision_id="equipment", provision=NAME, program=program,
                   payer=payer, component=RECURRING)


def _add_components(ledger, components: dict[str, dict[int, float]], program: str, payer: str) -> None:
    for component, by_year in components.items():
        for y, v in by_year.items():
            if v:
                ledger.add(y, EQUIPMENT, v, provision_id="equipment", provision=NAME, program=program,
                           payer=payer, component=component)


def _as_components(stream: dict[int, tuple[float, float]]) -> dict[str, dict[int, float]]:
    return {CAPITAL: {y: c for y, (c, _) in stream.items()}, RECURRING: {y: r for y, (_, r) in stream.items()}}


def run(ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
    A = ctx.A
    supply, capital = A.num("equip_study_supply_cost"), A.num("equip_study_capital_cost")
    capital_share = capital / (supply + capital)
    method = A.text("equip_sfa_method", scenario)
    startup = (int(A.num("equip_sfa_startup_fy")), int(A.num("equip_sfa_startup_years")),
               int(A.num("equip_sfa_recurring_full_fy")))

    def sfa_stream(need: float) -> dict[int, tuple[float, float]]:
        return timing(need, capital_share, *startup, ctx.years)

    # Every SFA method, so the report can compare them; only ``method`` is booked.
    items, items_need = item_need(ctx, scenario)
    per_sfa = A.usd("equip_kits_median_need_per_sfa", scenario)
    affected = A.num("sfa_count_public") * A.share("equip_sfa_affected_share", scenario)
    share = A.share("equip_share_of_food_and_labor", scenario)
    eligible = set(A.items("equip_eligible_provisions", scenario))
    led = ledger.frame()
    base = led[led["program"].isin(SCHOOL_PROGRAMS)
               & ((led["category"].eq(FOOD) & led["provision_id"].isin(eligible)) | led["category"].eq(LABOR))]
    food_labor = base.groupby("fiscal_year")["cost_usd"].sum().reindex(ctx.years, fill_value=0.0) * share
    recurring = A.text("equip_recurring_method", scenario)
    if recurring not in {"itemized", "split"}:
        raise ValueError(f"Unknown equip_recurring_method {recurring!r}")
    item_components = (itemized(ctx, scenario, items, startup[0], startup[1]) if recurring == "itemized"
                       else _as_components(sfa_stream(items_need)))
    streams = {"kits_items": item_components, "kits": _as_components(sfa_stream(per_sfa * affected))}
    if method not in {*streams, "share_of_food_and_labor"}:
        raise ValueError(f"Unknown equip_sfa_method {method!r}")
    if method == "share_of_food_and_labor":
        for y, v in food_labor.items():
            ledger.add(y, EQUIPMENT, v, provision_id="equipment", provision=NAME, program=SCHOOL_MEALS,
                       payer=SFA, component=f"{share:.0%} of preparation-related food and labor")
    else:
        _add_components(ledger, streams[method], SCHOOL_MEALS, SFA)

    five = {m: sum(sum(v.values()) for v in comps.values()) / 1e6 for m, comps in streams.items()}
    info = {"Scenario": scenario, "SFA method": method, "Recurring method (items)": recurring,
            "Capital share (split method)": capital_share,
            "Item tiers": ", ".join(A.items("equip_kits_items_tiers", scenario)),
            "Units per item": A.text("equip_kits_items_quantity", scenario),
            "Scale on 2012 shares": item_scale(ctx, scenario),
            "Public SFAs": A.num("sfa_count_public"), "Public-SFA schools": A.num("school_count_public_sfas"),
            "Item-based need ($M)": items_need / 1e6,
            "Five-year SFA cost, rule-relevant KITS items ($M)": five["kits_items"],
            **{f"Items, five-year {c.lower()} ($M)": sum(v.values()) / 1e6 for c, v in item_components.items()},
            "KITS median need per SFA ($)": per_sfa,
            "PPI factor (Nov. 2012 to analysis basis)": A.price_factor("equip_kits_median_need_per_sfa"),
            "Affected SFAs (median method)": affected, "KITS median benchmark need ($M)": per_sfa * affected / 1e6,
            "Five-year SFA cost, KITS median benchmark ($M)": five["kits"],
            "Five-year SFA cost, share of food and labor ($M)": food_labor.sum() / 1e6}

    outlets = A.num("equip_cacfp_outlets", scenario) * A.share("equip_cacfp_affected_share", scenario)
    kit = A.usd("equip_cacfp_kit_cost", scenario)
    start = int(A.num("equip_cacfp_startup_fy"))
    recurring_full = int(A.num("equip_cacfp_recurring_full_fy"))  # split method only
    if recurring == "itemized":
        kits = pd.DataFrame([{"Need ($)": outlets * kit, "Unit cost ($)": kit, "Life class": "smallwares",
                              "Energy use": ""}])
        _add_components(ledger, itemized(ctx, scenario, kits, start, 1), "CACFP", OPERATOR)
    else:
        _add(ledger, timing(outlets * kit, capital_share, start, 1, recurring_full, ctx.years), "CACFP", OPERATOR)
    info.update({"CACFP affected outlets": outlets, "Kit cost per outlet ($)": kit,
                 "CACFP benchmark ($M)": outlets * kit / 1e6})
    return {"inputs": pd.DataFrame([info]), "kits_items": items}
