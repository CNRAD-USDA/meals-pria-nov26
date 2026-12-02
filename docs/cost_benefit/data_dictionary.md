# Data dictionary

Conventions used throughout:

- **Strata**: `grade_group` (elementary 5–10, middle 11–13, high 14–18) × `RIAGENDR`
  (1 male, 2 female) × `race_eth` (NHW, NHB, Hispanic, NHAsian, Other).
- **Scenarios**: I–VI (methods §3). `I-pooled` and `VI-pooled` are the
  pooled-weekly-limit sensitivity variants.
- **Sign of `delta_*` columns**: positive = the beneficial direction, i.e. a reduction in
  added sugars, juice, saturated fat, fat, energy and fried servings, and an increase in
  whole grains and fruit. `delta_procmeat_g` and `delta_yogurt_g` are grams added
  (Scenario V). A negative `delta_satfat_g` is an increase.
- **Tracks**: `mortality` (YLLs × VSLY), `morbidity` (YLDs × VQALY), `total` (their sum).
- Money is in constant October 2026 dollars (the repository-wide `analysis_price_basis`; dollar parameters carry their source `price_basis` and `price_index` and are converted by `smcra.prices`). `_usd` columns are dollars and `_B` columns billions.

## Assumption files (`config/`, shared with the cost model)

| File | Key | Contents |
|---|---|---|
| `assumptions.csv` | id | low/central/high assumptions; cost-benefit rows have section `cost-benefit` (ids `cba_…`) |
| `valuation_parameters.csv` | parameter | `value`, `unit`, `source`, `note`, `price_basis`, `price_index`: HHS VSLY/VQALY by rate and level, cost of illness, horizons |
| `relative_risks.csv` | set × pathway × outcome | `rr`, `lower`, `upper`, `unit`, `source`; sets: base, wg_conservative, juice_null, childhood |

## Parameter files (`data/cost_benefit/parameters/`, committed)

| File | Rows | Columns and meaning | Source / refresh |
|---|---|---|---|
| `mortality_by_stratum.csv` | outcome × sex × race | `observed_deaths` (annual average, ages 25+), `imputed_share` (share from suppressed cells imputed as 5) | CDC WONDER D158; `smcra.data_import.cdc_wonder` |
| `mortality_by_age.csv` | outcome × 10-year age band | `observed_deaths`, `imputed_share`; drives the coverage ramp | same |
| `mortality_by_stratum_age.csv` | outcome × sex × race × age | unrounded deaths; used to split GBD burden by race | same |
| `dalys_by_stratum.csv` | outcome × sex × race | `observed_dalys`, `observed_ylls`, `observed_ylds` (YLL + YLD = DALY) | GBD 2023; `smcra.data_import.gbd` |
| `gbd_burden_by_age.csv` | outcome × sex × age × measure | national GBD burden (`value`, `gbd_year`); reference only | same |
| `program_costs.csv` | year 1–5 | `cost_low_usd`, `cost_central_usd`, `cost_high_usd`: incremental program cost, constant October 2026 dollars (`dollar_basis`): every RIA cost category, including lost revenue (Smart Snacks, and net reimbursements lost if participation falls) | written by `python -m ria` |
| `plate_waste.csv` | food category | `waste_fraction`, `source`, `note` | SNMCS SY2014-15 Vol. 4 |
| `mma_breakfast_mix.csv` | component | Scenario V per-breakfast amounts: `satfat_g_per_breakfast`, `procmeat_g_per_breakfast`, `yogurt_g_per_breakfast`, `added_sugars_g_removed_per_breakfast`, `juice_cupeq_removed_per_breakfast`, `grain_item` (TRUE = displaced item subject to the 10 g grain cap when combined with Scenario I), `waste_fraction` | SNMCS Vol. 2 Table 2.7, Vol. 4 Table 5.2; generic nutrient values |
| `fried_food_codes.csv` | FNDDS food code | `is_fried`, `fried_method`, `exclusion_reason` (non-blank = never flagged) | curated |
| `fried_nonfried_pairs.csv` | fried food code | `nonfired_analog_code` (`NONE` = no analog), `fat_/satfat_/kcal_delta_per_100g`, `match_basis` (documentation only) | curated from FNDDS |
| `household_diet_costs.csv` | provision | `annual_cost_{low,central,high}_usd`: full-implementation annual food cost of provisions that change what children eat (constant October 2026 dollars) | written by `python -m ria` |
| `cpi_food_at_home.csv` | year | `cpi_food_at_home` (CUUR0000SAF11 annual) | BLS |
| `population_by_age.csv` | single year of age | `population`, `pop_year` | Census Vintage 2024 |
| `effect_sizes.csv` | pathway × outcome | reference list of effect sizes with citations; the model reads `smcra/rr.py` | documentation |

