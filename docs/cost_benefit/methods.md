# Methods

This document describes what the model computes and why. The [user guide](user_guide.md)
covers running it, and the [data dictionary](data_dictionary.md) lists every file. Section
numbers in code comments refer to this document.

## Contents

1. [Overview](#1-overview)
2. [Data](#2-data)
3. [Policy scenarios](#3-policy-scenarios)
4. [From food records to dietary change](#4-from-food-records-to-dietary-change)
5. [Childhood effects](#5-childhood-effects)
6. [Adult comparative risk assessment](#6-adult-comparative-risk-assessment)
7. [Valuation: mortality and morbidity](#7-valuation-mortality-and-morbidity)
8. [Benefit–cost analysis](#8-benefitcost-analysis)
9. [Uncertainty and sensitivity](#9-uncertainty-and-sensitivity)
10. [Limitations](#10-limitations)
11. [References](#11-references)

---

## 1. Overview

The model estimates the long-run health and economic effects of strengthening US school
meal nutrition standards. It extends the comparative risk assessment (CRA) of Wang et al.
(2023) and runs in two stages.

1. **Dietary change.** For each child in NHANES 2015–2023, foods obtained at school are
   modified according to each policy scenario. The resulting change in daily intake
   (added sugars, whole grains, fruit, juice, saturated fat, fried foods, processed meat,
   yogurt) is averaged, with survey weights, within strata of grade group × sex ×
   race/ethnicity.
2. **Health and economic effect.** A fixed share of each childhood dietary change
   (the *persistence* factor, base case 25%) is assumed to carry into adult diet. Adult
   intake changes are converted to potential impact fractions (PIFs) through
   diet–disease relative risks and applied to current US deaths, years of life lost
   (YLLs) and years lived with disability (YLDs). Averted YLLs are valued at the Value of
   a Statistical Life Year (VSLY) and averted YLDs at the Value of a Quality-Adjusted
   Life Year (VQALY). Benefits are phased in as treated cohorts age, discounted, and
   compared with the incremental program cost.

"Impact" throughout is relative to the program under current standards. Every result
assumes full compliance.

## 2. Data

### 2.1 NHANES dietary recalls

The pipeline uses three standard two-year NHANES cycles: 2015–2016 (I), 2017–2018 (J)
and 2021–2023 (L). The individual-foods files (DR1IFF, DR2IFF) supply each food's
gram weight, energy, sodium, fat, saturated fat, food source (DRxFS), eating occasion
(DRx_030Z) and day of week. These are merged with demographics (DEMO), body measures
(BMX) and blood pressure. Cycle L replaced the auscultatory BPX table with the
oscillometric BPXO table, and its variables are renamed to match. Files are downloaded
from CDC as SAS transport files and cached in `data/raw/nhanes/`.

Only recalls meeting the minimum reliability criteria (DRxDRSTZ = 1) are kept. Children
are ages 5–18, in three grade groups: elementary 5–10, middle 11–13 and high 14–18.
Adults (25+) are used only for mean energy intake (2,051 kcal/day), which converts
saturated fat from grams to percent of energy.

Race/ethnicity is recoded from RIDRETH3 into the five groups used by the burden data:
non-Hispanic White, non-Hispanic Black, Hispanic (Mexican American or other Hispanic),
non-Hispanic Asian, and Other (including multiracial).

**Weights.** Each cycle's day-1 dietary weight (WTDRD1) is divided by the number of
pooled cycles (3), per NHANES analytic guidance.

### 2.2 Food Patterns Equivalents Database (FPED)

The FPED per-100 g databases from USDA ARS give each food code's cup-equivalents of fruit
and juice, ounce-equivalents of whole and refined grain, cup-equivalents of milk and
yogurt, and teaspoon-equivalents of added sugars. Cycle I uses FPED 2015–2016. Cycles J
and L both use FPED 2017–March 2020, because FPED for 2021–2023 has not been released.
Food amounts are density × grams eaten / 100, with 1 tsp-eq added sugars = 4.2 g and
1 oz-eq grain = 28.35 g.

### 2.3 Disease burden

| Measure | Source | Resolution |
|---|---|---|
| Deaths | CDC WONDER Underlying Cause of Death, Single Race (D158); 2018, 2019, 2022, 2023, 2024 averaged (2020–2021, the pandemic peak, skipped) | outcome × sex × race/ethnicity × 10-year age band, ages 25+ |
| YLLs, YLDs, DALYs | GBD 2023 Results Tool, United States, number | outcome × sex × 5-year age |

Outcomes and ICD-10 codes: coronary heart disease (I20–I25), stroke (I60–I69), type 2
diabetes (E11), colorectal cancer (C18–C20), and obesity-related cancers (esophagus C15,
stomach C16, pancreas C25, breast C50, uterus C54, ovary C56, prostate C61, kidney C64).
WONDER suppresses cells with fewer than 10 deaths; these are imputed as 5. The imputed
share of each stratum is recorded; the largest is 2.0% (type 2 diabetes, men, Other
race), and most strata are well below 0.1%.

GBD does not report US burden by race/ethnicity. Each outcome × sex × 10-year age band ×
measure is therefore split across race/ethnicity in proportion to that band's CDC
deaths, then summed over age (`smcra.data_import.gbd`). Splitting YLDs by deaths is an
approximation, because morbidity need not follow mortality across groups. YLLs + YLDs
equal DALYs in every stratum.

## 3. Policy scenarios

| | Policy | Definition |
|---|---|---|
| **I** | Added-sugars limits | (1) grain items in reimbursable meals ≤ 10 g added sugars each; (2) competitive school foods ≤ 5 g each; (3) weekly limits: added sugars < 8% of breakfast calories and < 5% of lunch calories |
| **II** | 100% whole grains | refined grain in reimbursable-meal grain items replaced by whole grain |
| **III** | Juice to whole fruit | 100% juice served at school replaced by an equal cup-equivalent of whole fruit |
| **IV** | Fried food replacement | fried school foods replaced by baked/roasted/grilled equivalents |
| **V** | Breakfast meat/meat alternate | 1 oz-eq meat/meat alternate added to school breakfast, displacing half a serving each of juice and toaster pastry |
| **VI** | All provisions | I + II + III + IV + V |

### 3.1 School foods, meals and food categories

A food is a **school food** if its source is "Cafeteria in a K-12 school" (DRxFS = 7). A
school food is part of a **reimbursable meal** when it was eaten at breakfast (eating
occasion codes 1, 10) or lunch (2, 12, 17), English and Spanish labels combined. Other
school foods are **competitive** foods. NHANES records where a food came from, not
whether it was part of the reimbursable meal, so an à la carte item bought at lunch is
counted as part of the meal (§10).

Each food is classified from its FPED composition. The rules are checked in order, and
the first that applies wins:

1. **juice**: F_JUICE > 0 and all fruit is juice;
2. **yogurt**: D_YOGURT > 0.20 cup-eq/100 g;
3. **grain**: any whole or refined grain (so pizza and sandwiches are grain items);
4. **milk**: D_MILK > 0.20 cup-eq/100 g and grain < 0.10 oz-eq/100 g;
5. **other**: everything else.

Competitive school foods other than juice are then relabelled **competitive**.

### 3.2 Scenario I: added-sugars limits

The three parts of the rule are applied in order to each child's school foods.

1. **Grain item cap.** A grain item in a reimbursable meal keeps at most 10 g of added
   sugars. The cap applies to the item as eaten (NHANES gram weight).
2. **Competitive food cap.** A competitive school food keeps at most 5 g.
3. **Weekly meal limits.** For each child and meal type, added sugars and energy are
   summed over the child's observed school breakfasts (or lunches), after steps 1–2. The
   limit is *share* × kcal / 4 grams (4 kcal/g), with share = 8% at breakfast and 5% at
   lunch. If added sugars exceed the limit, the excess is removed from every item
   *except milk and yogurt*, in proportion to each item's remaining added sugars. If
   the excess is larger than those items' added sugars, they lose all of their added
   sugars. Flavored milk and yogurt sugars count toward the limit but are never reduced.
   Energy is held at its observed value: the meal's calories are set by separate calorie
   ranges, so removed sugar is assumed to be replaced within the meal.

**Why a child-level weekly limit.** The limit is a weekly average, but NHANES has only
one or two recall days per child, so a child's week of school meals cannot be observed.
The base case treats each child's observed meals, pooled across their recall days, as a
sample of that school's weekly menu. Single days vary more than weekly averages, so this
tends to overstate the excess and therefore the reduction. The **pooled sensitivity**
(scenarios I-pooled and VI-pooled) applies the limit to survey-weighted totals within
each grade × sex × race/ethnicity stratum and cuts every child in an over-limit stratum
proportionally. This tends to understate the reduction where schools differ. The two
bound the effect; in practice they differ by about 3% (Table 4).

Table 4 of the output reports the grams removed by each part of the rule, the mean
share of school breakfast and lunch calories from added sugars, and the share of
children whose observed meals exceed each limit.

### 3.3 Scenario II: 100% whole grains

All refined grain (FPED G_REFINED × grams × 28.35) in reimbursable-meal grain items
becomes whole grain. The whole-grain increase equals the refined grain replaced.

**Vegetables in place of grains (RIA Section 10).** Schools may serve a vegetable instead
of the grain item. On those days there is no grain item to convert, so the whole-grain
increase is multiplied by the share of meals that still serve a grain: 3.5 of 5 lunches
and 4.5 of 5 breakfasts (central values of `s10_grain_days_per_week_nslp` and
`s10_grain_days_per_week_sbp`; `config.GRAIN_DAY_SHARE`). The added-sugars reduction on
converted grain items (the Scenario I/II overlap in §3.7) is scaled the same way. The
vegetables served instead are not credited, because the model has no vegetable pathway,
so this is conservative. The RIA's Section 10 cost offset uses the same days.

### 3.4 Scenario III: juice to whole fruit

Every school juice item (reimbursable or competitive) is removed and replaced by the same
cup-equivalents of whole fruit. Juice removal now carries the type 2 diabetes effect of
Imamura et al. (2015) in the base case (§6.3), and the added fruit carries the fruit
effects.

### 3.5 Scenario IV: fried food replacement

Fried school foods are identified in two layers: curated FNDDS food codes
(`fried_food_codes.csv`), and text patterns in the FNDDS description (fried, nuggets,
tenders, breaded, fries, tots, corn dog and similar). Codes listed as non-fried
exclusions, such as stir-fry, refried beans and French toast, are never flagged by text.

For a fried item with a curated non-fried analog (`fried_nonfried_pairs.csv`), the fat,
saturated fat and energy removed are the per-100 g difference between the two foods ×
grams eaten. Items without an analog use the absorbed-oil fallback: 10 g fat/100 g, 22%
saturated, 9 kcal/g. Each fried item removed also counts as one fried serving, which
drives the fried-food → type 2 diabetes pathway.

### 3.6 Scenario V: breakfast meat/meat alternate

On every child-day with a school breakfast, the model adds a fixed per-breakfast change
built from `mma_breakfast_mix.csv`:

- **added:** 1 oz-eq of meat/meat alternate, split by the share of SNMCS breakfast menus
  offering each item (yogurt 45.3%, cheese 22.8%, egg 14.5%, sausage 17.4%). This adds
  saturated fat (cheese, sausage, egg, yogurt), processed meat (sausage) and yogurt;
- **displaced:** half a serving of toaster pastry (7 g added sugars) and half a serving
  of 100% juice. A breakfast juice serving is taken to be a 4 fl oz carton
  (½ cup-eq), so 0.25 cup-eq of juice is removed. This juice amount is an assumption.
  It now matters because juice carries a base-case health effect.

Plate waste is applied to each component separately. In Scenario VI, V's displaced
juice is not counted, because Scenario III has already removed all school juice.

### 3.7 Scenario VI: all provisions

Scenario VI sums the person-day changes of I, II, III, IV and V. Where two provisions act
on the same food, the gain is counted once:

- **Juice.** V's displaced juice is dropped, because III already removes all school juice
  (§3.6).
- **Pastry sugar.** V's displaced pastry is credited only with the sugar left after I's
  10 g grain cap: half of a capped 10 g pastry, i.e. 5 g, instead of half of an uncapped
  14 g pastry, i.e. 7 g (before plate waste).
- **Grain items made both lower in sugar and whole grain.** I cuts sugar and II converts
  refined grain to whole grain on many of the same items (pizza crust, pancakes, sweet
  rolls, breakfast tarts, muffins). About half of II's whole-grain gain comes from items
  whose sugar I also cuts. The two changes are different nutrients, but the whole-grain
  relative risks were not required to be adjusted for sugar. Micha et al. (2017) grade
  the whole-grain evidence as "based on overall effects of carbohydrate quality,
  including studies of dietary fiber and glycemic load", with "much less evidence for
  benefits of whole grains independent of dietary fiber and glycemic load" (Table 2,
  footnote 24). Part of the whole-grain effect may therefore already reflect the lower
  sugar of whole-grain foods. The sugar cut on those items is therefore counted under
  **whole grains only**: it stays in the reported intake change (Table 3) but is
  excluded from the adult added-sugars → disease pathway
  (`mean_delta_as_grain_overlap_gd`). Sugar cut on other items, such as milk-free
  desserts, competitive foods, and grain items that are already whole grain, still counts
  under added sugars. The childhood BMI effect keeps the full sugar change, because
  whole grains have no BMI pathway there. Counting both pathways instead (the
  "independent" arm, Table 11) raises VI's DALYs averted by about 11%.
- **Saturated fat** is netted: IV's reduction and V's increase combine into one change,
  which drives a single saturated-fat → CHD pathway.

The single provisions therefore do not add up to VI. PIFs combine multiplicatively
(§6.4), and the overlaps above are counted once in VI but in full in each provision
alone.

## 4. From food records to dietary change

### 4.1 Plate waste

Each consumption change is multiplied by (1 − waste fraction) for the food's category.
The fractions come from the School Nutrition and Meal Cost Study (SNMCS SY2014–15,
Vol. 4, Tables 5.1–5.2; `plate_waste.csv`):

| Category | Waste | Basis |
|---|---|---|
| milk | 28.9% | NSLP lunch, milk |
| grain | 22.9% | NSLP lunch, separate grains/breads |
| yogurt | 23.7% | SBP breakfast, yogurt |
| juice | 23.2% | NSLP lunch, 100% juice |
| fruit | 24.5% | NSLP lunch, fresh/canned fruit, tray-weighted |
| other | 19.7% | NSLP lunch, desserts/other |
| competitive | 20% | assumed; SNMCS excluded à la carte trays |
| fried items (IV) | 10% | blend of breaded chicken (8.1%) and fries (12.4%) |

**Caution.** NHANES records food *eaten*, so a change computed from NHANES intake is
already a change in consumption. Scaling it again by (1 − waste) is conservative and
probably double-counts waste. A one-way arm without it (Table 11) shows the size of the effect: about
26% more deaths averted for Scenario VI. To remove it, set `cba_apply_plate_waste` to false in `config/assumptions.csv`.

### 4.2 Stratum means

The person-day changes are averaged over each child's recall days. Their WTDRD1-weighted
mean is then taken within each grade group × sex × race/ethnicity stratum. Every recall
day enters, school or not, so a stratum mean is a population average that includes
non-participants and non-school days. Each stratum also carries its weighted child
population (`pop_wt` = ΣWTDRD1 / 3).

### 4.3 Participation (off by default)

The model assumes every child who eats a school breakfast or lunch in NHANES keeps doing
so. The RIA's participation switch (`participation_nslp`, `participation_sbp` in
`config/assumptions.csv`; default 1) lets participation fall. Children who leave the
program get no dietary change: their diet is assumed to stay at baseline. So, in step 3,
each school lunch item's change is multiplied by NSLP participation and each school
breakfast item's change (and Scenario V's per-breakfast change) by SBP participation.
Competitive foods are not scaled.

- **Values:** the central, full-effect values. Benefits follow the cohort ramp from year 0
  (§7.2), not the RIA's fiscal-year phase-in.
- **Costs follow:** the RIA scales food and labor costs by the same participation and
  adds the reimbursements lost on meals no longer served as a cost (lost revenue). The
  program costs passed to this model include both, and adults' continued diet costs fall
  with the benefits.
- **Programs not modeled:** CACFP, SFSP and SMP participation affect costs only.
- **Stale check:** step 3 records the values it used (`participation_used.parquet`), and
  step 8 warns if the registry has changed since. Rerun from step 3 after changing
  participation.

## 5. Childhood effects

Two concurrent effects are calculated:

- **BMI**: 0.05 kg/m² per g/day of added sugars (95% CI 0.02–0.08), as operationalized
  by Wang et al. (2023) from Te Morenga et al. (2013);
- **systolic blood pressure**: 0.8 mmHg per 1,000 mg/day of sodium (0.4–1.3; Leyvraz
  et al. 2018).

No scenario changes sodium, so the SBP effect is zero. Intervals come from 1,000 draws of
each coefficient. These effects are **reported but never monetised or added to any
benefit total**. The adult CRA prices the same dietary change directly, so adding a
childhood valuation would count it twice.

## 6. Adult comparative risk assessment

### 6.1 Persistence

Each stratum's childhood change is multiplied by the persistence factor (base 25%) to
give a sustained adult change. Wang et al. (2023) used 35%, derived from childhood-to-adult
dietary tracking correlations (Craigie et al. 2011; Rosettie et al. 2018). That
correlation is reused here as a sustained-change proportion, and this reuse has not been
independently validated. Results scale almost linearly with persistence, which is why
the model varies it one way (15%, 25%, 35%) and sweeps it from 1% to 35% (Table 12).

### 6.2 Potential impact fractions

For an adult exposure change Δ, expressed in the units of the relative risk, the
mean-shift PIF is

  PIF = 1 − RR^Δ,

with Δ negative for a reduction. Exposure conversions:

| Pathway | Δ (unit of the RR) |
|---|---|
| added sugars | −g/day × p / 10 |
| whole grains | g/day × p / 30 |
| whole fruit | cup-eq/day × p × 120 g / 100 |
| 100% juice | −cup-eq/day × p × 248 g / 100 |
| saturated fat | −g/day × p × 9 kcal/g / adult kcal × 100 (percent of energy) |
| fried food | −servings/day × p × 7 (per week) |
| yogurt | g/day × p / 50 |
| processed meat | g/day × p / 50 |

Here p is the persistence factor. A harmful change gives a negative PIF, which means
excess burden.

### 6.3 Relative risks

| Exposure | Outcome | RR (95% CI) | Per | Source |
|---|---|---|---|---|
| Added sugars | CHD | 1.060 (1.039–1.083) | 10 g/d | Wang 2023 Suppl. Table S5, age-specific per g/d, DALY-weighted |
| | stroke | 1.036 (1.000–1.066) | | Wang 2023 S5, ischemic stroke |
| | type 2 diabetes | 1.078 (1.057–1.105) | | Wang 2023 S5 |
| | obesity-related cancers | 1.003 (1.001–1.006) | | Wang 2023 S5, BMI-mediated |
| Sodium | stroke | 1.051 (1.017–1.081) | 1,000 mg/d | Wang 2023 S5 (Miller 2022), DALY-weighted |
| Whole grains | CHD | 0.932 (0.909–0.955) | 30 g/d | Aune 2016, 0.81 (0.75–0.87) per 90 g/d |
| | stroke | 0.958 (0.909–1.010) | | Aune 2016, 0.88 (0.75–1.03) per 90 g/d (non-significant) |
| | type 2 diabetes | 0.926 (0.894–0.957) | | Micha 2017 Table 3, 0.88 (0.83–0.93) per 50 g/d (from Aune 2013) |
| | colorectal cancer | 0.940 (0.921–0.962) | | Aune 2011, 0.83 (0.78–0.89) per 90 g/d |
| Whole fruit | CHD | 0.949 (0.927–0.970) | 100 g/d | Aune 2017, 0.90/200 g, √-converted |
| | stroke | 0.906 (0.860–0.949) | | Aune 2017, 0.82/200 g |
| | type 2 diabetes | 0.934 (0.886–0.991) | | Li 2014, 0.93 (0.88–0.99) per 106 g serving |
| **100% juice** | **type 2 diabetes** | **1.028 (1.004–1.054)** | **100 g/d** | **Imamura 2015, 1.07 per 248 g serving, adiposity-adjusted** |
| Saturated fat | CHD | 1.028 (1.006–1.054) | 1% energy | Jakobsen 2009, 0.87 per 5% SFA→PUFA, inverted |
| Fried food | type 2 diabetes | 1.076 (1.060–1.093) | serving/week | Cahill 2014 Table 2 (4–6 vs <1/wk 1.39), log-linear over 4.5 servings; total effect |
| Yogurt | type 2 diabetes | 0.910 (0.890–0.936) | 50 g/d | Gijsbers 2016, 0.86 at 80 g/d vs 0 (nonlinear) |
| Processed meat | colorectal cancer | 1.18 (1.10–1.28) | 50 g/d | Chan 2011; IARC (Bouvard 2015) |
| | type 2 diabetes | 1.19 (1.11–1.27) | | Micha 2010 |

The table is generated from `config/relative_risks.csv`, which is the source of truth, and also
appears as output Table 13. The registry records each exposure unit, point estimate,
confidence interval and cited evidence.

**Double counting.** Processed meat carries colorectal cancer and type 2 diabetes only.
All added saturated fat, from cheese and sausage alike, carries the CHD effect through
the single saturated-fat pathway. For fried food, CHD runs through saturated fat and
type 2 diabetes through frequency.

### 6.4 Joint PIF, strata and burden

Pathways acting on the same outcome are combined multiplicatively:
1 − PIF_joint = ∏(1 − PIF_k). Every grade group maps to the same adult population, so
the adult PIF for each sex × race/ethnicity stratum is the child-population-weighted
mean of its three grade-group PIFs. Burden averted is then

  averted = PIF_joint × observed burden

for deaths, YLLs, YLDs and DALYs in each outcome × sex × race/ethnicity stratum. Applying
the same PIF to YLDs as to YLLs assumes the relative risks act on incidence as well as
mortality. Most of the source RRs are incidence-or-death composites. These are
**annual, steady-state** effects: the effect once every adult has been exposed.

## 7. Valuation: mortality and morbidity

### 7.1 Two components that add up

| Component | Burden | Value per year (HHS 2026, published in 2025 USD; converted to October 2026 dollars with CPI-U, ×1.0478) |
|---|---|---|
| **Mortality** | YLLs averted | VSLY: $611,000 at 3%, $1,030,000 at 7% |
| **Morbidity** | YLDs averted | VQALY: $726,000 at 3%, $1,205,000 at 7% |
| **Total** | mortality + morbidity | |

A DALY is YLL + YLD, and each part is priced once, so the components sum to the total
without double counting.

**Choice of values.** HHS derives both values by dividing the same VSL ($14.1M central)
by discounted remaining life-years (VSLY) or quality-adjusted life-years (VQALY) at age
40. The VSLY is the regulatory per-life-year value for mortality. The VQALY is the
closer match for a disability-weighted year of morbidity. Values are discount-matched:
each discount rate uses HHS's value computed at that rate. HHS publishes 3% and 7%
values (Table 3). The 0% values are derived here by the same division with undiscounted
year counts (40.7 life-years, 33.6 QALYs) and are used only for undiscounted
comparators. Every run checks the 3%/7% grid against HHS Table 3 and stops on any
mismatch.

**Real value growth.** As HHS directs, the value applied in year t is
value × 1.01117^t: real earnings growth, with an income elasticity of 1. This is a real
rate and is not inflation.

### 7.2 Time profile: the burden-weighted cohort ramp

Steady-state benefits only arrive as treated children age into the adult burden. In
year t, the treated adults are those aged up to 18 + t. Outcome o's realised burden is

  steady-state burden_o × coverage_o(t),

where coverage_o(t) is the share of o's deaths at ages ≤ 18 + t, interpolated linearly
within the CDC age bands (`mortality_by_age.csv`). Onset is year 7, when the oldest
students reach age 25, and most of the benefit arrives decades later (Figure 9). The same
mortality-based curve is applied to YLDs. Morbidity skews somewhat younger than
mortality, so this is mildly conservative.

The present value at year t is

  PV(t) = Σ_o burden_o × value × Σ_{τ≤t} coverage_o(τ) (1+g)^τ / (1+r)^τ,

computed separately for mortality (YLLs, VSLY) and morbidity (YLDs, VQALY) over a
75-year window, with r = 0, 3 or 7%.

### 7.3 Healthcare cost savings

Annual steady-state savings are the burden-weighted mean PIF × annual national disease
costs: AHA for CVD and stroke, ADA 2022 for diabetes, ACS for cancer, with colorectal
and obesity-related cancer shares of 10% and 30% (`config/valuation_parameters.csv`). Savings are
reported separately and **not** added to the welfare benefit. They are an accounting
flow, not a welfare measure. The ACS indirect cancer cost is flagged as unverified in
the parameter file.

## 8. Benefit–cost analysis

**Costs.** Incremental program costs for years 1–5 (FY 2027–2031) come from
`program_costs.csv`, which the RIA cost model writes (`python -m ria`) with low, central
and high columns in constant October 2026 dollars. They are the *added* cost of complying
with the new standards (food, labor, equipment and supplies, administrative burden,
software and industry reformulation), not total program outlays. The central cost
estimate drives Tables 8, 8b and 9 and the figures; Table 8c repeats the total-benefit
results under the low and high cost estimates. The year-5 cost is held flat to year 75.

**Price basis.** Every dollar value is in constant October 2026 dollars, the
repository-wide `analysis_price_basis` in `config/assumptions.csv`. Dollar parameters in
`config/valuation_parameters.csv` record their source `price_basis` and `price_index`, and
`smcra.prices` converts them with levels from `data/reference/price_indexes.csv`:
HHS VSLY/VQALY (2025 USD) with CPI-U All items; direct medical costs with CPI-U Medical
care; indirect (productivity) costs with CPI-U All items; Purchase to Plate food prices
with CPI-U Food at home. A cost file in another constant-dollar basis is converted with
CPI-U; a nominal cost file is rejected.

**Discounting.** OMB Circular A-4 real rates of 3% and 7%. Benefits and costs are in
constant October 2026 dollars, so the analysis is real throughout.

**Outputs.** For Scenario VI (the only scenario whose cost the cost file represents), at
each rate and for mortality, morbidity and total:

- PV costs, PV benefits, NPV and benefit–cost ratio over 75 years;
- **break-even year**: the first year cumulative discounted benefits reach cumulative
  discounted costs, linearly interpolated;
- the same quantities at years 5, 10, 15, 20, 25, 50 and 75, and every year in CSV.

The **total** row is the full welfare benefit. The mortality and morbidity rows each set
one component against the full cost; mortality alone is the conservative bound.

**Adults' continued diet costs.** The benefits assume a share of each child's dietary
change persists into adulthood, and keeping that diet costs money. So the same share of
the child's food-cost change is carried into adulthood as a cost: adult cost in year t =
persistence × annual diet cost per school-age child × adults aged 19 to 18 + t. The
per-child cost is the RIA's full-implementation food cost of the scenario's provisions
(`household_diet_costs.csv`, written by `python -m ria`) divided by children aged 5–18.
Mapping: I → Section 1 (no food cost), II → 11, III → 8, IV → 5, V → 7, VI → all. The
headline results (Tables 8, 8c and 9, the figures and the persistence sweep) count it as a
cost; Table 8b reports program costs only. The cost is at school purchase prices; adults
buying at retail may pay more.

## 9. Uncertainty and sensitivity

**Monte Carlo (Tables 5, 7, 8, 9).** There are 1,000 joint draws of every adult
relative risk, each log-normal on its 95% CI: exp(N(log RR, σ)), with
σ = (log upper − log lower) / 3.92. Each draw gives burden averted by outcome. In the
valuation, draw i is paired with a draw of the per-year value from a triangular
distribution on HHS's low/central/high band at that rate. VSLY and VQALY share one
uniform draw, because both are the same VSL divided by a year count. Because the PV
path is linear in each outcome's burden and in the value, each draw's whole benefit
path, NPV and break-even year are exact. Intervals are the 2.5th–97.5th percentiles
around the point estimate.

Persistence, intakes and plate waste are held at base values in the Monte Carlo. They
are varied in the one-way arms instead.

**One-way arms (Table 11, Figure 8)**, with point RRs and one assumption changed at a
time:

| Arm | Change |
|---|---|
| Persistence | 15%, 35% |
| Conservative whole-grain RRs | least-protective CI end; stroke null |
| Juice null | juice removal has no T2D effect |
| Pooled weekly sugar limit | §3.2 |
| Fried fallback only | absorbed-oil formula for every fried item |
| No plate waste | full consumption change credited (§4.1) |
| Sugar + whole grain counted independently | grain items made both lower in sugar and whole grain credited through both pathways in VI (§3.7) |
| Nonlinear whole-grain dose-response | CHD and stroke use nonlinear curves over adults' usual intake (below) |

**Nonlinear whole-grain dose-response (Tables 11 and 14).** The base case uses
log-linear RRs, for which the mean-shift PIF is exact whatever the intake distribution
(§6.2). Aune et al. (2016) found the whole-grain associations with coronary heart disease
and stroke significantly nonlinear (P < 0.0001), steepest at low intakes, and report the
nonlinear RRs every 15 g/day from 0 to 225–240 g/day with 95% CIs (Appendix 1,
Table S13; g/day of whole-grain food, 30 g = one serving, the same unit as the model).
Those points are in `config/relative_risks_nonlinear.csv`. The sensitivity averages them
over adults' usual whole-grain intake: for each adult sex × race/ethnicity stratum,

  PIF = 1 − E[RR(X + Δ)] / E[RR(X)],

where X is usual intake (percentiles 1–99 from the NCI method, NHANES 2015–2023 adults,
`R/adult_wholegrain_usual.R`), Δ = persistence × the child's mean change in grams, and log
RR is interpolated linearly between curve points and held flat beyond the last. Colorectal
cancer keeps its linear RR (Aune 2011 found no evidence of nonlinearity, P = 0.26), as does
type 2 diabetes (Aune 2013 reports a nonlinear curve, but its values were not available).
Adults' usual intake is low (stratum medians 12–31 g/day), on the steep part of both
curves, so the nonlinear PIFs are larger: about 1.8× for CHD and 2.8× for stroke in
Scenario II. RRs are at point estimates; intervals come from value draws only.

**Persistence sweep (Table 12, Figure 12).** For every persistence level from 1% to 35%,
the CRA and benefit path are recomputed. The break-even year, NPV and BCR are reported
with 95% intervals from 10,000 value draws (RRs at point estimates).

## 10. Limitations

- **Persistence is the dominant and least certain assumption.** It is inherited from
  Wang et al. (2023) and scales results almost linearly (§6.1).
- **The weekly sugar limit cannot be observed directly.** With one or two recall days
  per child, the base case applies the limit to each child's observed meals; the pooled
  variant bounds the other side (§3.2). Calories are held fixed when sugar is removed.
- **School meal identification.** NHANES gives food source and eating occasion, not
  meal-pattern membership, so à la carte foods eaten at lunch are treated as meal
  components.
- **Plate waste** is probably double-counted (§4.1), is applied as national averages
  (SNMCS waste is higher in elementary than in high schools), and makes the estimates
  conservative.
- **Mean-shift PIFs** are exact only for log-linear dose-response; the whole-grain curves
  are nonlinear, which the nonlinear sensitivity (§9, Table 14) addresses for CHD and stroke. **Independence**
  across pathways may overstate combined effects on the same outcome.
- **Burden is held at current levels and age structure**, and its age profile comes
  from mortality. YLDs are split across race/ethnicity by deaths.
- **Juice.** The Imamura RR is adiposity-adjusted and comes from observational cohorts.
  The Scenario V juice displacement amount (0.25 cup-eq per breakfast) is an assumption.
- **Scenario IV** relies on curated FNDDS analogs and text screening rather than a full
  nutrient audit. Saturated fat → CHD rests on a single pooled cohort analysis
  (Jakobsen 2009); more recent trial evidence (Steen et al. 2026) points the same
  direction with low-to-moderate certainty.
- **Scenario V** uses SNMCS menu-offering shares as a proxy for the consumed mix and
  generic nutrient values for the components. Its displaced pastry and juice are
  generic: they are credited on every school breakfast, whether or not that child's
  breakfast contained them (17% of observed school breakfasts include a pastry-type
  item).
- **Overlap between pathways** is handled for the known cases (§3.7). Other dietary
  pathways are combined as independent, for example fried food and saturated fat, or
  juice and fruit.
- **Whole-grain RRs** come from three meta-analyses with high heterogeneity
  (Micha 2017: I² = 82% for diabetes). The stroke effect is not statistically
  significant, and the unit of Micha's 50 g serving is not stated (§6.3).
- **Data vintage.** Cycles J and L use FPED 2017–2020; NHANES 2021–2023 is the first
  post-pandemic cycle. School-food reformulation after 2020 is not captured.
- **Full compliance** is assumed; partial compliance scales every result down.
- **Healthcare savings and welfare benefits are separate measures** and should not be
  summed.

## 11. References

- Aune D, Chan DSM, Lau R, et al. Dietary fibre, whole grains, and risk of colorectal cancer: systematic review and dose-response meta-analysis of prospective studies. *BMJ*. 2011;343:d6617.
- Aune D, et al. Whole grain consumption and risk of cardiovascular disease, cancer, and all cause and cause specific mortality. *BMJ*. 2016;353:i2716.
- Aune D, et al. Fruit and vegetable intake and the risk of cardiovascular disease, total cancer and all-cause mortality. *Int J Epidemiol*. 2017;46(3):1029–1056.
- Bechthold A, et al. Food groups and risk of coronary heart disease, stroke and heart failure. *Crit Rev Food Sci Nutr*. 2019;59(7):1071–1090.
- Bouvard V, et al. Carcinogenicity of consumption of red and processed meat. *Lancet Oncol*. 2015;16(16):1599–1600.
- Cahill LE, et al. Fried food consumption and risk of type 2 diabetes and coronary artery disease. *Am J Clin Nutr*. 2014;100(2):667–675.
- Chan DSM, et al. Red and processed meat and colorectal cancer incidence. *PLoS One*. 2011;6(6):e20456.
- Craigie AM, et al. Tracking of obesity-related behaviours from childhood to adulthood. *Maturitas*. 2011;70(3):266–284.
- Fox MK, et al. *School Nutrition and Meal Cost Study, Final Report Vol. 4*. Mathematica for USDA FNS; 2019.
- Gadiraju TV, et al. Fried food consumption and cardiovascular health. *Nutrients*. 2015;7(10):8424–8430.
- Gijsbers L, et al. Consumption of dairy foods and diabetes incidence. *Am J Clin Nutr*. 2016;103(4):1111–1124.
- HHS ASPE (Kearsley A). *HHS Standard Values for Regulatory Analysis, 2026*. https://aspe.hhs.gov/reports/standard-ria-values
- Imamura F, et al. Consumption of sugar sweetened beverages, artificially sweetened beverages, and fruit juice and incidence of type 2 diabetes. *BMJ*. 2015;351:h3576.
- Jakobsen MU, et al. Major types of dietary fat and risk of coronary heart disease. *Am J Clin Nutr*. 2009;89(5):1425–1432.
- Leyvraz M, et al. Sodium intake and blood pressure in children and adolescents. *Int J Epidemiol*. 2018;47(6):1796–1810.
- Li S, et al. Fruit intake decreases risk of incident type 2 diabetes. *Endocrine*. 2015;48(2):454–460.
- Micha R, et al. Red and processed meat consumption and risk of incident CHD, stroke, and diabetes. *Circulation*. 2010;121(21):2271–2283.
- Micha R, et al. Etiologic effects and optimal intakes of foods and nutrients (NutriCoDE). *PLoS One*. 2017;12(4):e0175149.
- Mozaffarian D, et al. Global sodium consumption and death from cardiovascular causes. *N Engl J Med*. 2014;371(7):624–634.
- Office of Management and Budget. *Circular A-4: Regulatory Analysis*. 2003.
- Rosettie KL, et al. Comparative risk assessment of school food environment policies. *PLoS One*. 2018;13(7):e0200378.
- Steen JP, et al. Effect of interventions aimed at reducing or modifying saturated fat intake. *Ann Intern Med*. 2026;179(2):242–255.
- Te Morenga L, et al. Dietary sugars and body weight. *BMJ*. 2013;346:e7492.
- Wang L, et al. Evaluation of health and economic effects of United States school meal standards consistent with the 2020–2025 Dietary Guidelines for Americans. *Am J Clin Nutr*. 2023;118(3):605–613.
