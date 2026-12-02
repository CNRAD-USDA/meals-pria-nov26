"""Step 10 - tables (one Excel workbook, Word-pasteable) and figures
(Word-ready PNGs, no captions) from the outputs of steps 03-09.

  output/tables/tables.xlsx           every table, one sheet each
  output/tables/*.csv                 long-format data behind tables 7, 9, 12
  output/figures/figNN_*.png          600 dpi, 6.5 in wide, no titles
  output/figures/figure_notes.md      suggested caption for each figure
"""

from __future__ import annotations

import logging
import textwrap

import matplotlib.ticker as mtick
import numpy as np
import pandas as pd

from .. import adult_cra, config, excel, figures as F, prices, rr, scenarios, valuation as val
from ..excel import NUM0, NUM1, NUM2, PCT1, Table, ci

log = logging.getLogger(__name__)

SC = config.SCENARIOS
LBL = config.SCENARIO_LABELS
OUT = config.OUTCOME_LABELS
RATE_TXT = {0.0: "0%", 0.03: "3%", 0.07: "7%"}
PERS = f"Persistence base case {config.PERSISTENCE_BASE:.0%}."
# All dollar values are in the repository-wide analysis price basis (October 2026).
DOLLARS = prices.basis_label()
VALUES_NOTE = (f"HHS 2026 standard values (published in 2025 USD) converted to {DOLLARS} with CPI-U.")
COST_LABEL = "Cost (program + adult diet)" if config.COUNT_HOUSEHOLD_DIET_COSTS else "Program cost"
COSTS_NOTE = (
    "Costs: the RIA's incremental school program costs for FY 2027–2031 (program_costs.csv), year-5 cost "
    "held flat thereafter"
    + (", plus treated adults' continued diet costs: persistence × the RIA's full-implementation food cost "
       "per school-age child for the provisions in the scenario, for every adult aged 19 to 18 + t, so the "
       "cost of keeping the healthier diet persists with its benefits." if config.COUNT_HOUSEHOLD_DIET_COSTS
       else "."))
SHORT = {config.SUGAR: "added-sugars limits", config.WHOLE_GRAIN: "whole grains",
         config.JUICE: "juice to fruit", config.FRIED: "fried food replacement",
         config.BREAKFAST: "breakfast meat/meat alternate", config.ALL: "all provisions"}
MEASURE_LBL = {"deaths": "Deaths", "ylls": "YLLs", "ylds": "YLDs", "dalys": "DALYs"}


def money(v: float) -> str:
    return f"${v / 1e6:,.1f}M" if v >= 1e7 else f"${v:,.0f}"


# ── Data assembly ───────────────────────────────────────────────────────────
def burden_ci(cra: pd.DataFrame, mc: pd.DataFrame | None) -> pd.DataFrame:
    cols = [f"{m}_averted" for m in adult_cra.MEASURES]
    c = pd.concat([cra[["scenario", "outcome"] + cols],
                   cra.groupby("scenario", as_index=False)[cols].sum().assign(outcome="Total")])
    long = c.melt(id_vars=["scenario", "outcome"], var_name="measure", value_name="central")
    long["measure"] = long["measure"].str.replace("_averted", "", regex=False)
    if mc is None:
        return long.assign(lo=np.nan, hi=np.nan)
    d = pd.concat([mc[["sim_id", "scenario", "outcome"] + cols],
                   mc.groupby(["sim_id", "scenario"], as_index=False)[cols].sum().assign(outcome="Total")])
    q = d.groupby(["scenario", "outcome"])[cols].quantile([0.025, 0.975]).unstack()
    rows = []
    for m in adult_cra.MEASURES:
        part = q[f"{m}_averted"].rename(columns={0.025: "lo", 0.975: "hi"}).reset_index()
        rows.append(part.assign(measure=m))
    return long.merge(pd.concat(rows), on=["scenario", "outcome", "measure"], how="left")


def pv_ci_table(cra, mc, coverage, wv, growth, scen_list, rates, years) -> pd.DataFrame:
    """Cumulative PV by scenario x track x rate x year with MC interval."""
    traj = val.trajectory(cra, coverage, wv, rates, growth)
    rows = []
    for s in scen_list:
        for r in rates:
            paths = val.mc_paths(mc, s, coverage, wv, r, growth) if mc is not None else None
            for track in val.ALL_TRACKS:
                t = traj[(traj["scenario"] == s) & (traj["track"] == track)
                         & np.isclose(traj["discount_rate"], r)].set_index("year")
                for y in years:
                    lo = hi = np.nan
                    if paths is not None:
                        lo, hi = np.quantile(paths[track][:, y], [0.025, 0.975])
                    rows.append(dict(scenario=s, track=track, discount_rate=r, year=y,
                                     pv_usd=t.loc[y, "cum_pv_usd"], lo=lo, hi=hi))
    return pd.DataFrame(rows)


# ── Tables ──────────────────────────────────────────────────────────────────
def t_usual(us: pd.DataFrame) -> Table:
    comps = {"total_added_sugars_g": ("Added sugars (g)", 1), "total_sodium_mg": ("Sodium (mg)", 0),
             "total_wholegrain_g": ("Whole grains (g)", 1), "total_fruit_cupeq": ("Fruit (cup-eq)", 2),
             "total_juice_cupeq": ("Juice (cup-eq)", 2)}
    grp = {"elementary": "Elementary (ages 5–10)", "middle": "Middle (11–13)",
           "high": "High (14–18)", "Overall": "All school-aged children"}
    us = us[us["component"].isin(comps)].copy()
    us["cell"] = [ci(r["mean"], r["p10"], r["p90"], comps[r["component"]][1]) for _, r in us.iterrows()]
    w = us.pivot_table(index="subgroup", columns="component", values="cell", aggfunc="first")
    w = w.reindex([g for g in grp if g in w.index])
    data = pd.DataFrame({"Grade group": [grp[g] for g in w.index],
                         **{comps[c][0]: w[c].to_numpy() if c in w else "—" for c in comps}})
    return Table("Table 1", "Table 1. Usual daily intakes of US school-aged children, NHANES 2015–2023",
                 data, spanners=[("Usual intake per day, mean (10th–90th percentile)", 1, 5)],
                 notes=["Usual intake estimated with the NCI method (MIXTRAN/DISTRIB; R package nciusual "
                        "≥ 0.5.0): Box-Cox mixed models fitted by survey-weighted maximum likelihood "
                        "(day-1 dietary weight) with age, sex, race/ethnicity, recall sequence and weekend "
                        "covariates. Added sugars and sodium use the amount-only model; whole grains, fruit "
                        "and juice the correlated two-part model. Descriptive only: the risk assessment "
                        "uses survey-weighted mean dietary changes."])


def t_scenarios() -> Table:
    rows = [
        (config.SUGAR, "Added-sugars limits", "Grain items in reimbursable meals ≤ 10 g added sugars each; "
         "competitive school foods ≤ 5 g each; weekly limits of < 8% of breakfast and < 5% of lunch "
         "calories from added sugars. Flavored milk and yogurt are not reformulated, but their sugars count "
         "toward the weekly limits."),
        (config.WHOLE_GRAIN, "100% whole grains", "Refined grain in reimbursable-meal grain items replaced by whole grain."),
        (config.JUICE, "Juice to whole fruit", "100% juice served at school replaced by an equal cup-equivalent of "
         "whole fruit."),
        (config.FRIED, "Fried food replacement", "Fried school foods replaced by baked, roasted or grilled "
         "equivalents (curated paired analogs; absorbed-oil fallback otherwise)."),
        (config.BREAKFAST, "Breakfast meat/meat alternate", "1 oz-eq meat/meat alternate added to school breakfast "
         "(SNMCS mix: yogurt, cheese, egg, sausage), displacing half a serving each of juice and toaster "
         "pastry."),
        (config.ALL, "All provisions", " + ".join(config.COMPONENTS) + " together."),
    ]
    data = pd.DataFrame(rows, columns=["Scenario", "Policy", "Definition"])
    return Table("Table 2", "Table 2. Policy scenarios", data, first_col_width=10,
                 col_widths={1: 26, 2: 80},
                 notes=[f"Sensitivity variant of {config.SUGAR} (and {config.ALL}): the weekly limits applied to pooled, "
                        "survey-weighted meal totals within each grade × sex × race/ethnicity "
                        "stratum rather than to each child's observed meals (Table 11)."])