## Raw data (`data/raw/`)

| Folder | Contents | Committed |
|---|---|---|
| `nhanes/` | NHANES `.xpt` files (DR1IFF, DR2IFF, DEMO, BMX, BPX/BPXO for I, J, L) | no; downloaded by step 1 |
| `fped/` | `FPED_1516.xls`, `FPED_1720.xls` | no; downloaded by step 1 |
| `gbd/` | GBD Results Tool CSV (`gbd_burden_2023.csv`) | yes; manual download |

## Processed data (`data/processed/*.parquet`, regenerated)

### Step 1

**`nhanes_children`**: one row per food item per reliable recall day, ages 5–18.

| Column | Meaning |
|---|---|
| `SEQN`, `cycle` (I/J/L), `day` (1/2) | respondent, NHANES cycle, recall day |
| `RIDAGEYR`, `grade_group`, `RIAGENDR`, `race_eth` | demographics |
| `SDMVSTRA`, `SDMVPSU`, `WTDRD1`, `WTDR2D` | design variables and dietary weights (per cycle, not yet divided by 3) |
| `food_code`, `fndds_description` | FNDDS food |
| `is_school` | food source = K-12 cafeteria |
| `meal_type` | breakfast / lunch / none (school foods by eating occasion) |
| `is_reimbursable`, `is_competitive` | school food eaten at breakfast/lunch, or at another occasion |
| `food_category` | juice / yogurt / grain / milk / other / competitive (methods §3.1) |
| `is_fried_school` | fried school food (Scenario IV) |
| `grams`, `energy_kcal`, `sodium_mg`, `fat_g`, `satfat_g`, `total_sugars` | as reported in NHANES |
| `added_sugars_g`, `whole_grain_g`, `refined_grain_g`, `juice_cup_eq`, `fruit_cup_eq` | FPED density × grams |
| `BMXBMI`, `BPXSY1`, `BPXDI1` | BMI, first systolic/diastolic reading |
| `weekend` | recall day was Saturday or Sunday |

**`nhanes_adults`**: the same for ages 25+, with `age_group_adult` (fewer columns).

### Step 2

**`children_person_day`, `adults_person_day`**: one row per person-day; `total_*` daily
totals; for children also `school_*` (school-sourced) totals and `fried_fat_school_g`.
CSV copies are written for the R step. **`usual_intake_summary.csv`** (R; optional) holds
the NCI distribution summary by component × grade group (`mean`, `p5`…`p95`).
**`adult_wholegrain_usual.csv`** (R; optional) holds adults' usual whole-grain intake by
`subgroup` = sex|race/ethnicity (`mean`, `sd`, `p1`…`p99`, g/day), used only by the
nonlinear whole-grain sensitivity. Each R output has a sidecar `<output>.inputs` holding
the fingerprint of the person-day CSV it was computed from; outputs without a matching
fingerprint are not used.

**`data/parameters/wang2023_table_s5.csv`**: Wang et al. (2023) Supplementary Table S5,
transcribed (beverage-sugar RRs per g/d and sodium → stroke RRs by age group, the added
sugars → BMI slopes, and the BMI → cancer site RRs). Input to
`smcra.data_import.derive_rrs`.

### Step 3

| File | Grain | Columns |
|---|---|---|
| `counterfactual_changes` | scenario × person-day | `delta_*` (see conventions); working columns `as_on_converted_grain_g` and `pastry_as_cap_g` used to remove overlaps in VI |
| `mean_changes_by_stratum` | scenario × stratum | `mean_delta_*` (survey-weighted daily means), `n_children`, `pop_wt` (weighted child population). `mean_delta_as_grain_overlap_gd` (VI only): the part of the added-sugars change cut from grain items that VI also converts to whole grain; the adult CRA counts it under whole grains only (methods §3.7) |
| `participation_used` | one row | `participation_lunch`, `participation_breakfast`: the NSLP and SBP participation step 3 applied (1 = baseline); `grain_day_share_lunch`, `grain_day_share_breakfast`: the share of school lunches and breakfasts still serving a grain item (RIA Section 10). Step 8 warns if the registry has changed since | step 3 |
| `added_sugars_rule_detail` | variant (child-level / pooled) | g/child/day removed by `grain_cap`, `compet_cap`, `bk_limit`, `ln_limit`; `*_mean_pct_kcal`, `*_share_over_limit`, `*_n_children` for breakfast and lunch |

