"""Presentation tables built from the cost ledger.

Every table is a ``ReportTable``: a title, a DataFrame whose first column is
the row label, number formats per column, optional bold total rows, and a
source/notes line. The Word and Excel writers render the same objects.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from ..assumptions import SCENARIOS
from .. import reimbursement
from ..crosscutting.equipment import life_years
from ..ledger import (ADMIN, CATEGORIES, EQUIPMENT, FOOD, HOUSEHOLD, INDUSTRY, LABOR, LOST_REVENUE, OPERATOR,
                      SFA, STATE, annualized, present_value)
from ..model import Results

M = 1e6
MONEY_M = "{:,.1f}"
MONEY = "${:,.2f}"
MONEY_INT = "${:,.0f}"
INT = "{:,.0f}"
SHARE = "{:.1%}"


@dataclass
class ReportTable:
    key: str
    title: str
    data: pd.DataFrame
    formats: dict[str, str] = field(default_factory=dict)   # column -> format (default MONEY_M)
    total_rows: list[int] = field(default_factory=list)     # row positions rendered bold with a rule
    note: str = ""
    indent_rows: list[int] = field(default_factory=list)    # row positions rendered as sub-items
    row_formats: dict[int, str] = field(default_factory=dict)  # row position -> format (overrides column)


class Reporter:
    def __init__(self, results: Results):
        self.r = results
        self.A = results.ctx.A
        self.L = results.ledger
        self.years = results.ctx.years
        self.base = int(self.A.num("discount_base_year"))
        self.rates = [self.A.num("discount_rate_a"), self.A.num("discount_rate_b")]
        self.basis = pd.Period(self.A.analysis_basis, "M").strftime("%B %Y")
        self.unit = f"millions of {self.basis} dollars"
        self._gaps: dict[str, pd.DataFrame] = {}

    def gap(self, scenario: str) -> pd.DataFrame:
        """Reimbursement-gap frame for a scenario (computed once per report)."""
        if scenario not in self._gaps:
            self._gaps[scenario] = reimbursement.gap(self.r, scenario)
        return self._gaps[scenario]

    # ── helpers ───────────────────────────────────────────────────────────
    def _ledger(self, scenario=None, category=None) -> pd.DataFrame:
        L = self.L
        if scenario is not None:
            L = L[L["scenario"].eq(scenario)]
        if category is not None:
            L = L[L["category"].isin([category] if isinstance(category, str) else category)]
        return L

    def stream(self, frame: pd.DataFrame, by: str | list[str], order=None, total_label="Total") -> pd.DataFrame:
        """Rows = ``by``; columns = fiscal years + five-year total ($M); plus a total row."""
        by = [by] if isinstance(by, str) else by
        wide = (frame.pivot_table(index=by, columns="fiscal_year", values="cost_usd", aggfunc="sum", sort=False)
                .reindex(columns=self.years, fill_value=0.0).fillna(0.0) / M)
        if order is not None:
            wide = wide.reindex([o for o in order if o in wide.index])
        wide.columns = [f"FY {y}" for y in self.years]
        wide["Total"] = wide.sum(axis=1)
        wide = wide.reset_index()
        total = {c: "" for c in by} | {by[0]: total_label} | wide.drop(columns=by).sum().to_dict()
        return pd.concat([wide, pd.DataFrame([total])], ignore_index=True)

    def pv_row(self, frame: pd.DataFrame) -> dict[str, float]:
        s = frame.groupby("fiscal_year")["cost_usd"].sum().reindex(self.years, fill_value=0.0)
        out = {"Undiscounted total": s.sum() / M}
        for r in self.rates:
            out[f"PV at {r:.0%}"] = present_value(self.years, s.values, r, self.base) / M
        for r in self.rates:
            out[f"Annualized at {r:.0%}"] = annualized(self.years, s.values, r, self.base) / M
        return out

    def _note(self, extra: str = "") -> str:
        base = (f"Costs are incremental to the baseline, in {self.unit}; negative values are savings. "
                f"Totals may not sum because of rounding.")
        return f"{base} {extra}".strip()

    def _pv_note(self) -> str:
        return (f"Present values discount fiscal-year costs to {self.base} at "
                f"{' and '.join(f'{r:.0%}' for r in self.rates)} (OMB Circular A-4); annualized values are the "
                f"constant annual amount over FY {self.years[0]}-{self.years[-1]} with the same present value.")

    # ── tables ────────────────────────────────────────────────────────────
    def summary_stream(self, scenario: str) -> ReportTable:
        data = self.stream(self._ledger(scenario), "category", order=CATEGORIES)
        data = data.rename(columns={"category": "Cost category"})
        return ReportTable(f"summary_{scenario}",
                           f"Estimated costs of the proposed rule by category, {scenario} estimate ({self.unit})",
                           data, total_rows=[len(data) - 1], note=self._note())

    def summary_discounted(self) -> ReportTable:
        rows = []
        for scenario in SCENARIOS:
            for cat in CATEGORIES + ["Total"]:
                frame = self._ledger(scenario, None if cat == "Total" else cat)
                rows.append({"Cost category": cat, "Scenario": scenario.capitalize(), **self.pv_row(frame)})
        data = pd.DataFrame(rows)
        data = data.pivot_table(index="Cost category", columns="Scenario", sort=False,
                                values=[c for c in data.columns if c not in ("Cost category", "Scenario")])
        # keep only annualized values for the range table; full PVs are in the per-scenario table
        cols = [(f"Annualized at {r:.0%}", s.capitalize()) for r in self.rates for s in SCENARIOS]
        data = data[cols].reindex(CATEGORIES + ["Total"])
        data.columns = [f"{s}, {a.replace('Annualized at ', '')}" for a, s in data.columns]
        data = data.reset_index()
        return ReportTable("annualized_range",
                           f"Annualized costs by category: low, central and high estimates ({self.unit} per year)",
                           data, total_rows=[len(data) - 1], note=self._note(self._pv_note()))

    def discounted_by_scenario(self) -> ReportTable:
        rows = [{"Estimate": s.capitalize(), **self.pv_row(self._ledger(s))} for s in SCENARIOS]
        return ReportTable("present_values",
                           f"Five-year costs, present values and annualized costs ({self.unit})",
                           pd.DataFrame(rows), note=self._note(self._pv_note()))

    def accounting_statement(self) -> ReportTable:
        rows = []
        for r in self.rates:
            vals = {s: annualized(self.years, self._ledger(s).groupby("fiscal_year")["cost_usd"].sum()
                                  .reindex(self.years, fill_value=0.0).values, r, self.base) / M
                    for s in SCENARIOS}
            rows.append({"Category": "Annualized monetized costs", "Discount rate": f"{r:.0%}",
                         "Low estimate": vals["low"], "Central estimate": vals["central"],
                         "High estimate": vals["high"]})
        for r in self.rates:
            vals = {s: annualized(self.years, self._participation(s).groupby("Fiscal year")
                                  ["Lost federal revenue ($)"].sum().reindex(self.years, fill_value=0.0).values,
                                  r, self.base) / M
                    for s in SCENARIOS}
            rows.append({"Category": "Transfers: lower federal reimbursements, from the Federal Government to SFAs "
                                     "and program operators (also counted in costs as lost revenue)",
                         "Discount rate": f"{r:.0%}", "Low estimate": vals["low"],
                         "Central estimate": vals["central"], "High estimate": vals["high"]})
        return ReportTable("accounting_statement",
                           f"Accounting statement: annualized costs and transfers, FY {self.years[0]}-"
                           f"{self.years[-1]} ({self.unit} per year)", pd.DataFrame(rows), formats={"Discount rate": "{}"},
                           note=self._note("Benefits are estimated in the cost-benefit model. Transfers are zero "
                                           "unless the participation switch is set below 1; lost reimbursements are "
                                           "a reduction in federal transfers that SFAs and program operators realize "
                                           "as a cost, so they appear in both rows (in costs, net of the food no "
                                           "longer bought for those meals). " + self._pv_note()))

    def food_by_provision(self, scenario: str = "central") -> ReportTable:
        frame = self._ledger(scenario, FOOD).copy()
        frame["Provision"] = "Section " + frame["provision_id"] + ": " + frame["provision"]
        data = self.stream(frame, ["Provision", "program"]).rename(columns={"program": "Program"})
        return ReportTable(f"food_by_provision_{scenario}",
                           f"Food costs by provision and program, {scenario} estimate ({self.unit})",
                           data, total_rows=[len(data) - 1], formats={"Program": "{}"},
                           note=self._note("Smart Snacks (Section 6) lost competitive-food revenue is reported "
                                           "separately. Section 13 savings are under "
                                           f"Alternative {self.A.text('s13_selected_alternative')}."))

    def food_range(self) -> ReportTable:
        frame = self._ledger(category=FOOD).copy()
        frame["Provision"] = "Section " + frame["provision_id"] + ": " + frame["provision"]
        data = (frame.pivot_table(index="Provision", columns="scenario", values="cost_usd", aggfunc="sum",
                                  sort=False)[list(SCENARIOS)] / M)
        data.loc["Total"] = data.sum()
        data.columns = [f"{s.capitalize()} (five-year total)" for s in SCENARIOS]
        data = data.reset_index()
        return ReportTable("food_range", f"Five-year food costs by provision: low, central and high ({self.unit})",
                           data, total_rows=[len(data) - 1], note=self._note())

    def labor(self, scenario: str = "central") -> ReportTable:
        data = self.stream(self._ledger(scenario, LABOR), "program", order=["NSLP", "SBP", "CACFP", "SFSP"])
        data = data.rename(columns={"program": "Program"})
        per_meal = self.r.detail("labor", "inputs", scenario)
        lunch, bfast = per_meal.loc[per_meal.Program.eq("NSLP"), "Labor per meal ($)"].iloc[0], \
            per_meal.loc[per_meal.Program.eq("SBP"), "Labor per meal ($)"].iloc[0]
        return ReportTable(f"labor_{scenario}", f"Labor costs by program, {scenario} estimate ({self.unit})",
                           data, total_rows=[len(data) - 1],
                           note=self._note(f"Full-implementation labor of ${lunch:.2f} per NSLP lunch and "
                                           f"${bfast:.2f} per SBP breakfast, averaged over all lunches and "
                                           "breakfasts (only the share the rule changes carries added labor), "
                                           "phased in by program."))

    def equipment(self, scenario: str = "central") -> ReportTable:
        frame = self._ledger(scenario, EQUIPMENT).copy()
        frame["Item"] = frame["program"] + ": " + frame["component"].str.replace(r"^\d+% of", "share of", regex=True)
        data = self.stream(frame, "Item", total_label="Total equipment and supplies").rename(columns={"Item": "Component"})
        how = {"share_of_food_and_labor": "SFA equipment and supplies are 10 percent of NSLP/SBP "
                                          "preparation-related food and labor costs.",
               "kits": "SFA costs apply the PPI-inflated KITS median equipment need to the affected share of "
                       "public SFAs.",
               "kits_items": "SFA costs price the KITS equipment items tied to the rule's provisions (see the "
                             "rule-relevant items table)."}[self.A.text("equip_sfa_method", scenario)]
        if self.A.text("equip_sfa_method", scenario) == "kits_items" and \
                self.A.text("equip_recurring_method", scenario) == "itemized":
            A = self.A
            how += (" Items are bought once, half in FY 2027 and half in FY 2028 (CACFP knife sets in FY 2028). "
                    f"Knife sets are replaced every {life_years(A, 'smallwares', scenario):g} years; "
                    f"durable items last {A.num('equip_life_years_durable', scenario):g} years, so none is "
                    "replaced in the period. Durable items carry maintenance and repair of "
                    f"{A.share('equip_maintenance_share', scenario):.1%} of purchase cost a year, and added combi "
                    f"ovens and holding cabinets use {A.num('equip_annual_kwh_combi_oven', scenario):,.0f} and "
                    f"{A.num('equip_annual_kwh_hot_holding', scenario):,.0f} kWh a year on a 180-day school "
                    f"schedule at ${A.usd('equip_electricity_price', scenario):.2f} per kWh (EIA commercial "
                    "average, January-September 2026). Items are in service from the middle of the purchase year.")
        else:
            how += (" The need is split into one-time capital (25 percent, FY 2027-2028) and recurring supplies "
                    "and maintenance (75 percent), following School Food Preparation Study cost shares.")
        return ReportTable(f"equipment_{scenario}", f"Equipment and supply costs, {scenario} estimate ({self.unit})",
                           data, total_rows=[len(data) - 1], note=self._note(how))

    def equipment_items(self, scenario: str = "central") -> ReportTable:
        """National need for the KITS items tied to the rule, as priced in one estimate."""
        t = self.r.detail("equipment", "kits_items", scenario).copy()
        t["Kitchen"] = t["Kitchen"].map({"school": "School", "central": "Central kitchen"})
        t["Tier"] = t["Tier"].str.capitalize()
        need = f"Need ({self.unit})"
        t[need] = t.pop("Need ($)") / M
        t = t.drop(columns=["Provisions", "Why it is counted", "Life class", "Energy use"])
        total = {"Item": "Total, rule-relevant items", "Kitchen": "", "Tier": "",
                 "Share of SFAs needing (2012)": float("nan"), "Share needing (applied)": float("nan"),
                 "Unit cost ($)": float("nan"), "Units": float("nan"), need: t[need].sum()}
        data = pd.concat([t, pd.DataFrame([total])], ignore_index=True)
        info = self.r.detail("equipment", "inputs", scenario).iloc[0]
        units = ("one per school in public SFAs" if info["Units per item"] == "per_school"
                 else "one per public SFA")
        scale = ("2012 shares as reported" if info["Scale on 2012 shares"] == 1 else
                 f"2012 shares scaled by {info['Scale on 2012 shares']:.3f} (today's 17 percent equipment-shortage "
                 "share over the 88 percent of SFAs needing equipment in 2012)")
        note = (f"KITS 2012 (Pew/RWJF, December 2013) share of SFAs needing each item ({scale}) × AutoQuotes unit "
                "cost (November 2012, PPI-converted) × units. School-kitchen items: "
                f"{units} (FNS-742); central-kitchen items: one per SFA with a central kitchen. Direct items follow "
                "from a provision; possible items (food processors, combi ovens) are plausible but uncertain. "
                "Low: direct and possible items, one per SFA, 2012 shares. High: direct items only, one per school, "
                "2012 shares.")
        return ReportTable(f"equipment_items_{scenario}",
                           f"Equipment need for rule-relevant KITS items, {scenario} estimate ({self.unit})", data,
                           total_rows=[len(data) - 1], note=note,
                           formats={"Item": "{}", "Kitchen": "{}", "Tier": "{}",
                                    "Share of SFAs needing (2012)": SHARE, "Share needing (applied)": SHARE,
                                    "Unit cost ($)": MONEY, "Units": INT})

    def equipment_methods(self) -> ReportTable:
        """Five-year SFA equipment cost under each method, by estimate."""
        info = {s: self.r.detail("equipment", "inputs", s).iloc[0] for s in SCENARIOS}
        methods = [("Rule-relevant KITS items (used)", "Five-year SFA cost, rule-relevant KITS items ($M)"),
                   ("KITS median need × affected SFAs", "Five-year SFA cost, KITS median benchmark ($M)"),
                   ("10 percent of preparation-related food and labor", "Five-year SFA cost, share of food and labor ($M)")]
        data = pd.DataFrame([{"Method": label, **{s.capitalize(): info[s][key] for s in SCENARIOS}}
                             for label, key in methods])
        note = ("Undiscounted FY 2027-2031 SFA equipment and supply costs (CACFP excluded). Only the first method "
            "enters the estimates; the others are comparison methods. "
                "The KITS median method applies 17 percent (low, central) or 88 percent (high) of public SFAs; the "
                "food-and-labor method moves with each estimate's food and labor costs. The item method itemizes recurring "
                "costs (replacement, maintenance, electricity); the KITS median method keeps the 25/75 "
                "capital/recurring split.")
        return ReportTable("equipment_methods", f"SFA equipment cost by method, five-year total ({self.unit})",
                           data, note=note, formats={"Method": "{}"})

    def category_range(self, category: str, key: str, title: str) -> ReportTable:
        rows = [{"Estimate": s.capitalize(), **self.pv_row(self._ledger(s, category))} for s in SCENARIOS]
        return ReportTable(key, f"{title}: low, central and high ({self.unit})", pd.DataFrame(rows),
                           note=self._note(self._pv_note()))

    def admin(self) -> ReportTable:
        t = self.r.detail("admin", "burden").copy()
        t["Annualized cost ($M)"] = t.pop("Annual cost ($)") / M
        total = {"Respondents": "Total", "Program": "", "Change in burden hours": t["Change in burden hours"].sum(),
                 "Loaded hourly wage ($)": float("nan"), "Annualized cost ($M)": t["Annualized cost ($M)"].sum()}
        data = pd.concat([t, pd.DataFrame([total])], ignore_index=True)
        data = data.rename(columns={"Annualized cost ($M)": f"Annual cost ({self.unit})",
                                    "Loaded hourly wage ($)": "Fully loaded hourly wage ($)"})
        w = self.r.detail("admin", "wage_derivation").set_index("Item")["Value"]
        note = (f"Program staff: BLS OEWS May 2025 hourly mean wage for Food Service Managers (11-9051) in Educational "
                f"Services, Local Government Owned (611003), ${w.iloc[0]:.2f}, grown {w.iloc[1] - 1:.1%} by Atlanta "
                f"Fed median wage growth to {self.basis} (${w.iloc[2]:.2f}) and multiplied by {w.iloc[3]:.2f} "
                f"(${w.iloc[4]:.2f}). Households: federal minimum wage ${w.iloc[5]:.2f} x {w.iloc[7]:.2f} "
                f"(${w.iloc[6]:.2f}). Burden hours from the information collection request (central estimate; "
                "the low and high estimates scale them by 0.75 and 1.25 and the high estimate loads staff "
                "wages by 2.0). The Atlanta Fed published "
                "no values for October 2025 or October 2026; October 2025 is interpolated and October 2026 carries "
                "forward September 2026.")
        return ReportTable("admin", "Estimated costs from changes in reporting and recordkeeping requirements",
                           data, total_rows=[len(data) - 1], note=note,
                           formats={"Respondents": "{}", "Program": "{}", "Change in burden hours": INT,
                                    "Fully loaded hourly wage ($)": MONEY})

    def software(self) -> ReportTable:
        detail = {s: self.r.detail("software", "components", s).set_index("Component") for s in SCENARIOS}
        info = {s: self.r.detail("software", "inputs", s).iloc[0] for s in SCENARIOS}
        rows = [{"Item": f"{c} (hours per SFA)", **{s.capitalize(): detail[s].loc[c, "Hours per SFA"]
                                                     for s in SCENARIOS}} for c in detail["central"].index]
        rows += [
            {"Item": "Total hours per SFA", **{s.capitalize(): info[s]["Hours per SFA"] for s in SCENARIOS}},
            {"Item": "Fully loaded hourly wage ($)", **{s.capitalize(): info[s]["Loaded hourly wage ($)"]
                                                        for s in SCENARIOS}},
            {"Item": "Cost per SFA ($)", **{s.capitalize(): info[s]["Cost per SFA ($)"] for s in SCENARIOS}},
            {"Item": "SFAs", **{s.capitalize(): info[s]["SFAs"] for s in SCENARIOS}},
            {"Item": f"One-time national cost ({self.unit})", **{s.capitalize(): info[s]["Total ($M)"]
                                                               for s in SCENARIOS}},
        ]
        data = pd.DataFrame(rows)
        n = len(detail["central"])
        fmt_rows = {**{i: "{:,.0f}" for i in range(n + 1)}, n + 1: MONEY, n + 2: MONEY, n + 3: INT, n + 4: MONEY_M}
        year = int(info["central"]["Fiscal year"])
        return ReportTable("software", "One-time administrative cost of updating menu-planning and "
                           "nutrient-analysis software", data, total_rows=[len(data) - 1], row_formats=fmt_rows,
                           note=(f"Incurred in FY {year} by all {int(info['central']['SFAs']):,} SFAs in the 2026 "
                               "FNS-742. USDA-approved nutrient-analysis vendors deliver rule updates within "
                               "existing subscriptions, so the incremental cost is staff time, valued at the "
                               "program-staff wage used for the information collection estimate. Hours are "
                               "analytic assumptions."))

    def admin_stream(self, scenario: str = "central") -> ReportTable:
        data = self.stream(self._ledger(scenario, ADMIN), "component").rename(columns={"component": "Component"})
        return ReportTable(f"admin_stream_{scenario}",
                           f"Administrative costs by component, {scenario} estimate ({self.unit})",
                           data, total_rows=[len(data) - 1], note=self._note())

    def section7(self) -> ReportTable:
        rows = []
        for s in SCENARIOS:
            d = self.r.detail("s7", "sbp_detail", s)
            applied = d.iloc[3]
            rows.append({"Estimate": s.capitalize(),
                         "Estimate I: muffin + cold cereal ($/breakfast)": d.iloc[1]["Net cost per breakfast ($)"],
                         "Estimate II: muffin + juice ($/breakfast)": d.iloc[2]["Net cost per breakfast ($)"],
                         "Applied ($/breakfast)": applied["Net cost per breakfast ($)"],
                         "SBP M/MA annual cost ($M)": applied["Annual cost ($M)"]})
        return ReportTable("section7_sbp", "Section 7 SBP meat/meat-alternate cost: two estimates and the range used",
                           pd.DataFrame(rows),
                           formats={c: "${:,.2f}" for c in rows[0] if "breakfast" in c},
                           note="Low applies estimate I, high applies estimate II, and the central estimate is the "
                                "midpoint of the two. Annual cost at full implementation.")

    def section7_nslp(self) -> ReportTable:
        L = self.L[self.L["provision_id"].eq("7") & self.L["program"].eq("NSLP")]
        by = {s: L[L["scenario"].eq(s)].groupby("fiscal_year")["cost_usd"].sum() / M for s in SCENARIOS}
        items = [("Food cost at full implementation (millions per year)",
                  lambda s: self.A.usd("s7_nslp_food_cost_full", s) / M, MONEY_M)]
        items += [(f"FY {y} (millions)", lambda s, y=y: float(by[s].get(y, 0.0)), MONEY_M) for y in self.years]
        items.append(("Five-year food cost (millions)", lambda s: float(by[s].sum()), MONEY_M))
        return self._items("section7_nslp", f"Section 7D: NSLP lunch meat/meat alternate minimum, food cost "
                           f"({self.basis} dollars)", items, total_last=True,
                           note=("Lunches must offer at least 2 oz eq of meat/meat alternate in grades K-8 and 3 oz "
                               "eq in grades 9-12. Annual food-cost inputs and ranges are recorded in the "
                               "assumptions registry. "
                                 "Effective July 1, 2029 (25% of the annual cost in FY 2029). Labor and equipment are "
                                 "in the cross-cutting estimates."))

    def reformulation(self) -> ReportTable:
        info = {sc: self.r.detail("s1", "reformulation_summary", sc).iloc[0] for sc in SCENARIOS}
        items = [
            ("Products between the 10 g limit and the 15 g ceiling", "Items between limit and ceiling", INT),
            ("Less: breakfast cereals (baseline 6 g/oz limit applies)", "Excluded breakfast cereals", INT),
            ("Products reformulated", "Products reformulated", INT),
            ("Formulas reformulated (formulas per product from the FDA model)", "Formulas reformulated", "{:,.1f}"),
            ("Cost per formula (2002 dollars)", "Cost per formula ($, 2002)", MONEY_INT),
            (f"Cost per formula ({self.basis} dollars)", "Cost per formula ($)", MONEY_INT),
            (f"One-time reformulation cost ({self.unit})", "Total reformulation cost ($M)", MONEY_M),
        ]
        data = pd.DataFrame([{"Item": label, **{sc.capitalize(): info[sc][col] for sc in SCENARIOS}}
                             for label, col, _ in items])
        fmt_rows = {i: f for i, (_, _, f) in enumerate(items)}
        year = int(self.A.num("s1_reformulation_fiscal_year"))
        return ReportTable("reformulation", "Section 1: one-time cost to reformulate grain products for the "
                           "added-sugars limit", data, total_rows=[len(data) - 1], row_formats=fmt_rows,
                           note=("FDA/RTI Reformulation Cost Model (2002 dollars), run for every formula in each "
                                 "category; only its cost per formula is used, applied to the K-12 catalog products "
                                 "above the 10 g limit and below 15 g (products at or above 15 g are assumed to be "
                                 "replaced). Low, mid and high model costs; CPI-U to "
                                 f"{self.basis}; incurred in FY {year}. Manufacturers are likely to pass "
                                 "reformulation costs on to school food authorities and other buyers through "
                                 "higher prices; the cost is counted once, here, and not again in food costs. "
                                 "The high estimate's industry reformulation total also includes "
                                 f"${self.r.detail('s11', 'whole_grain_reformulation', 'high').iloc[0]['Total ($M)']:,.1f} "
                                 "million to reformulate lunch grain products to 100% whole grain (Section 11), "
                                 "treated the same way."))

    def section11(self) -> ReportTable:
        cats = self.r.detail("s11", "categories").copy()
        data = pd.DataFrame({
            "Grain category": cats["Category"],
            "Price pairs": cats["Pairs"],
            "100% whole-grain premium ($ per oz-eq)": cats["Gap ($/oz-eq)"],
            "Weight": cats["Weight"],
        })
        sbp = self.r.detail("s11", "sbp_categories").set_index("Category").loc["Weighted average", "Gap ($/oz-eq)"]
        data = pd.concat([data, pd.DataFrame([{"Grain category": "Weighted average, breakfast grain categories (SBP)",
                                               "100% whole-grain premium ($ per oz-eq)": sbp}])], ignore_index=True)
        return ReportTable("section11_premium", "Section 11: price premium of 100% whole-grain over refined "
                           "grain items, by category", data, total_rows=[len(data) - 2],
                           formats={"Price pairs": "{:,.0f}", "100% whole-grain premium ($ per oz-eq)": "${:,.2f}",
                                    "Weight": SHARE},
                           note=(f"Central and high estimates. USDA ERS Purchase to Plate National Average Prices "
                                 f"(2017/2018), converted to {self.basis} dollars with CPI-U Food at Home; directly "
                                 "priced foods only. Premium per ounce-equivalent = price difference per gram x "
                                 "grams per ounce-equivalent (USDA Exhibit A: 22 g for crackers and hard pretzels, "
                                 "28 g for breads, rolls, tortillas and bagels). Weights are the number of products "
                                 "in each category in the K-12 grain catalog; unpriced lunch grain types take the "
                                 "weighted average. The low estimate uses the 100% whole wheat vs white bread gap "
                                 f"(BLS average retail prices): ${self.r.detail('s11', 'methods', 'low').iloc[1, 1]:.2f} "
                                 "per ounce-equivalent. Low and central estimates price "
                                 f"{self.r.detail('s11', 'stream', 'central')['Oz-eq per lunch'].iloc[0]:.2f} oz-eq "
                                 "per lunch (one catalog grain item); the high prices "
                                 f"{self.r.detail('s11', 'stream', 'high')['Oz-eq per lunch'].iloc[0]:.1f} oz-eq "
                                 "(the NSLP meal pattern: 10 oz-eq a week for grades 9-12, or about the K-8 "
                                 "weekly maximum, over 5 days)."))

    # ── costs relative to federal reimbursements (NSLP and SBP) ─────────────
    def reimbursement_rates(self) -> ReportTable:
        r = reimbursement.rates(self.r)
        data = pd.DataFrame({
            "Program": r["Program"].map({"NSLP": "NSLP (lunch)", "SBP": "SBP (breakfast)"}),
            "SY 2025-26 meals (millions)": r["SY 2025-26 meals"] / M,
            "SY 2025-26 federal cash reimbursements ($M)": r["SY 2025-26 cash payments ($)"] / M,
            "SY 2025-26 reimbursement per meal ($)": r["SY 2025-26 reimbursement per meal ($)"],
            "SY 2026-27 rate increase": r["SY 2026-27 rate increase"],
            "SY 2026-27 reimbursement per meal ($)": r["SY 2026-27 reimbursement per meal ($)"],
        })
        return ReportTable("reimbursement_rates", "Average federal reimbursement per meal, NSLP and SBP", data,
                           formats={"SY 2025-26 meals (millions)": "{:,.1f}",
                                    "SY 2025-26 reimbursement per meal ($)": "${:,.2f}",
                                    "SY 2026-27 rate increase": "{:.1%}",
                                    "SY 2026-27 reimbursement per meal ($)": "${:,.2f}"},
                           note=("Federal cash reimbursements and meals served, July 2025-June 2026 (USDA FNS "
                                 "National Level Monthly Data, as of November 13, 2026; preliminary). SY 2026-27 "
                                 "increase in national average payment rates from the July 16, 2026 Federal Register "
                                 "notice (CPI-U Food Away from Home, May 2025 to May 2026). Excludes USDA Foods."))

    def reimbursement_gap(self, scenario: str = "central") -> ReportTable:
        g = self.gap(scenario)
        years = self.years
        combo = g[g["Program"].eq("NSLP and SBP")].set_index("Fiscal year")
        prog = {p: g[g["Program"].eq(p)].set_index("Fiscal year") for p in reimbursement.PROGRAMS}
        rows, fmts = [], {}

        def add(label, series, fmt, total="sum"):
            vals = {f"FY {y}": series[y] for y in years}
            five = (sum(series[y] for y in years) if total == "sum" else total)
            rows.append({"Item": label, **vals, "Five-year total": five})
            fmts[len(rows) - 1] = fmt

        add("Expected federal reimbursements, NSLP ($M)", prog["NSLP"]["Expected reimbursements ($)"] / M, MONEY_M)
        add("Expected federal reimbursements, SBP ($M)", prog["SBP"]["Expected reimbursements ($)"] / M, MONEY_M)
        add("Expected federal reimbursements, total ($M)", combo["Expected reimbursements ($)"] / M, MONEY_M)
        labels = {FOOD: "Food", LOST_REVENUE: "Lost revenue", LABOR: "Labor",
                  EQUIPMENT: "Equipment and supplies", ADMIN: "Administrative (including software)"}
        for cat in reimbursement.COST_CATEGORIES:
            add(f"Added cost: {labels[cat]} ($M)", combo[f"{cat} ($)"] / M, MONEY_M)
        add("Added costs, total ($M)", combo["Added costs ($)"] / M, MONEY_M)
        total_share = combo["Added costs ($)"].sum() / combo["Expected reimbursements ($)"].sum()
        add("Added costs as a share of expected reimbursements", combo["Added costs / reimbursements"], "{:.1%}",
            total=total_share)
        for program, meal in (("NSLP", "lunch"), ("SBP", "breakfast")):
            p = prog[program]
            add(f"Reimbursement per {meal} ($)", p["Reimbursement per meal ($)"], "${:,.2f}", total=float("nan"))
            add(f"Added cost per {meal} ($)", p["Added cost per meal ($)"], "${:,.2f}", total=float("nan"))
            add(f"Reimbursement per {meal} needed to cover added costs ($)",
                p["Reimbursement per meal needed ($)"], "${:,.2f}", total=float("nan"))
            add(f"Added cost as a share of reimbursement per {meal}", p["Added costs / reimbursements"], "{:.1%}",
                total=p["Added costs ($)"].sum() / p["Expected reimbursements ($)"].sum())
        data = pd.DataFrame(rows)
        return ReportTable(f"reimbursement_gap_{scenario}",
                           f"The rule's added costs to SFAs relative to expected federal reimbursements, NSLP and "
                           f"SBP, {scenario} estimate ({self.basis} dollars)", data, row_formats=fmts,
                           total_rows=[2, 3 + len(reimbursement.COST_CATEGORIES)],
                           note=("Expected reimbursements = SY 2026-27 average reimbursement per meal x FY 2025 "
                                 "meals; rates are re-indexed to food-away-from-home prices each July, so they are "
                                 "constant in October 2026 dollars. Lost revenue includes Smart Snacks and, if the "
                                 "participation switch is set below 1, reimbursements lost on meals no longer served "
                                 "(so expected reimbursements stay at baseline meals). Added costs are those borne by SFAs; costs "
                                 "shared by NSLP and SBP (equipment, software, Smart Snacks, Buy American) are "
                                 "split by meals. Excludes Section 1 reformulation (an industry cost, though likely "
                                 "passed through in prices) and costs to State agencies, other program operators "
                                 "and households. SFAs already operate close to break-even, so these costs widen "
                                 "any existing gap between meal costs and reimbursements."))

    # ── participation switch (lost meals and federal revenue) ──────────────
    def _participation(self, scenario: str) -> pd.DataFrame:
        return reimbursement.participation_revenue(self.r, scenario)

    def participation(self) -> ReportTable:
        c = self._participation("central")
        A = self.A
        rows = []
        for program in c["Program"].unique():
            pc = c[c["Program"].eq(program)]
            start = pd.Period(A.text(f"participation_{program.lower()}_start"), "M").strftime("%B %Y")
            rows.append({
                "Program": program,
                "Participation at full effect": float(pc["Full-effect participation"].iloc[0]),
                "Change begins": start,
                "Federal revenue per meal ($)": float(pc["Revenue per meal ($)"].iloc[0]),
                "Food cost avoided per meal ($)": float(pc["Avoided food cost per meal ($)"].iloc[0]),
                "Meals lost (millions)": pc["Meals lost"].sum() / M,
                "Lost reimbursements ($M)": pc["Lost federal revenue ($)"].sum() / M,
                "Net lost revenue ($M)": pc["Net lost revenue ($)"].sum() / M,
            })
        data = pd.DataFrame(rows)
        sums = ["Meals lost (millions)", "Lost reimbursements ($M)", "Net lost revenue ($M)"]
        total = {"Program": "Total", "Participation at full effect": float("nan"), "Change begins": "",
                 "Federal revenue per meal ($)": float("nan"), "Food cost avoided per meal ($)": float("nan"),
                 **{k: data[k].sum() for k in sums}}
        data = pd.concat([data, pd.DataFrame([total])], ignore_index=True)
        method = A.text("participation_step_in")
        return ReportTable("participation", f"Participation changes by program: meals and revenue lost, central "
                           f"estimate, FY {self.years[0]}-{self.years[-1]} ({self.basis} dollars)", data,
                           formats={"Participation at full effect": "{:.1%}",
                                    "Federal revenue per meal ($)": "${:,.2f}",
                                    "Food cost avoided per meal ($)": "${:,.2f}",
                                    "Meals lost (millions)": "{:,.1f}"},
                           total_rows=[len(data) - 1],
                           note=("The RIA holds participation at FY 2025 meals; all values are zero unless a "
                                 "participation_* value in config/assumptions.csv is set below 1. Participation then "
                                 f"falls from the start month ({method} phase-in; a fiscal year carries only the months "
                                 "from the start), and the rule's food and labor costs for the lost meals are removed "
                                 "from the cost totals. Lost reimbursements are a reduction in federal transfers that "
                                 "SFAs (NSLP, SBP) and program operators (CACFP, SFSP, SMP) realize as a cost. Net "
                                 "lost revenue, counted in the cost totals under lost revenue, is the lost "
                                 "reimbursements less the food no longer bought for those meals (labor is not netted); "
                                 "the gross loss is shown as a transfer in the accounting statement. Revenue per meal: "
                                 "NSLP and SBP, the SY 2026-27 average reimbursement; CACFP, SFSP and SMP, FY 2025 "
                                 "federal costs per meal including administrative costs (FNS national program data), "
                                 "converted with CPI-U Food Away from Home. Food cost avoided: NSLP and SBP, SNMCS SY "
                                 "2014-15 median reported food cost per meal; CACFP, SNACS-II (program year 2022-23) "
                                 "median food cost by meal type, weighted by CACFP meals (both converted with CPI-U "
                                 "Food Away from Home); SFSP and SMP, an assumed 44.7% of revenue per meal (the SNMCS "
                                 "food share of lunch cost; a placeholder for SFSP). "
                                 "Excludes student payments for paid meals."))

    def participation_stream(self, scenario: str = "central") -> ReportTable:
        d = self._participation(scenario)
        wide = d.pivot(index="Program", columns="Fiscal year", values="Net lost revenue ($)") / M
        wide = wide.reindex(d["Program"].unique())
        wide.columns = [f"FY {y}" for y in wide.columns]
        for s in SCENARIOS:
            other = self._participation(s).groupby("Program")["Net lost revenue ($)"].sum() / M
            wide[f"Five-year, {s}"] = other.reindex(wide.index).to_numpy()
        data = wide.reset_index()
        data = pd.concat([data, pd.DataFrame([{"Program": "Total", **data.drop(columns="Program").sum()}])],
                         ignore_index=True)
        return ReportTable(f"participation_stream_{scenario}", f"Net revenue lost to participation changes by "
                           f"program: {scenario} estimate by fiscal year, and five-year low, central and high "
                           f"({self.unit})", data, total_rows=[len(data) - 1],
                           note=("Lost reimbursements less the food no longer bought; counted in the cost totals "
                                 "under lost revenue. Zero unless a participation_* value is set below 1; see the "
                                 "participation table."))

    def reimbursement_range(self) -> ReportTable:
        rows = []
        for s in SCENARIOS:
            g = self.gap(s)
            full = g[g["Fiscal year"].eq(self.years[-1])].set_index("Program")
            combo = g[g["Program"].eq("NSLP and SBP")]
            rows.append({"Estimate": s.capitalize(),
                         "Five-year added costs ($M)": combo["Added costs ($)"].sum() / M,
                         "Five-year share of reimbursements": (combo["Added costs ($)"].sum()
                                                               / combo["Expected reimbursements ($)"].sum()),
                         f"Added cost per lunch, FY {self.years[-1]} ($)": full.loc["NSLP", "Added cost per meal ($)"],
                         f"Added cost per breakfast, FY {self.years[-1]} ($)": full.loc["SBP", "Added cost per meal ($)"],
                         f"Share of reimbursements, FY {self.years[-1]}": full.loc["NSLP and SBP",
                                                                                     "Added costs / reimbursements"]})
        data = pd.DataFrame(rows)
        return ReportTable("reimbursement_range", "SFA added costs relative to expected reimbursements: low, central "
                           f"and high estimates ({self.basis} dollars)", data,
                           formats={c: ("{:.1%}" if "share" in c.lower() else "${:,.2f}" if "per" in c else MONEY_M)
                                    for c in data.columns if c != "Estimate"},
                           note="NSLP and SBP combined unless noted. See the preceding table for definitions.")

    def by_payer(self, scenario: str = "central") -> ReportTable:
        order = [SFA, OPERATOR, STATE, HOUSEHOLD, INDUSTRY]
        data = self.stream(self._ledger(scenario), "payer", order=order).rename(columns={"payer": "Cost borne by"})
        return ReportTable(f"payer_{scenario}", f"Costs by affected entity, {scenario} estimate ({self.unit})",
                           data, total_rows=[len(data) - 1], note=self._note())

    # ── calculation detail tables (one per provision / cost build-up) ──────
    def _items(self, key: str, title: str, items: list[tuple[str, object, str]], note: str = "",
               total_last: bool = False) -> ReportTable:
        """Rows of (label, value(scenario) or dict by scenario, format) x Low / Central / High columns."""
        rows, fmts = [], {}
        for i, (label, value, spec) in enumerate(items):
            vals = {s: (value(s) if callable(value) else value[s]) for s in SCENARIOS}
            rows.append({"Item": label, **{s.capitalize(): vals[s] for s in SCENARIOS}})
            fmts[i] = spec
        data = pd.DataFrame(rows)
        return ReportTable(key, title, data, row_formats=fmts, note=note,
                           total_rows=[len(data) - 1] if total_last else [])

    def section1_validation(self) -> ReportTable:
        v = self.r.detail("s1", "validation").copy()
        data = pd.DataFrame({"Measure": v["Measure"], "RIA narrative": v["RIA narrative"],
                             "K-12 grain catalog": v["Catalog"],
                             "Matches": v["Matches"].map({True: "Yes", False: "No"})})
        fmts = {0: INT, 1: INT, 2: SHARE, 3: SHARE}
        return ReportTable("section1_validation", "Section 1: K-12 grain catalog compared with the RIA narrative",
                           data, row_formats=fmts,
                           note=("Catalog counts are from the early-2026 K-12 grain-item catalog (by-type summary). "
                                 "A mismatch means the catalog extract and the narrative were prepared from "
                                 "different versions or definitions; the reformulation estimate uses the catalog."))

    def section1_items(self) -> ReportTable:
        d = self.r.detail("s1", "reformulation_items", "central")
        data = pd.DataFrame({"Grain type": d["Grain Type"], "Products": d["Products"],
                             "Formulas per product": d["Formulas per product"],
                             "Cost per product ($)": d["Cost per product ($)"],
                             "Cost ($M)": d["Cost ($)"] / M})
        total = {"Grain type": "Total", "Products": data["Products"].sum(), "Formulas per product": None,
                 "Cost per product ($)": None, "Cost ($M)": data["Cost ($M)"].sum()}
        data = pd.concat([data, pd.DataFrame([total])], ignore_index=True)
        return ReportTable("section1_items", f"Section 1: grain products reformulated, by grain type, central "
                           f"estimate ({self.basis} dollars)", data, total_rows=[len(data) - 1],
                           formats={"Products": INT, "Formulas per product": "{:.2f}", "Cost per product ($)": MONEY_INT,
                                    "Cost ($M)": MONEY_M},
                           note=("Products with added sugars above the 10 g limit and below 15 g, excluding breakfast "
                                 "cereals. Cost per product = FDA/RTI cost per formula (mid cost) x formulas per "
                                 "product, converted from 2002 dollars with CPI-U."))

    def section5(self) -> ReportTable:
        d = {s: self.r.detail("s5", "inputs", s).set_index("Input")["Value"] for s in SCENARIOS}
        g = lambda k: (lambda s: d[s][k])  # noqa: E731
        items = [
            ("NSLP lunches per year (millions)", lambda s: d[s]["NSLP lunches"] / 1e6, MONEY_M),
            ("Share of lunches with fried or par-fried chicken items", g("Affected share"), SHARE),
            ("Affected lunches per year (millions)", lambda s: d[s]["Affected lunches"] / 1e6, MONEY_M),
            ("Grilled chicken in place of nuggets ($ per affected lunch)", g("Chicken substitution increment"), "${:,.3f}"),
            ("Added ingredient ($ per affected lunch)", g("Added-ingredient increment"), "${:,.3f}"),
            ("Full-implementation food cost (millions per year)", g("Full-implementation food cost"), MONEY_M),
            ("CACFP lunches with a replaced item, cost-equivalent (millions)",
             lambda s: d[s]["CACFP lunches with a replaced item (cost-equivalent; not monetized)"] / 1e6, MONEY_M),
        ]
        return self._items("section5", f"Section 5: replacing fried and par-fried foods, cost build-up "
                           f"({self.basis} dollars)", items,
                           note=("Cost = affected lunches x (grilled non-breaded chicken cost less chicken nuggets + "
                                 "added ingredient), SNMCS SY 2014-15 prices converted with CPI-U food away from home. "
                                 "Added ingredient: none (low), fat-free mayonnaise (central), barbecue sauce (high). "
                                 "Phased in with the Section 5 schedule."))

    def section6(self) -> ReportTable:
        info = {s: self.r.detail("s6", "summary", s).iloc[0] for s in SCENARIOS}
        stream = {s: self.r.detail("s6", "stream", s) for s in SCENARIOS}
        f = lambda k: (lambda s: info[s][k])  # noqa: E731
        items = [
            ("Affected students (millions)", lambda s: info[s]["Affected students"] / 1e6, "{:,.2f}"),
            ("Affected SFAs", f("Affected SFAs"), INT),
            ("Competitive-food revenue loss per student ($ per year)", f("Revenue loss per student ($)"), MONEY),
            ("Net margin per dollar of lost revenue", f("Profit margin"), "{:.3f}"),
            ("Share of the first-year loss that never rebounds", f("Persistent loss share"), SHARE),
            ("First school-year net cost (millions)", f("First-year net cost ($M)"), MONEY_M),
            ("Five-year net cost (millions)", lambda s: stream[s]["Net cost ($M)"].sum(), MONEY_M),
        ]
        return self._items("section6", f"Section 6: lost competitive-food revenue (Smart Snacks), cost build-up "
                           f"({self.basis} dollars)", items, total_last=True,
                           note=("Net cost = affected students x revenue loss per student x net margin (the revenue "
                                 "lost less the food no longer bought). The loss starts July 1 of the effective school "
                                 "year and rebounds 20 percent of the first-year loss each school year down to the "
                                 "persistent share. Each fiscal year carries 3 months of the school year starting in its "
                                 "July and 9 months of the one before, so the first fiscal year has 25 percent of the "
                                 "first school-year loss. Revenue loss: Cohen et al. (2016); "
                                 "margin: SNMCS SY 2014-15 ($1.52 revenue per $1 cost for nonreimbursable foods)."))

    def section7_providers(self) -> ReportTable:
        frames = []
        for prog, key in (("CACFP", "cacfp_items"), ("SFSP", "sfsp_items")):
            d = self.r.detail("s7", key, "central")
            frames.append(pd.DataFrame({"Item": [f"{prog}: {c.replace(' (saving)', '').replace('Added M/MA', 'added M/MA').replace('Displaced item', 'displaced')}, {i.lower()}"
                                                 for c, i in zip(d["Component"], d["Item"])],
                                        "Share": d["Share"], "Servings (millions)": d["Servings"] / 1e6,
                                        "Unit cost ($)": d["Unit cost ($)"],
                                        "Cost ($M)": d["Cost ($M)"].where(~d["Component"].str.contains("Displaced"),
                                                                           -d["Cost ($M)"])}))
            net = frames[-1]["Cost ($M)"].sum()
            frames.append(pd.DataFrame([{"Item": f"{prog}: net annual cost", "Share": None,
                                         "Servings (millions)": None, "Unit cost ($)": None, "Cost ($M)": net}]))
        data = pd.concat(frames, ignore_index=True)
        totals = [i for i, x in enumerate(data["Item"]) if x.endswith("net annual cost")]
        return ReportTable("section7_providers", f"Section 7: added meat/meat alternate at CACFP and SFSP breakfasts, "
                           f"central estimate at full implementation ({self.basis} dollars)", data, total_rows=totals,
                           formats={"Share": SHARE, "Servings (millions)": MONEY_M, "Unit cost ($)": MONEY,
                                    "Cost ($M)": MONEY_M},
                           note=("Breakfasts without a meat/meat alternate add one, in the item mix observed in "
                                 "SNACS-II (CACFP) and the Summer Meals Study (SFSP); the displaced items are a saving "
                                 "(negative). Retail prices May 2026, converted with CPI-U food at home."))

    def section8(self) -> ReportTable:
        d = {s: self.r.detail("s8", "full_implementation", s).set_index("Program") for s in SCENARIOS}
        items = []
        for prog in d["central"].index:
            items.append((f"{prog}: juice servings replaced per year (millions)",
                          lambda s, p=prog: d[s].loc[p, "Juice servings replaced"] / 1e6, MONEY_M))
        items += [("Fruit in place of juice ($ per serving)", lambda s: d[s]["Fruit ($/serving)"].iloc[0], "${:,.3f}"),
                  ("Milk in place of juice ($ per serving)", lambda s: d[s]["Milk ($/serving)"].iloc[0], "${:,.3f}"),
                  ("Share replaced with milk", lambda s: self.A.share("s8_milk_replacement_share", s), SHARE),
                  ("Weighted cost ($ per serving)", lambda s: d[s]["Weighted ($/serving)"].iloc[0], "${:,.3f}"),
                  ("Full-implementation cost (millions per year)",
                   lambda s: d[s]["Full-implementation cost ($M)"].sum(), MONEY_M)]
        return self._items("section8", f"Section 8: replacing juice with whole fruit or milk, cost build-up "
                           f"({self.basis} dollars)", items, total_last=True,
                           note=("Cost = juice servings replaced x the price difference of the replacement mix (fruit, "
                                 "or milk for the milk share). Servings: RIA Table 35; price differences: SNMCS SY "
                                 "2014-15 converted with CPI-U food away from home."))

    def section10(self) -> ReportTable:
        d = {s: self.r.detail("s10", "stream", s) for s in SCENARIOS}
        items = []
        for prog, meal in (("NSLP", "lunches"), ("SBP", "breakfasts")):
            pick = lambda s, p=prog: d[s][d[s]["Program"].eq(p)]  # noqa: E731
            items += [
                (f"{prog}: {meal} a week using vegetables in place of grains",
                 lambda s, f=pick: f(s)["Vegetable days per week"].iloc[0], "{:.1f}"),
                (f"{prog}: share of Section 11 cost avoided", lambda s, f=pick: f(s)["Share of meals substituted"].iloc[0],
                 SHARE),
                (f"{prog}: Section 11 food cost, five-year (millions)",
                 lambda s, f=pick: f(s)["Section 11 food cost ($M)"].sum(), MONEY_M),
                (f"{prog}: offset, five-year (millions)", lambda s, f=pick: f(s)["Offset ($M)"].sum(), MONEY_M),
            ]
        items.append(("Total offset, five-year (millions)", lambda s: d[s]["Offset ($M)"].sum(), MONEY_M))
        return self._items("section10", f"Section 10: vegetables in place of grains, offset to the Section 11 "
                           f"whole-grain premium ({self.basis} dollars)", items, total_last=True,
                           note=("Offset = Section 11 food cost x vegetable days a week / 5. On days a vegetable "
                                 "replaces the grain item, no 100% whole-grain premium is paid; SNMCS item costs for "
                                 "a vegetable and a grain item are about equal, so the substitution adds no other food "
                                 "cost. Vegetable days are an analytic range: NSLP 2 / 1.5 / 1 and SBP 1 / 0.5 / 0 a "
                                 "week (low / central / high). Section 1 and 11 preparation labor and the Section 11 "
                                 "industry reformulation are not offset."))

    def section11_buildup(self) -> ReportTable:
        st = {s: self.r.detail("s11", "stream", s) for s in SCENARIOS}
        sb = {s: self.r.detail("s11", "sbp_stream", s) for s in SCENARIOS}
        wg = {s: self.r.detail("s11", "whole_grain_reformulation", s).iloc[0] for s in SCENARIOS}
        full = lambda s: st[s].iloc[-1]  # noqa: E731
        items = [
            ("Share of lunches already 100% whole grain", lambda s: full(s)["Existing share"], SHARE),
            ("Share of lunches replaced at full implementation", lambda s: full(s)["Replaced share"], SHARE),
            ("Ounce-equivalents of grain per lunch", lambda s: full(s)["Oz-eq per lunch"], "{:.2f}"),
            ("Premium, 100% whole grain over refined ($ per oz-eq)", lambda s: full(s)["Premium ($/oz-eq)"], "${:,.3f}"),
            ("Cost per affected lunch ($)", lambda s: full(s)["Cost per affected lunch ($)"], "${:,.3f}"),
            ("Full-implementation food cost (millions per year)", lambda s: full(s)["Food cost ($M)"], MONEY_M),
            ("Five-year food cost, NSLP (millions)", lambda s: st[s]["Food cost ($M)"].sum(), MONEY_M),
            ("SBP: share of breakfasts with breads, rolls, bagels, pancakes and similar items",
             lambda s: sb[s].iloc[-1]["Affected share"], SHARE),
            ("SBP: ounce-equivalents of grain per breakfast", lambda s: sb[s].iloc[-1]["Oz-eq per breakfast"], "{:.2f}"),
            ("SBP: premium, 100% whole grain over refined ($ per oz-eq)",
             lambda s: sb[s].iloc[-1]["Premium ($/oz-eq)"], "${:,.3f}"),
            ("SBP: cost per affected breakfast ($)", lambda s: sb[s].iloc[-1]["Cost per affected breakfast ($)"],
             "${:,.3f}"),
            ("SBP: full-implementation food cost (millions per year)", lambda s: sb[s].iloc[-1]["Food cost ($M)"],
             MONEY_M),
            ("Five-year food cost, SBP (millions)", lambda s: sb[s]["Food cost ($M)"].sum(), MONEY_M),
            ("Industry reformulation to 100% whole grain (millions, one-time)",
             lambda s: wg[s]["Total ($M)"], MONEY_M),
        ]
        return self._items("section11_buildup", f"Section 11: 100% whole-grain requirement, cost build-up "
                           f"({self.basis} dollars)", items,
                           note=("NSLP cost = NSLP lunches x replaced share x ounce-equivalents per lunch x premium. "
                                 "SBP cost (phase 2 only, from FY 2029) = SBP breakfasts x the affected breakfast "
                                 "share in the assumptions registry x ounce-equivalents per breakfast grain item x the premium for "
                                 "breakfast grain categories. Low uses the BLS whole wheat vs white bread gap; central "
                                 "and high the Purchase to Plate category premium; high prices 2.0 oz-eq per lunch "
                                 "and 1.8 per breakfast (NSLP and SBP meal patterns) and adds the one-time industry "
                                 "reformulation cost, including breakfast-only products."))

    def section13(self) -> ReportTable:
        d = self.r.detail("s13", "alternatives", "central")
        wide = d.pivot(index="Fiscal year", columns="Alternative", values="Net cost ($M)")
        data = pd.DataFrame({"Fiscal year": [f"FY {y}" for y in wide.index],
                             "Alternative A (selected): keep the 10% cap": wide["A"].to_numpy(),
                             "Alternative B: also drop cap tracking": wide["B"].to_numpy()})
        total = {"Fiscal year": "Total", **{c: data[c].sum() for c in data.columns[1:]}}
        data = pd.concat([data, pd.DataFrame([total])], ignore_index=True)
        return ReportTable("section13", f"Section 13: Buy American alternatives, net cost ({self.unit})", data,
                           total_rows=[len(data) - 1],
                           note=("Negative values are savings: food-cost increases avoided by keeping the 10 percent "
                                 "non-domestic cap instead of the 2024 rule's 8 percent (SY 2028-29) and 5 percent "
                                 "(SY 2031-32) caps ($0.40 million and $3 million a year, 2023 dollars), and for "
                                 "Alternative B the recordkeeping burden (89,030 hours x $54.05, 2022 wages). Converted "
                                 "to October 2026 dollars. Only Alternative A enters the totals."))

    def qualitative(self) -> ReportTable:
        d = self.r.detail("squalitative", "summary", "central")
        return ReportTable("qualitative", "Provisions not separately monetized", d.copy(),
                           formats={c: "{}" for c in d.columns},
                           note="Discussed qualitatively in the RIA; the reasons come from config/qualitative_provisions.csv.")

    def labor_derivation(self) -> ReportTable:
        from ..crosscutting import labor
        ctx = self.r.ctx
        pl = labor.production_labor(ctx)
        diff = labor.differences(ctx)
        mc = {s: self.r.detail("labor", "monte_carlo", s).iloc[0] for s in SCENARIOS}
        per = {s: self.r.detail("labor", "inputs", s).set_index("Program") for s in SCENARIOS}
        same = lambda v: (lambda s: v)  # noqa: E731
        A = self.A
        items = [
            ("SNMCS SY 2014-15 median labor per lunch (nominal $)", same(A.num("labor_snmcs_lunch_cost")), MONEY),
            ("Cost Study II SY 2005-06 median labor per lunch (nominal $)", same(A.num("labor_coststudy_lunch_cost")), MONEY),
            ("Production share of labor, SNMCS", same(A.num("labor_snmcs_production_share")), SHARE),
            ("Production share of labor, Cost Study II", same(A.num("labor_coststudy_production_share")), SHARE),
            (f"Production labor per lunch, SY 2014-15 ({self.basis} wages)", same(pl["lunch"]["snmcs"]), "${:,.3f}"),
            (f"Production labor per lunch, SY 2005-06 ({self.basis} wages)", same(pl["lunch"]["coststudy"]), "${:,.3f}"),
            ("Added production labor per lunch, 2005-06 to 2014-15", same(diff["lunch"]), "${:,.3f}"),
            ("NSLP factor: exposure x share of the difference", lambda s: mc[s].iloc[4], "{:.3f}"),
            ("SBP factor: exposure x share x breakfast share", lambda s: mc[s].iloc[5], "{:.3f}"),
            ("CACFP/SFSP factor: share x breakfast share", lambda s: mc[s].iloc[6], "{:.3f}"),
            ("Added labor per NSLP lunch ($)", lambda s: per[s].loc["NSLP", "Labor per meal ($)"], "${:,.3f}"),
            ("Added labor per SBP breakfast ($)", lambda s: per[s].loc["SBP", "Labor per meal ($)"], "${:,.3f}"),
            ("Full-implementation labor, all programs (millions per year)",
             lambda s: per[s]["Full-implementation labor ($M)"].sum(), MONEY_M),
        ]
        return self._items("labor_derivation", f"Labor: production-labor change per meal and the factors applied "
                           f"({self.basis} dollars)", items,
                           note=("Both studies' costs are converted with the ECI for state and local government service "
                                 "occupations (total compensation), so wage growth between them cancels and the "
                                 "difference measures added labor time and intensity. Breakfast uses the lunch change "
                                 "per meal times a share drawn uniform 0-1. Low, central and high are the 5th, 50th "
                                 "and 95th percentiles of 10,000 Monte Carlo draws of exposure, share of the "
                                 "difference and breakfast share."))

    def admin_wage(self) -> ReportTable:
        d = {s: self.r.detail("admin", "wage_derivation", s).set_index("Item")["Value"] for s in SCENARIOS}
        labels = list(d["central"].index)
        fmts = {"OEWS hourly mean wage, 11-9051, industry 611003": MONEY,
                "Median wage growth factor, 2025-05 to 2026-10": "{:.4f}", "Wage at analysis basis": MONEY,
                "Loading multiplier, program staff": "{:.2f}", "Fully loaded wage, program staff": MONEY,
                "Federal minimum wage": MONEY, "Fully loaded wage, households": MONEY,
                "Loading multiplier, households": "{:.2f}", "Burden-hour scale": "{:.2f}"}
        items = [(lab, (lambda s, k=lab: d[s][k]), fmts.get(lab, "{:,.2f}")) for lab in labels]
        return self._items("admin_wage", "Administrative costs: hourly wage derivation", items,
                           note=("Program-staff wage: BLS OEWS May 2025 mean for Food Service Managers in local "
                                 "government schools, grown to October 2026 with the Atlanta Fed Wage Growth Tracker "
                                 "and loaded for benefits and overhead (high: HHS default of 2.0). Households: federal "
                                 "minimum wage x 1.33."))


    def all(self) -> list[ReportTable]:
        return [
            self.summary_stream("central"), self.summary_stream("low"), self.summary_stream("high"),
            self.discounted_by_scenario(), self.summary_discounted(), self.accounting_statement(),
            self.food_by_provision("central"), self.food_range(),
            self.section5(), self.section6(), self.section7(), self.section7_nslp(), self.section7_providers(), self.section8(),
            self.section11(), self.section11_buildup(), self.section10(), self.section13(), self.qualitative(),
            self.labor("central"), self.category_range(LABOR, "labor_range", "Labor costs"), self.labor_derivation(),
            self.equipment("central"), self.category_range(EQUIPMENT, "equipment_range", "Equipment and supply costs"),
            self.equipment_items("central"), self.equipment_methods(),
            self.admin_stream("central"), self.category_range(ADMIN, "admin_range", "Administrative costs"),
            self.admin(), self.admin_wage(), self.software(),
            self.reformulation(), self.section1_items(), self.section1_validation(),
            self.reimbursement_rates(), self.reimbursement_gap("central"), self.reimbursement_range(),
            self.participation(), self.participation_stream("central"),
            self.by_payer("central"),
        ]