def t_diet(means: pd.DataFrame) -> Table:
    cols = [("mean_delta_added_sugars_gd", "Added sugars (g)", -1),
            ("mean_delta_wholegrain_gd", "Whole grains (g)", 1),
            ("mean_delta_fruit_cupeq_d", "Whole fruit (cup-eq)", 1),
            ("mean_delta_juice_cupeq_d", "100% juice (cup-eq)", -1),
            ("mean_delta_satfat_gd", "Saturated fat (g)", -1),
            ("mean_delta_fried_servings_d", "Fried servings", -1),
            ("mean_delta_procmeat_gd", "Processed meat (g)", 1),
            ("mean_delta_yogurt_gd", "Yogurt (g)", 1)]
    data = pd.DataFrame({"Scenario": [LBL[s] for s in SC]})
    fmts = {}
    for c, name, sign in cols:
        m = scenarios.population_mean(means, c)
        data[name] = [sign * m.get(s, 0.0) for s in SC]
        fmts[name] = "0.000;-0.000;0.000" if "cup" in name or "servings" in name else NUM2
    return Table("Table 3", "Table 3. Change in daily intake per child under each scenario", data,
                 formats=fmts, spanners=[("Change per child per day (negative = reduction)", 1, 8)],
                 notes=["Survey-weighted (NHANES day-1 dietary weight) mean over all recall days, school "
                        "and non-school, collapsed across grade × sex × race/ethnicity strata by "
                        "child population; after plate-waste adjustment. Scenario "
                        f"{config.ALL}'s juice change excludes the juice displaced by {config.BREAKFAST}, "
                        f"which {config.JUICE} has already removed, and the displaced pastry is credited only "
                        f"with the sugar left after {config.SUGAR}'s 10 g grain cap. In {config.ALL}, the "
                        f"added-sugars change shown includes "
                        f"{scenarios.population_mean(means, 'mean_delta_as_grain_overlap_gd').get(config.ALL, 0):.2f} g/d "
                        f"cut from grain items that {config.WHOLE_GRAIN} also converts to whole grain; the adult "
                        "risk assessment counts that part under whole grains only (methods §3.7)."])


def t_sugar_rule(detail: pd.DataFrame) -> Table:
    d = detail.set_index("variant")
    rows = [
        ("Removed by: grain item cap (10 g)", "grain_cap", NUM2),
        ("Removed by: competitive food cap (5 g)", "compet_cap", NUM2),
        ("Removed by: breakfast weekly limit (< 8% kcal)", "bk_limit", NUM2),
        ("Removed by: lunch weekly limit (< 5% kcal)", "ln_limit", NUM2),
    ]
    data = pd.DataFrame({"Component": [r[0] for r in rows],
                         "Child-level (base case)": [d.loc["child-level", r[1]] for r in rows],
                         "Pooled (sensitivity)": [d.loc["pooled", r[1]] for r in rows]})
    tot = pd.DataFrame({"Component": ["Total added sugars removed (g/child/day)"],
                        "Child-level (base case)": [data["Child-level (base case)"].sum()],
                        "Pooled (sensitivity)": [data["Pooled (sensitivity)"].sum()]})
    data = pd.concat([data, tot], ignore_index=True)
    data["_b"] = [False] * 4 + [True]
    c = d.loc["child-level"]
    return Table("Table 4", f"Table 4. Scenario {config.SUGAR}: added sugars removed by each part of the rule", data,
                 formats={"Child-level (base case)": NUM2, "Pooled (sensitivity)": NUM2}, bold_col="_b",
                 col_widths={1: 20, 2: 20}, first_col_width=46,
                 notes=[f"Grams of added sugars per child per day, population mean over all recall days, "
                        f"after plate-waste adjustment. Observed school breakfasts averaged "
                        f"{100 * c['breakfast_mean_pct_kcal']:.1f}% of calories from added sugars "
                        f"({100 * c['breakfast_share_over_limit']:.0f}% of children's breakfasts above the 8% "
                        f"limit, n = {int(c['breakfast_n_children'])}); school lunches averaged "
                        f"{100 * c['lunch_mean_pct_kcal']:.1f}% ({100 * c['lunch_share_over_limit']:.0f}% "
                        f"above 5%, n = {int(c['lunch_n_children'])}).",
                        "The weekly limit is applied to each child's observed school breakfasts (lunches) "
                        "pooled over their one or two recall days (base case), or to survey-weighted totals "
                        "within each stratum (pooled). Excess sugars are removed proportionally from items "
                        "other than milk and yogurt, whose sugars count toward the limit but are not cut."])


def t_burden(bt: pd.DataFrame) -> Table:
    rows = []
    for s in SC:
        for o in config.OUTCOMES + ["Total"]:
            r = {"_g": LBL[s], "Cause": "All causes" if o == "Total" else OUT[o], "_b": o == "Total"}
            for m in ["deaths", "ylls", "ylds", "dalys"]:
                x = bt[(bt["scenario"] == s) & (bt["outcome"] == o) & (bt["measure"] == m)].iloc[0]
                r[MEASURE_LBL[m]] = ci(x["central"], x["lo"], x["hi"])
            rows.append(r)
    data = pd.DataFrame(rows)[["_g", "Cause", "Deaths", "YLLs", "YLDs", "DALYs", "_b"]]
    return Table("Table 5", "Table 5. Annual deaths and disease burden averted at steady state", data,
                 group_col="_g", bold_col="_b", spanners=[("Averted per year, central (95% UI)", 1, 4)],
                 headers=["Cause", "Deaths", "Years of life lost (YLL)", "Years lived with disability (YLD)",
                          "DALYs (YLL + YLD)"],
                 col_widths={1: 22, 2: 24, 3: 24, 4: 24}, first_col_width=30,
                 notes=["UI = 95% uncertainty interval from 1,000 Monte Carlo draws of the adult "
                        "diet–disease relative risks (persistence, intakes and plate waste held at base "
                        "values; see Table 11). The all-cause interval is taken from each draw's total. "
                        "Deaths: CDC WONDER 2018–2019 and 2022–2024; YLL/YLD/DALY: GBD 2023. The same "
                        "potential impact fraction scales every measure. Negative values are net excess burden. "
                        + PERS])


def t_econ(es: pd.DataFrame, wv) -> Table:
    es = es.set_index("scenario").loc[SC]
    data = pd.DataFrame({
        "Scenario": [LBL[s] for s in SC],
        "Direct medical": es["savings_direct_B"].to_numpy(),
        "Total incl. productivity": es["savings_total_B"].to_numpy()})
    for r in config.PRESENTED_RATES:
        k = f"{round(100 * r)}pct"
        for track, name in (("mortality", "Mortality"), ("morbidity", "Morbidity"), ("total", "Total")):
            data[f"{name} {RATE_TXT[r]}"] = es[f"pv_{track}_{k}_B"].to_numpy()
    fm = {c: NUM1 for c in data.columns[1:]}
    return Table("Table 6", "Table 6. Healthcare savings and present value of welfare benefits", data,
                 formats=fm,
                 headers=["Scenario", "Direct medical", "Total incl. productivity",
                          "Mortality", "Morbidity", "Total", "Mortality", "Morbidity", "Total"],
                 spanners=[("Annual healthcare savings ($B)", 1, 2), ("PV at 3% ($B)", 3, 5),
                           ("PV at 7% ($B)", 6, 8)],
                 col_widths={i: 11 for i in range(1, 9)},
                 notes=[f"Billions of {DOLLARS}; {VALUES_NOTE} Mortality = YLLs averted × VSLY ("
                        f"{money(val.value(wv, 'VSLY', .03))} at 3%, {money(val.value(wv, 'VSLY', .07))} at 7%); "
                        "morbidity = YLDs averted × VQALY ("
                        f"{money(val.value(wv, 'VQALY', .03))} at 3%, {money(val.value(wv, 'VQALY', .07))} at 7%); "
                        "total = mortality + morbidity (each year of the DALY is valued once, so the two add). "
                        "HHS 2026 ASPE values, discount-matched and grown 1.117%/yr in real terms. Present "
                        "values over 75 years with the burden-weighted cohort ramp (benefits start ~7 years "
                        "after implementation and build over decades). Healthcare savings are a separate "
                        "steady-state annual flow and are not added to the welfare benefit. " + PERS])