### Steps 4–5

| File | Grain | Columns |
|---|---|---|
| `child_population_by_stratum` | stratum | `n_children_wt`, `baseline_bmi`, `baseline_sbp` |
| `childhood_effects(_summary)` | stratum / scenario | `delta_BMI`, `delta_SBP` (positive = reduction), % of baseline |
| `adult_cra_results` | scenario × outcome × sex × race | `pif_joint`, `observed_*`, `*_averted` |
| `cra_summary` | scenario × outcome | `deaths_averted`, `ylls_averted`, `ylds_averted`, `dalys_averted` (annual, steady state), `mean_pif` (death-weighted), `persistence` |
| `adult_kcal` | one value | mean adult energy intake |

### Step 6

| File | Grain | Columns |
|---|---|---|
| `welfare_values` | metric × rate × level | VSLY/VQALY `value_usd` |
| `burden_age_coverage` | outcome × year | `coverage` (0–1) |
| `welfare_trajectory` | track × scenario × rate × year | `realised_burden` (YLLs or YLDs that year; blank for total), `pv_annual_usd`, `cum_pv_usd` |
| `welfare_value_bands` | scenario × track × rate × level | full-window PV at the HHS low/central/high value |
| `economic_summary` | scenario | burden averted; `savings_direct_B`, `savings_total_B`; `annual_<track>_3pct_B`; `pv_<track>_<rate>_B` (75-year PV); `pv_<track>_yr<Y>_3pct_B`; `pv_instant_total_<rate>_B` (instant-onset upper bound); household food columns |
| `economic_impact_by_outcome` | scenario × outcome | savings by outcome |
| `household_food_trajectory` | scenario × rate × year | household food-cost stream (zero) |

### Step 7

| File | Grain | Columns |
|---|---|---|
| `mc_raw_results` | sim × scenario × outcome | `*_averted` for 1,000 RR draws |
| `mc_summary` | scenario × outcome (incl. Total) | `*_averted_lo/_hi` (2.5/97.5 percentiles) |
| `childhood_mc_summary` | scenario | childhood effects with `_lo/_hi` |
| `one_way_sensitivity` | arm × scenario | `arm`, `label`, `value`, `*_averted`, `*_averted_base` |

### Steps 8–9

| File | Grain | Columns |
|---|---|---|
| `cba_summary` | track × rate (Scenario VI) | `pv_costs_usd`, `pv_benefits_usd` (+`_lo/_hi`), `npv_*`, `bcr_*`, `prob_bcr_gt_1`, `breakeven_yr`/`_lo`/`_hi`, `frac_no_breakeven`, household variants, `inflation_curve_as_of` |
| `cba_by_year` | track × rate × year | cumulative PV costs, benefits, NPV, BCR with intervals |
| `cba_streams` | rate × year | annual and cumulative PV costs and benefits by track |
| `cba_band` | track × rate × year | MC band of cumulative benefits |
| `cba_costs` | year 1–5 | `real_usd` (central), `real_low_usd`, `real_central_usd`, `real_high_usd`: program costs, October 2026 dollars |
| `persistence_sweep` | scenario × persistence × track × rate | break-even, PV, NPV, BCR with value-draw intervals |
| `wholegrain_nonlinear_cba` | scenario × `dose_response` (linear/nonlinear) × track × rate | `*_averted`, PV, NPV, BCR with value-draw intervals (base persistence) |

## Outputs (`outputs/cost_benefit/`, regenerated)

- `tables/tables.xlsx`: every table (user guide §3).
- `tables/table5_burden_averted.csv`, `table6_economic_summary.csv`,
  `table7_pv_by_year.csv`, `table9_cba_by_year.csv`, `table12_persistence_sweep.csv`:
  long-format data.
- `figures/fig01…fig12*.png`, `figures/figure_notes.md`.