def t_pv_time(pv: pd.DataFrame, years) -> Table:
    rows = []
    for s in SC:
        for track in val.ALL_TRACKS:
            for r in config.PRESENTED_RATES:
                g = pv[(pv["scenario"] == s) & (pv["track"] == track) & np.isclose(pv["discount_rate"], r)]
                rec = {"_g": LBL[s], "Benefit @ rate": f"{val.TRACKS[track]['short'] if track in val.TRACKS else 'Total'} @ {RATE_TXT[r]}",
                       "_b": track == "total"}
                for y in years:
                    x = g[g["year"] == y].iloc[0]
                    rec[f"Year {y}" if y != max(years) else f"Year {y} (full)"] = \
                        ci(x["pv_usd"], x["lo"], x["hi"], digits=1, scale=1e9)
                rows.append(rec)
    data = pd.DataFrame(rows)
    data = data[["_g"] + [c for c in data.columns if c not in ("_g", "_b")] + ["_b"]]
    return Table("Table 7", "Table 7. Cumulative present value of welfare benefits over time ($B)", data,
                 group_col="_g", bold_col="_b", first_col_width=22,
                 col_widths={i: 17 for i in range(1, 10)},
                 notes=[f"Billions of {DOLLARS}, cumulative discounted benefit realised by the end of each "
                        "year; central (95% Monte Carlo interval jointly sampling relative risks and the "
                        "per-year value). Year 5 is zero by construction: benefits begin only when the oldest "
                        "treated students reach the adult-burden floor of age 25. " + PERS])


def t_cba(cs: pd.DataFrame, costs: pd.DataFrame) -> Table:
    rows = []
    for track in val.ALL_TRACKS:
        for r in config.PRESENTED_RATES:
            x = cs[(cs["track"] == track) & np.isclose(cs["discount_rate"], r)].iloc[0]
            rows.append({
                "_g": val.TRACK_LABELS[track], "Discount rate": RATE_TXT[r],
                "PV costs ($B)": x["pv_costs_usd"] / 1e9,
                "PV benefits ($B)": ci(x["pv_benefits_usd"], x["pv_benefits_lo"], x["pv_benefits_hi"], 1, 1e9),
                "NPV ($B)": ci(x["npv_usd"], x["npv_lo"], x["npv_hi"], 1, 1e9),
                "Benefit-cost ratio": ci(x["bcr"], x["bcr_lo"], x["bcr_hi"], 2),
                "P(BCR > 1)": x["prob_bcr_gt_1"],
                "Break-even year": ci(x["breakeven_yr"], x["breakeven_lo"], x["breakeven_hi"], 1),
                "_b": track == "total"})
    data = pd.DataFrame(rows)
    return Table("Table 8", f"Table 8. Benefit–cost analysis, Scenario {config.FOCAL_SCENARIO} (all provisions)",
                 data, group_col="_g", bold_col="_b", formats={"PV costs ($B)": NUM1, "P(BCR > 1)": NUM2},
                 first_col_width=16, col_widths={1: 11, 2: 18, 3: 18, 4: 18, 5: 10, 6: 16},
                 notes=[f"Present values over 75 years, billions of {DOLLARS}; central (95% Monte Carlo "
                        "interval from 1,000 draws pairing relative-risk draws with HHS value draws). "
                        "The total (mortality + morbidity) is the full welfare benefit; the mortality and "
                        "morbidity rows show each component against the full program cost, so each is a "
                        "partial benefit measure (mortality alone is the conservative bound).",
                        COSTS_NOTE + f" Central cost estimate; year-5 program cost "
                        f"${costs['real_usd'].iloc[-1] / 1e9:,.2f}B. Table 8b shows program costs only and "
                        "Table 8c the low and high cost estimates. Break-even year = first year cumulative "
                        "discounted benefits reach cumulative discounted costs."])


def t_cba_cost_range(rng: pd.DataFrame) -> Table:
    rows = []
    for r in config.PRESENTED_RATES:
        for cs in config.COST_SCENARIOS:
            x = rng[(rng["track"] == "total") & (rng["cost_scenario"] == cs) & np.isclose(rng["discount_rate"], r)]
            if x.empty:
                continue
            x = x.iloc[0]
            rows.append({
                "_g": RATE_TXT[r], "Cost estimate": cs.capitalize(),
                "PV costs ($B)": x["pv_costs_usd"] / 1e9,
                "PV benefits ($B)": ci(x["pv_benefits_usd"], x["pv_benefits_lo"], x["pv_benefits_hi"], 1, 1e9),
                "NPV ($B)": ci(x["npv_usd"], x["npv_lo"], x["npv_hi"], 1, 1e9),
                "Benefit-cost ratio": ci(x["bcr"], x["bcr_lo"], x["bcr_hi"], 2),
                "P(BCR > 1)": x["prob_bcr_gt_1"],
                "Break-even year": ci(x["breakeven_yr"], x["breakeven_lo"], x["breakeven_hi"], 1),
                "_b": cs == "central"})
    return Table("Table 8c", f"Table 8c. Benefit–cost results under the low, central and high cost estimates, "
                 f"Scenario {config.FOCAL_SCENARIO}", pd.DataFrame(rows), group_col="_g", bold_col="_b",
                 formats={"PV costs ($B)": NUM1, "P(BCR > 1)": NUM2},
                 first_col_width=12, col_widths={1: 11, 2: 18, 3: 18, 4: 18, 5: 10, 6: 16},
                 notes=["Total (mortality + morbidity) benefits, present values over 75 years, billions of "
                        f"{DOLLARS}; benefit intervals are 95% Monte Carlo intervals. Cost estimates are the RIA "
                        "low, central and high incremental cost streams for FY 2027–2031, with the year-5 cost "
                        "held flat thereafter."])


def t_cba_program_only(cs: pd.DataFrame) -> Table:
    rows = []
    for track in val.ALL_TRACKS:
        for r in config.PRESENTED_RATES:
            x = cs[(cs["track"] == track) & np.isclose(cs["discount_rate"], r)].iloc[0]
            rows.append({"_g": val.TRACK_LABELS[track], "Discount rate": RATE_TXT[r],
                         "PV program costs ($B)": x["pv_program_costs_usd"] / 1e9,
                         "PV adult diet costs ($B)": x["pv_household_usd"] / 1e9,
                         "NPV, program costs only ($B)": x["npv_program_only_usd"] / 1e9,
                         "BCR, program costs only": x["bcr_program_only"],
                         "Break-even year, program costs only": ci(x["breakeven_program_only_yr"],
                                                                   x["breakeven_program_only_lo"],
                                                                   x["breakeven_program_only_hi"], 1)})
    data = pd.DataFrame(rows)
    return Table("Table 8b", "Table 8b. Benefit–cost results counting school program costs only "
                 "(excluding adults' continued diet costs)",
                 data, group_col="_g", first_col_width=16,
                 formats={"PV program costs ($B)": NUM1, "PV adult diet costs ($B)": NUM1,
                          "NPV, program costs only ($B)": NUM1, "BCR, program costs only": NUM2},
                 notes=[f"Billions of {DOLLARS}, central cost estimate. Adult diet costs: persistence × the "
                        "RIA's full-implementation food cost per school-age child for the scenario's provisions, "
                        "for treated adults for life (school purchase prices). Table 8 counts them as a cost; "
                        "this table omits them."])


def t_cba_years(by_year: pd.DataFrame) -> Table:
    rows = []
    for r in config.PRESENTED_RATES:
        for y in config.CBA_HORIZON_YEARS:
            g = by_year[np.isclose(by_year["discount_rate"], r) & (by_year["year"] == y)].set_index("track")
            rec = {"_g": f"{RATE_TXT[r]} discount rate", "Year": str(y),
                   "PV costs ($B)": g.loc["total", "pv_costs_usd"] / 1e9}
            for track in val.ALL_TRACKS:
                rec[f"{track}"] = ci(g.loc[track, "pv_benefits_usd"], g.loc[track, "pv_benefits_lo"],
                                     g.loc[track, "pv_benefits_hi"], 1, 1e9)
            x = g.loc["total"]
            rec["NPV, total ($B)"] = ci(x["npv_usd"], x["npv_lo"], x["npv_hi"], 1, 1e9)
            rec["BCR, total"] = ci(x["bcr"], x["bcr_lo"], x["bcr_hi"], 2)
            rows.append(rec)
    data = pd.DataFrame(rows)
    return Table("Table 9", f"Table 9. Cumulative costs and benefits by horizon, Scenario {config.FOCAL_SCENARIO}",
                 data, group_col="_g", formats={"PV costs ($B)": NUM1}, first_col_width=8,
                 headers=["Year", "PV costs ($B)", "Mortality benefit ($B)", "Morbidity benefit ($B)",
                          "Total benefit ($B)", "NPV, total ($B)", "BCR, total"],
                 col_widths={1: 10, 2: 18, 3: 18, 4: 18, 5: 18, 6: 16},
                 notes=[f"Cumulative present value at the end of each year, billions of {DOLLARS}; central "
                        "(95% Monte Carlo interval). Costs start in year 1; benefits start after the ~7-year "
                        "onset lag, so early years are all cost by construction. Every year is in "
                        "table9_cba_by_year.csv."])


def t_child(ch: pd.DataFrame) -> Table:
    ch = ch.set_index("scenario").loc[SC]
    data = pd.DataFrame({
        "Scenario": [LBL[s] for s in SC],
        "Children (millions)": ch["n_children_wt"].to_numpy() / 1e6,
        "BMI, mean (95% UI)": [f"{a:.2f} ({b:.2f}–{c:.2f})" for a, b, c in
                               zip(ch["delta_BMI"], ch["delta_BMI_lo"], ch["delta_BMI_hi"])],
        "BMI, % of baseline": ch["pct_baseline_bmi"].to_numpy(),
        "SBP, mean (95% UI)": [f"{a:.2f} ({b:.2f}–{c:.2f})" for a, b, c in
                               zip(ch["delta_SBP"], ch["delta_SBP_lo"], ch["delta_SBP_hi"])],
        "SBP, % of baseline": ch["pct_baseline_sbp"].to_numpy()})
    return Table("Table 10", "Table 10. Concurrent childhood benefits: BMI and systolic blood pressure", data,
                 formats={"Children (millions)": NUM1, "BMI, % of baseline": NUM2, "SBP, % of baseline": NUM2},
                 headers=["Scenario", "Children (millions)", "Mean (95% UI)", "% of baseline",
                          "Mean (95% UI)", "% of baseline"],
                 spanners=[("BMI reduction (kg/m²)", 2, 3), ("SBP reduction (mmHg)", 4, 5)],
                 col_widths={1: 11, 2: 22, 3: 10, 4: 22, 5: 10},
                 notes=["Positive = reduction. Added sugars → BMI 0.05 kg/m² per g/d; sodium → "
                        "SBP 0.8 mmHg per 1,000 mg/d (no scenario changes sodium). Reported but not monetised "
                        "and not included in any benefit total: the adult risk assessment prices the same "
                        "dietary change directly, so adding these would count it twice."])


def t_one_way(ow: pd.DataFrame) -> Table:
    s = config.FOCAL_SCENARIO
    g = ow[ow["scenario"] == s]
    base = g.iloc[0]
    rows = [{"Assumption": "Base case", "Deaths averted / yr": base["deaths_averted_base"],
             "DALYs averted / yr": base["dalys_averted_base"], "Change in deaths (%)": 0.0, "_b": True}]
    for _, x in g.iterrows():
        if x["arm"] == "persistence" and np.isclose(x["value"], config.PERSISTENCE_BASE):
            continue
        rows.append({"Assumption": x["label"], "Deaths averted / yr": x["deaths_averted"],
                     "DALYs averted / yr": x["dalys_averted"],
                     "Change in deaths (%)": 100 * (x["deaths_averted"] / x["deaths_averted_base"] - 1),
                     "_b": False})
    data = pd.DataFrame(rows)
    return Table("Table 11", f"Table 11. One-way sensitivity analyses, Scenario {s}", data, bold_col="_b",
                 formats={"Deaths averted / yr": NUM0, "DALYs averted / yr": NUM0, "Change in deaths (%)": NUM1},
                 first_col_width=38, col_widths={1: 14, 2: 14, 3: 14},
                 notes=["Point-estimate relative risks; one assumption changed at a time. Conservative "
                        "whole-grain RRs: each at the least-protective end of its 95% CI, stroke set to the "
                        "null. Juice null: juice removal credited with no T2D benefit (the previous base "
                        "case). Sugar + whole grain counted independently: grain items made both lower in sugar "
                        "and whole grain are credited through both pathways (the base case credits that overlap "
                        "to whole grains only). Pooled weekly sugar limit: see Table 4. Fried fallback: every fried item "
                        "valued by the absorbed-oil formula. No plate waste: the full change in consumption "
                        "is credited (the base case scales it by the SNMCS share of food not wasted). "
                        "Nonlinear whole-grain dose-response: coronary heart disease and stroke use the Aune "
                        "et al. (2016) nonlinear curves over adults' usual whole-grain intake (Table 14)."])


def t_persistence(sw: pd.DataFrame) -> Table:
    s = config.FOCAL_SCENARIO
    levels = [0.05, 0.10, 0.15, 0.20, 0.25, 0.30, 0.35]
    rows = []
    for p in levels:
        rec = {"Persistence": f"{p:.0%}"}
        for r in config.PRESENTED_RATES:
            x = sw[(sw["scenario"] == s) & (sw["track"] == "total") & np.isclose(sw["persistence"], p)
                   & np.isclose(sw["discount_rate"], r)].iloc[0]
            rec[f"Break-even {RATE_TXT[r]}"] = ci(x["breakeven_yr"], x["breakeven_lo"], x["breakeven_hi"], 1)
            rec[f"BCR {RATE_TXT[r]}"] = ci(x["bcr"], x["bcr_lo"], x["bcr_hi"], 2)
        rec["_b"] = np.isclose(p, config.PERSISTENCE_BASE)
        rows.append(rec)
    data = pd.DataFrame(rows)
    return Table("Table 12", f"Table 12. Break-even year and benefit–cost ratio by persistence, Scenario {s}",
                 data, bold_col="_b", first_col_width=13,
                 headers=["Persistence", "Break-even year", "BCR", "Break-even year", "BCR"],
                 spanners=[("3% discount rate", 1, 2), ("7% discount rate", 3, 4)],
                 col_widths={1: 18, 2: 18, 3: 18, 4: 18},
                 notes=["Total welfare benefit (mortality + morbidity). Persistence = share of the childhood "
                        "dietary change carried into adulthood (base case 25%, bold). Intervals: 95% range "
                        "over 10,000 draws of the per-year value from the HHS low/central/high band "
                        "(relative risks at point estimates). Every level from 1% to 35%, every scenario and "
                        "track: table12_persistence_sweep.csv."])


def t_wg_nonlinear(nl: pd.DataFrame) -> Table:
    rows = []
    for s in (config.WHOLE_GRAIN, config.FOCAL_SCENARIO):
        for dr, label in (("linear", "Linear (base case)"), ("nonlinear", "Nonlinear (CHD, stroke)")):
            g = nl[(nl["scenario"] == s) & (nl["dose_response"] == dr) & (nl["track"] == "total")]
            rec = {"_g": LBL[s], "Dose-response": label,
                   "Deaths averted / yr": g["deaths_averted"].iloc[0],
                   "DALYs averted / yr": g["dalys_averted"].iloc[0]}
            for r in config.PRESENTED_RATES:
                x = g[np.isclose(g["discount_rate"], r)].iloc[0]
                rec[f"PV benefits {RATE_TXT[r]} ($B)"] = ci(x["pv_benefits_usd"], x["pv_benefits_lo"],
                                                            x["pv_benefits_hi"], 1, 1e9)
                rec[f"BCR {RATE_TXT[r]}"] = ci(x["bcr"], x["bcr_lo"], x["bcr_hi"], 2)
            rec["_b"] = dr == "linear"
            rows.append(rec)
    data = pd.DataFrame(rows)
    return Table("Table 14", "Table 14. Whole-grain dose-response sensitivity: linear vs nonlinear relative risks",
                 data, group_col="_g", bold_col="_b",
                 formats={"Deaths averted / yr": NUM0, "DALYs averted / yr": NUM0},
                 first_col_width=24, col_widths={1: 12, 2: 12, 3: 18, 4: 14, 5: 18, 6: 14},
                 notes=["Nonlinear: coronary heart disease and stroke use the Aune et al. (2016) nonlinear "
                        "dose-response (Appendix 1 Table S13; g/day of whole-grain food), averaged over adults' "
                        "NCI usual whole-grain intake by sex × race/ethnicity (NHANES 2015–2023): "
                        "PIF = 1 − E[RR(X + Δ)] / E[RR(X)]. Colorectal cancer (no evidence of nonlinearity, "
                        "Aune 2011) and type 2 diabetes stay linear. Linear: the base case, PIF = 1 − RR^Δ.",
                        PERS + " Total welfare benefit (mortality + morbidity); central program costs plus "
                        "adults' continued diet costs, as in Table 8. Intervals: 95% range over 10,000 draws of "
                        "the per-year value from the HHS band (relative risks at point estimates)."])


def t_rr() -> Table:
    names = {"as": "Added sugars", "sodium": "Sodium", "wg": "Whole grains", "fruit": "Whole fruit",
             "juice": "100% fruit juice", "satfat": "Saturated fat", "fried": "Fried food",
             "yogurt": "Yogurt", "pm": "Processed meat"}
    rows = []
    for pw, outs in rr.RR_BASE.items():
        for o, x in outs.items():
            rows.append({"_g": names[pw], "Outcome": OUT[o], "RR (95% CI)": f"{x.rr:.2f} ({x.lower:.2f}–{x.upper:.2f})",
                         "Unit": x.unit, "Source": x.source})
    data = pd.DataFrame(rows)
    return Table("Table 13", "Table 13. Adult relative risks used in the model", data, group_col="_g",
                 first_col_width=26, col_widths={1: 20, 2: 34, 3: 60},
                 notes=["Relative risk per unit increase in the exposure; applied as mean-shift potential "
                        "impact fractions, PIF = 1 − RR^Δ. Juice → type 2 diabetes is in the "
                        "base case. See docs/methods.md §6 for derivations."])


# ── Figures ─────────────────────────────────────────────────────────────────
def fig_diet(means, notes):
    comps = [("mean_delta_added_sugars_gd", "Added sugars (g/d)", -1),
             ("mean_delta_wholegrain_gd", "Whole grains (g/d)", 1),
             ("mean_delta_fruit_cupeq_d", "Whole fruit (cup-eq/d)", 1),
             ("mean_delta_juice_cupeq_d", "100% juice (cup-eq/d)", -1),
             ("mean_delta_satfat_gd", "Saturated fat (g/d)", -1),
             ("mean_delta_procmeat_gd", "Processed meat (g/d)", 1)]
    good_if_up = {"Whole grains (g/d)", "Whole fruit (cup-eq/d)"}
    fig, axes = F.new(5.6, 3, 2)
    for ax, (c, name, sign) in zip(axes.ravel(), comps):
        m = scenarios.population_mean(means, c)
        v = np.array([sign * m.get(s, 0.0) for s in SC])
        if name == "Processed meat (g/d)":
            good = v <= 0
        elif name in good_if_up:
            good = v >= 0
        else:
            good = v <= 0
        ax.bar(SC, v, color=np.where(good, F.BENEFIT_COLOR, F.HARM_COLOR), width=0.65)
        ax.axhline(0, color="#4d4d4d", lw=0.6)
        ax.set_title(name, loc="left", fontsize=9, fontweight="bold")
        ax.grid(axis="x", visible=False)
    fig.supylabel("Change per child per day", fontsize=10)
    fig.tight_layout()
    F.save(fig, "fig01_dietary_changes")
    notes["Figure 1 (fig01_dietary_changes)"] = (
        "Change in daily intake per child under each scenario ("
        + ", ".join(f"{s} {SHORT[s]}" for s in SC)
        + "). Population-"
        "weighted mean over all recall days, NHANES 2015–2023, after plate-waste adjustment. Green = "
        "change in the health-beneficial direction; orange = adverse.")


def fig_deaths_forest(bt, notes):
    fig, axes = F.new(6.2, 3, 2, sharex=False)
    for ax, s in zip(axes.ravel(), SC):
        d = bt[(bt["scenario"] == s) & (bt["measure"] == "deaths") & (bt["outcome"] != "Total")]
        d = d.set_index("outcome").reindex(config.OUTCOMES[::-1])
        y = np.arange(len(d))
        cols = [F.OUTCOME_COLORS[OUT[o]] for o in d.index]
        for yi, (c, lo, hi, col) in enumerate(zip(d["central"], d["lo"], d["hi"], cols)):
            if np.isfinite(lo):
                ax.errorbar([c], [yi], xerr=[[c - lo], [hi - c]], fmt="none", ecolor=col,
                            elinewidth=1.2, capsize=2)
        ax.scatter(d["central"], y, c=cols, marker="D", s=18, zorder=3)
        ax.axvline(0, color="#7f7f7f", lw=0.6)
        ax.set_yticks(y, [OUT[o] for o in d.index], fontsize=8)
        ax.set_title(LBL[s], loc="left", fontsize=9, fontweight="bold")
        ax.xaxis.set_major_formatter(mtick.FuncFormatter(F.comma))
        ax.grid(axis="y", visible=False)
    fig.supxlabel("Deaths averted per year", fontsize=10)
    fig.tight_layout()
    F.save(fig, "fig02_deaths_by_cause")
    notes["Figure 2 (fig02_deaths_by_cause)"] = (
        "Annual deaths averted at steady state, by scenario and cause. Diamonds = central estimates; bars = "
        "95% uncertainty intervals from 1,000 Monte Carlo draws of the diet–disease relative risks. "
        "Negative values are net excess deaths. Horizontal scales differ by panel; compare scenarios "
        "with Table 5 or Figure 6.")


def fig_time(traj, pv, notes):
    s = config.FOCAL_SCENARIO
    fig, axes = F.new(3.4, 1, 2, sharey=True)
    for ax, r in zip(axes, config.PRESENTED_RATES):
        for track in val.ALL_TRACKS:
            t = traj[(traj["scenario"] == s) & (traj["track"] == track) & np.isclose(traj["discount_rate"], r)]
            ax.plot(t["year"], t["cum_pv_usd"], color=F.TRACK_COLORS[track],
                    lw=1.8 if track == "total" else 1.2, label=val.TRACK_LABELS[track])
        b = pv[(pv["scenario"] == s) & (pv["track"] == "total") & np.isclose(pv["discount_rate"], r)]
        ax.fill_between(b["year"], b["lo"], b["hi"], color="#000000", alpha=0.12, lw=0,
                        label="95% interval (total)")
        ax.set_title(f"{RATE_TXT[r]} discount rate", loc="left", fontsize=9, fontweight="bold")
        ax.set_xlabel("Years after implementation")
        ax.yaxis.set_major_formatter(mtick.FuncFormatter(F.billions))
    axes[0].set_ylabel("Cumulative present value")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.12))
    fig.tight_layout()
    F.save(fig, "fig03_benefits_over_time")
    notes["Figure 3 (fig03_benefits_over_time)"] = (
        f"Cumulative present value of welfare benefits for Scenario {s} (all provisions), by component: "
        "mortality (YLLs averted × VSLY), morbidity (YLDs averted × VQALY) and their total. Shaded "
        "band = 95% Monte Carlo interval of the total (relative risks and per-year value). Benefits phase in "
        "with the burden-weighted cohort ramp; HHS 2026 values, discount-matched, grown 1.117%/yr in real "
        f"terms. Billions of {DOLLARS}. {PERS}")


def fig_value_split(es, notes):
    es = es.set_index("scenario").loc[SC]
    fig, axes = F.new(3.2, 1, 2, sharey=False)
    for ax, r in zip(axes, config.PRESENTED_RATES):
        k = f"{round(100 * r)}pct"
        m = es[f"pv_mortality_{k}_B"].to_numpy() * 1e9
        d = es[f"pv_morbidity_{k}_B"].to_numpy() * 1e9
        x = np.arange(len(SC))
        ax.bar(x, m, color=F.TRACK_COLORS["mortality"], width=0.65, label=val.TRACK_LABELS["mortality"])
        ax.bar(x, d, bottom=np.where(d >= 0, np.maximum(m, 0), 0), color=F.TRACK_COLORS["morbidity"],
               width=0.65, label=val.TRACK_LABELS["morbidity"])
        ax.axhline(0, color="#4d4d4d", lw=0.6)
        ax.set_xticks(x, SC)
        ax.set_title(f"{RATE_TXT[r]} discount rate", loc="left", fontsize=9, fontweight="bold")
        ax.yaxis.set_major_formatter(mtick.FuncFormatter(F.billions))
        ax.grid(axis="x", visible=False)
        for xi, (mi, di) in enumerate(zip(m, d)):
            tot = mi + di
            ax.text(xi, max(mi, 0) + max(di, 0), f"{100 * di / tot:.0f}%" if tot else "",
                    ha="center", va="bottom", fontsize=7, color="#404040")
    axes[0].set_ylabel("Present value, 75 years")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=2, bbox_to_anchor=(0.5, -0.1))
    fig.text(0.99, 0.99, "Bar labels: morbidity share of the total", ha="right", va="top", fontsize=7.5,
             color="#404040")
    fig.tight_layout()
    F.save(fig, "fig04_mortality_morbidity_split")
    notes["Figure 4 (fig04_mortality_morbidity_split)"] = (
        "Present value of welfare benefits over 75 years by scenario, split into mortality (YLLs averted "
        "× VSLY) and morbidity (YLDs averted × VQALY); labels give the morbidity share of the total. "
        f"Central estimates, billions of {DOLLARS}. " + PERS)


def fig_heatmap(bt, notes):
    d = bt[(bt["measure"] == "deaths") & (bt["outcome"] != "Total")]
    m = d.pivot(index="outcome", columns="scenario", values="central").reindex(index=config.OUTCOMES,
                                                                              columns=SC)
    lim = np.nanmax(np.abs(m.to_numpy()))
    fig, ax = F.new(2.8)
    from matplotlib.colors import LinearSegmentedColormap
    cmap = LinearSegmentedColormap.from_list("usda_diverging", F.P.DIVERGING)
    im = ax.imshow(m.to_numpy(), cmap=cmap, vmin=-lim, vmax=lim, aspect="auto")
    ax.set_xticks(range(len(SC)), SC)
    ax.set_yticks(range(len(config.OUTCOMES)), [OUT[o] for o in config.OUTCOMES])
    ax.grid(False)
    for i in range(m.shape[0]):
        for j in range(m.shape[1]):
            v = m.iat[i, j]
            ax.text(j, i, f"{v:,.0f}", ha="center", va="center", fontsize=8,
                    color="white" if abs(v) > 0.55 * lim else "#262626")
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    cb.set_label("Deaths averted per year", fontsize=8)
    ax.set_xlabel("Scenario")
    for sp in ax.spines.values():
        sp.set_visible(False)
    fig.tight_layout()
    F.save(fig, "fig05_deaths_heatmap")
    notes["Figure 5 (fig05_deaths_heatmap)"] = (
        "Annual deaths averted at steady state by scenario (columns) and cause (rows); central estimates. "
        "Blue cells are deaths averted; orange cells are net excess deaths.")


def fig_stacked(bt, measure, name, height, notes, note):
    d = bt[(bt["measure"] == measure)]
    tot = d[d["outcome"] == "Total"].set_index("scenario").reindex(SC)
    fig, ax = F.new(height)
    x = np.arange(len(SC))
    pos = np.zeros(len(SC))
    neg = np.zeros(len(SC))
    for o in config.OUTCOMES:
        v = d[d["outcome"] == o].set_index("scenario").reindex(SC)["central"].fillna(0).to_numpy()
        base = np.where(v >= 0, pos, neg)
        ax.bar(x, v, bottom=base, color=F.OUTCOME_COLORS[OUT[o]], width=0.62, label=OUT[o])
        pos += np.where(v >= 0, v, 0)
        neg += np.where(v < 0, v, 0)
    ax.errorbar(x, tot["central"], yerr=[tot["central"] - tot["lo"], tot["hi"] - tot["central"]],
                fmt="none", ecolor="#404040", capsize=3, lw=0.8)
    for xi, (c, hi) in enumerate(zip(tot["central"], tot["hi"])):
        ax.text(xi, max(hi, pos[xi]) * 1.02, f"{c:,.0f}", ha="center", va="bottom", fontsize=8)
    ax.axhline(0, color="#4d4d4d", lw=0.6)
    ax.set_xticks(x, [textwrap.fill(LBL[s], 16) for s in SC], fontsize=7.5)
    ax.set_ylabel(f"{MEASURE_LBL[measure]} averted per year")
    ax.yaxis.set_major_formatter(mtick.FuncFormatter(F.comma))
    ax.grid(axis="x", visible=False)
    ax.margins(y=0.12)
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.22), ncol=3)
    fig.tight_layout()
    F.save(fig, name)
    notes[f"Figure {name[3:5].lstrip('0')} ({name})"] = note


def fig_tornado(ow, notes):
    s = config.FOCAL_SCENARIO
    g = ow[ow["scenario"] == s]
    base = float(g["deaths_averted_base"].iloc[0])
    arms = []
    pers = g[g["arm"] == "persistence"]
    arms.append(("Persistence (15%–35%)", pers["deaths_averted"].min(), pers["deaths_averted"].max()))
    for _, x in g[g["arm"] != "persistence"].iterrows():
        arms.append((x["label"], min(base, x["deaths_averted"]), max(base, x["deaths_averted"])))
    arms.sort(key=lambda a: a[2] - a[1])
    fig, ax = F.new(2.9)
    for i, (name, lo, hi) in enumerate(arms):
        ax.barh(i, hi - lo, left=lo, color=F.SINGLE, height=0.55)
        ax.text(lo, i, f"{lo:,.0f} ", ha="right", va="center", fontsize=8)
        ax.text(hi, i, f" {hi:,.0f}", ha="left", va="center", fontsize=8)
    ax.axvline(base, color="#262626", lw=0.8)
    ax.set_yticks(range(len(arms)), [a[0] for a in arms], fontsize=8)
    ax.set_xlabel("Deaths averted per year (all causes)")
    ax.xaxis.set_major_formatter(mtick.FuncFormatter(F.comma))
    lo_all = min(a[1] for a in arms)
    hi_all = max(a[2] for a in arms)
    pad = 0.18 * (hi_all - lo_all)
    ax.set_xlim(lo_all - pad, hi_all + pad)
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    F.save(fig, "fig08_tornado")
    notes["Figure 8 (fig08_tornado)"] = (
        f"One-way sensitivity of annual deaths averted (all causes), Scenario {s}. Dashed line = base case "
        f"({base:,.0f}). Each bar spans the result when one assumption is changed (Table 11).")


def fig_coverage(cov, notes):
    fig, ax = F.new(3.2)
    for o in config.OUTCOMES:
        c = cov[cov["outcome"] == o]
        ax.plot(c["year"], c["coverage"], color=F.OUTCOME_COLORS[OUT[o]], lw=1.4, label=OUT[o])
    ax.yaxis.set_major_formatter(mtick.PercentFormatter(1.0))
    ax.set_ylim(0, 1)
    ax.set_xlabel("Years after implementation")
    ax.set_ylabel("Share of steady-state benefit")
    ax.legend(loc="upper left", ncol=1)
    fig.tight_layout()
    F.save(fig, "fig09_coverage_ramp")
    notes["Figure 9 (fig09_coverage_ramp)"] = (
        "Burden-weighted cohort coverage: share of each disease's burden reached by treated cohorts by year "
        "after implementation (cumulative share of deaths at ages ≤ 18 + t; CDC WONDER deaths, "
        "2018–2019 and 2022–2024).")


def fig_cba(streams, band, cs, notes):
    s = config.FOCAL_SCENARIO
    H = config.CBA_FIG_HORIZON
    fig, axes = F.new(3.4, 1, 2, sharey=True)
    for ax, r in zip(axes, config.PRESENTED_RATES):
        st = streams[np.isclose(streams["discount_rate"], r) & (streams["year"] <= H)]
        b = band[np.isclose(band["discount_rate"], r) & (band["track"] == "total") & (band["year"] <= H)]
        ax.fill_between(b["year"], b["lo"], b["hi"], color=F.BENEFIT_COLOR, alpha=0.2, lw=0,
                        label="95% interval (total)")
        ax.plot(st["year"], st["cum_pv_benefit_total_usd"], color=F.BENEFIT_COLOR, lw=1.8,
                label="Total benefit")
        ax.plot(st["year"], st["cum_pv_benefit_mortality_usd"], color=F.TRACK_COLORS["mortality"], lw=1,
                ls=":", label="Mortality benefit")
        ax.plot(st["year"], st["cum_pv_cost_usd"], color=F.COST_COLOR, lw=1.4, ls="--",
                label=COST_LABEL)
        x = cs[(cs["track"] == "total") & np.isclose(cs["discount_rate"], r)].iloc[0]
        be = x["breakeven_yr"]
        if np.isfinite(be) and be <= H:
            ax.axvline(be, color="#595959", ls=":", lw=0.8)
            ax.annotate(f"break-even yr {be:.1f}", (be, 0.97), xycoords=("data", "axes fraction"),
                        xytext=(-3, 0), textcoords="offset points", rotation=90, ha="right",
                        va="top", fontsize=7)
        else:
            ax.text(0.02, 0.97, "no break-even in window" if not np.isfinite(be)
                    else f"break-even yr {be:.1f} (beyond window)", transform=ax.transAxes,
                    fontsize=7, va="top")
        ax.set_title(f"{RATE_TXT[r]} discount rate", loc="left", fontsize=9, fontweight="bold")
        ax.set_xlabel("Program year")
        ax.yaxis.set_major_formatter(mtick.FuncFormatter(F.billions))
    axes[0].set_ylabel("Cumulative present value")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=4, bbox_to_anchor=(0.5, -0.1))
    fig.tight_layout()
    F.save(fig, "fig10_cba_breakeven")
    notes["Figure 10 (fig10_cba_breakeven)"] = (
        f"Cumulative present value of benefits and costs, Scenario {s}, first {H} years. Total "
        "benefit = mortality + morbidity; dotted blue = mortality component alone; dashed gray = costs. Shaded band = 95% Monte "
        "Carlo interval of the total. Vertical dotted line = central break-even year. " + COSTS_NOTE)

    fig, axes = F.new(3.4, 1, 2, sharey=True)
    for ax, r in zip(axes, config.PRESENTED_RATES):
        st = streams[np.isclose(streams["discount_rate"], r) & (streams["year"] <= H)]
        ax.bar(st["year"], st["benefit_pv_annual_mortality_usd"], color=F.TRACK_COLORS["mortality"],
               width=0.8, label="Mortality benefit")
        ax.bar(st["year"], st["benefit_pv_annual_morbidity_usd"], bottom=st["benefit_pv_annual_mortality_usd"],
               color=F.TRACK_COLORS["morbidity"], width=0.8, label="Morbidity benefit")
        ax.bar(st["year"], -st["cost_pv_annual_usd"], color=F.COST_COLOR, width=0.8, label=COST_LABEL)
        ax.axhline(0, color="#4d4d4d", lw=0.6)
        ax.set_title(f"{RATE_TXT[r]} discount rate", loc="left", fontsize=9, fontweight="bold")
        ax.set_xlabel("Program year")
        ax.yaxis.set_major_formatter(mtick.FuncFormatter(F.billions))
        ax.grid(axis="x", visible=False)
    axes[0].set_ylabel("Annual discounted value")
    h, l = axes[0].get_legend_handles_labels()
    fig.legend(h, l, loc="lower center", ncol=3, bbox_to_anchor=(0.5, -0.1))
    fig.tight_layout()
    F.save(fig, "fig11_cba_annual_flows")
    notes["Figure 11 (fig11_cba_annual_flows)"] = (
        f"Annual discounted benefits (above the axis; mortality and morbidity stacked) and program costs "
        f"(below), Scenario {s}, first {H} years. Central estimates.")


def fig_persistence(sw, notes):
    s = config.FOCAL_SCENARIO
    fig, ax = F.new(3.2)
    for r in config.PRESENTED_RATES:
        d = sw[(sw["scenario"] == s) & (sw["track"] == "total") & np.isclose(sw["discount_rate"], r)] \
            .sort_values("persistence")
        ax.fill_between(d["persistence"], d["breakeven_lo"], d["breakeven_hi"], color=F.RATE_COLORS[r],
                        alpha=0.2, lw=0)
        ax.plot(d["persistence"], d["breakeven_yr"], color=F.RATE_COLORS[r], lw=1.5,
                label=f"{RATE_TXT[r]} discount rate")
    ax.axvline(config.PERSISTENCE_BASE, color="#7f7f7f", lw=0.8)
    ax.text(config.PERSISTENCE_BASE, 0.98, f" Base case ({config.PERSISTENCE_BASE:.0%})",
            transform=ax.get_xaxis_transform(), ha="left", va="top", fontsize=8, color="#404040")
    ax.xaxis.set_major_formatter(mtick.PercentFormatter(1.0, decimals=0))
    ax.set_xlabel("Persistence of the childhood dietary change into adulthood")
    ax.set_ylabel("Break-even year")
    ax.legend()
    fig.tight_layout()
    F.save(fig, "fig12_persistence_breakeven")
    notes["Figure 12 (fig12_persistence_breakeven)"] = (
        f"Break-even year for Scenario {s} (total welfare benefit) by persistence of the childhood dietary "
        "change. Bands: 95% range over 10,000 draws of the per-year value (HHS band; relative risks at point "
        "estimates). Lines end where there is no break-even within 75 years. Vertical line = base case (25%).")


def t_values(wv: pd.DataFrame, costs: pd.DataFrame | None) -> Table:
    """Welfare values applied (HHS) and the RIA program costs used."""
    rows = []
    for metric, label in (("VSLY", "Value per statistical life-year (VSLY)"),
                          ("VQALY", "Value per quality-adjusted life-year (VQALY)")):
        for r in sorted(wv["discount_rate"].unique()):
            g = wv[(wv["metric"] == metric) & np.isclose(wv["discount_rate"], r)].set_index("level")
            rows.append({"_g": label, "Item": f"Discount rate {RATE_TXT.get(r, f'{r:.0%}')}",
                         "Published (2025 $)": g.loc["central", "source_value_usd"],
                         "Applied, low": g.loc["low", "value_usd"], "Applied, central": g.loc["central", "value_usd"],
                         "Applied, high": g.loc["high", "value_usd"]})
    if costs is not None:
        for _, c in costs.iterrows():
            rows.append({"_g": f"RIA program cost (millions of {DOLLARS})", "Item": f"Program year {int(c['year'])}",
                         "Published (2025 $)": np.nan, "Applied, low": c["real_low_usd"] / 1e6,
                         "Applied, central": c["real_central_usd"] / 1e6, "Applied, high": c["real_high_usd"] / 1e6})
    data = pd.DataFrame(rows)
    return Table("Table 15", "Table 15. Welfare values and program costs used in the benefit–cost analysis", data,
                 group_col="_g", formats={c: NUM0 for c in data.columns if c not in ("_g", "Item")},
                 first_col_width=26, col_widths={1: 14, 2: 14, 3: 14, 4: 14},
                 notes=[VALUES_NOTE + " Values per life-year grow with real earnings after the HHS base year; "
                        "0% values are the published VSL divided by undiscounted life expectancy (or QALYs) at age 40.",
                        COSTS_NOTE + " Year-5 cost is held flat after year 5."])


def t_coverage(cov: pd.DataFrame) -> Table:
    """Cohort coverage behind Figure 9."""
    years = [10, 20, 30, 40, 50, 60, 70, 75]
    wide = cov.pivot(index="outcome", columns="year", values="coverage").reindex(config.OUTCOMES)
    data = pd.DataFrame({"Outcome": [OUT[o] for o in wide.index],
                         **{f"Year {y}": wide[y].to_numpy() for y in years if y in wide.columns}})
    return Table("Table 16", "Table 16. Share of each outcome's steady-state benefit reached by treated cohorts, "
                 "by year after implementation", data,
                 formats={c: PCT1 for c in data.columns if c != "Outcome"}, first_col_width=26,
                 notes=["Cumulative share of the outcome's deaths at ages up to 18 + t (CDC WONDER deaths), which "
                        "scales the steady-state benefit in year t. The same values are drawn in Figure 9."])


# ── Main ────────────────────────────────────────────────────────────────────
def main() -> None:
    params = val.econ_params()
    growth = val.get_param(params, "welfare_value_real_growth")
    means = config.load("mean_changes_by_stratum")
    cra = config.load("cra_summary")
    es = config.load("economic_summary")
    wv = config.load("welfare_values")
    traj = config.load("welfare_trajectory")
    cov = config.load("burden_age_coverage")
    mc = config.load("mc_raw_results", required=False)
    ow = config.load("one_way_sensitivity", required=False)
    child = config.load("childhood_mc_summary", required=False)
    detail = config.load("added_sugars_rule_detail")
    cs = config.load("cba_summary", required=False)
    by_year = config.load("cba_by_year", required=False)
    streams = config.load("cba_streams", required=False)
    band = config.load("cba_band", required=False)
    costs = config.load("cba_costs", required=False)
    sw = config.load("persistence_sweep", required=False)
    usual_csv = config.PROCESSED_DIR / "usual_intake_summary.csv"

    bt = burden_ci(cra, mc)
    years = [5, 10, 15, 20, 25, 50, 75]
    pv = pv_ci_table(cra, mc, cov, wv, growth, SC, list(config.PRESENTED_RATES), list(range(76)))

    tables = []
    if config.r_output_current("usual_intake_summary.csv"):
        tables.append(t_usual(pd.read_csv(usual_csv)))
    else:
        log.info("Table 1 skipped: no usual_intake_summary.csv computed from the current inputs (R step not run)")
    tables += [t_scenarios(), t_diet(means), t_sugar_rule(detail), t_burden(bt), t_econ(es, wv),
               t_pv_time(pv[pv["year"].isin(years)], years)]
    if cs is not None:
        tables += [t_cba(cs, costs), t_cba_program_only(cs), t_cba_years(by_year)]
        rng = config.load("cba_cost_range", required=False)
        if rng is not None:
            tables.append(t_cba_cost_range(rng))
    if child is not None:
        tables.append(t_child(child))
    if ow is not None:
        tables.append(t_one_way(ow))
    if sw is not None:
        tables.append(t_persistence(sw))
    tables.append(t_rr())
    nl = config.load("wholegrain_nonlinear_cba", required=False)
    if nl is not None:
        tables.append(t_wg_nonlinear(nl))
    else:
        log.info("Table 14 skipped: wholegrain_nonlinear_cba not found (adult usual-intake R step not run)")
    tables.append(t_values(wv, costs))
    tables.append(t_coverage(cov))
    path = excel.write_workbook(tables, config.TABLE_DIR / "tables.xlsx")
    log.info("Wrote %s (%d tables)", path, len(tables))

    pv.to_csv(config.TABLE_DIR / "table7_pv_by_year.csv", index=False)
    bt.to_csv(config.TABLE_DIR / "table5_burden_averted.csv", index=False)
    es.to_csv(config.TABLE_DIR / "table6_economic_summary.csv", index=False)
    if by_year is not None:
        by_year.to_csv(config.TABLE_DIR / "table9_cba_by_year.csv", index=False)
    if sw is not None:
        sw.to_csv(config.TABLE_DIR / "table12_persistence_sweep.csv", index=False)

    notes: dict[str, str] = {}
    fig_diet(means, notes)
    fig_deaths_forest(bt, notes)
    fig_time(traj, pv, notes)
    fig_value_split(es, notes)
    fig_heatmap(bt, notes)
    fig_stacked(bt, "deaths", "fig06_deaths_stacked", 3.8, notes,
                "Annual deaths averted at steady state by scenario, stacked by cause. Labels give each "
                "scenario's net total; error bars = 95% uncertainty interval of the total.")
    fig_stacked(bt, "dalys", "fig07_dalys_stacked", 3.8, notes,
                "Annual DALYs averted at steady state by scenario, stacked by cause. The single provisions "
                f"({', '.join(config.COMPONENTS)}) do not sum exactly to {config.ALL} because potential "
                f"impact fractions combine multiplicatively and {config.ALL}'s saturated-fat pathway nets "
                f"{config.FRIED}'s reduction against {config.BREAKFAST}'s increase; overlaps between "
                f"provisions (juice, pastry sugar, grain items made both lower in sugar and whole "
                f"grain) are counted once in {config.ALL} but in full in each provision alone.")
    if ow is not None:
        fig_tornado(ow, notes)
    fig_coverage(cov, notes)
    if streams is not None:
        fig_cba(streams, band, cs, notes)
    if sw is not None:
        fig_persistence(sw, notes)
    F.write_notes(dict(sorted(notes.items(), key=lambda kv: int(kv[0].split()[1]))), "Figures")
    from .. import word
    docx = word.write_word(tables, word.figures_from_notes(notes, config.FIG_DIR), config.TABLE_DIR / "tables_and_figures.docx")
    log.info("Wrote %s", docx)
    log.info("Wrote %d figures to %s", len(notes), config.FIG_DIR)


if __name__ == "__main__":
    from ..log import setup
    setup()
    main()
