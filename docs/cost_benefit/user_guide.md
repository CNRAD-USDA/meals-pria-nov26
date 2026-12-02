# User guide

How to install, run and customise the pipeline, and how to move its tables and figures
into Word. The model itself is described in [methods.md](methods.md); every file is
listed in [data_dictionary.md](data_dictionary.md).

## 1. Setup

Python 3.11 or later.

```bash
python -m venv .venv && source .venv/bin/activate      # optional
pip install -e .   # from the repository root
```

That is all the full model needs. The first run downloads the NHANES files from CDC
(about 600 MB) and the two FPED databases from USDA ARS into `data/raw/`. Later runs use
those copies.

**Optional, for Table 1 and the nonlinear whole-grain sensitivity (Table 14).**
Usual-intake distributions use the NCI method, which has no Python implementation. To
produce them, install R (4.4 or later) and:

```r
install.packages(c("dplyr", "purrr", "readr", "remotes"))
remotes::install_github("comcgovern/NCI-intakes-inR")
```

This installs the public `nciusual` package. It is not installed by the Python setup command.

Step 2 runs two R scripts: `R/usual_intake.R` (children, Table 1) and
`R/adult_wholegrain_usual.R` (adults' usual whole-grain intake by sex × race/ethnicity,
for Table 14). Rscript is taken from the PATH, or else from the newest
`C:/Program Files/R/R-*/bin`. If neither is found, or a script fails, step 2 logs a
warning; outputs from an earlier run are reused, and otherwise Table 1 and Table 14 are
left out. The base case depends on neither. Each R output is stored with a fingerprint of
the person-day file it was computed from (`<output>.inputs`); if the NHANES extract changes
and R is not rerun, the old output is not used (step 10 logs why).

**Cost inputs from the RIA.** `program_costs.csv` and `household_diet_costs.csv` carry an
`inputs_fingerprint` of the RIA's inputs. If a cost assumption changed and `python -m ria`
was not rerun, the cost-benefit model logs a warning.

**Participation.** Step 3 scales school lunch and breakfast dietary changes by the RIA's
NSLP and SBP participation (`participation_nslp`, `participation_sbp`; default 1, no
change) and records the values it used. After changing participation, run
`python -m ria`, then `python -m smcra --from 3`; step 8 warns if step 3 is out of date.
See `methods.md`, §4.3.

**Derived relative risks.** The added-sugars, sodium → stroke and fruit → type 2 diabetes
relative risks are rebuilt from their sources by
`python -m smcra.data_import.derive_rrs` (add `--write` to update
`config/relative_risks.csv`). A test checks that the registry matches. Set `SMCRA_SKIP_R=1` to skip it on purpose.
The R step takes under a minute. Follow it with
`tail -f logs/usual_intake_R.log`. A later run can skip it with
`SMCRA_SKIP_R=1 python -m smcra`. Table 1 then reuses the
`usual_intake_summary.csv` already in `data/processed/`.

## 2. Running

```bash
python -m smcra              # all ten steps (under a minute without the R step)
python -m smcra --from 5     # resume from step 5
python -m smcra --from 3 --to 7
python -m smcra --list       # list the steps
python -m pytest tests              # unit tests
```

Each step's log is written to `outputs/cost_benefit/logs/<step>.log`. A failed step reports which step to
resume from. A single step can also be run on its own:
`python -m smcra.steps.step07_uncertainty`.

### Pipeline steps

| # | Module | Does | Main outputs (`data/processed/`) |
|---|---|---|---|
| 1 | `step01_extract` | download and merge NHANES + FPED; classify school foods | `nhanes_children`, `nhanes_adults` |
| 2 | `step02_usual_intake` | person-day totals; NCI usual intake via R (optional) | `children_person_day`, `adults_person_day`, `usual_intake_summary.csv` |
| 3 | `step03_counterfactual` | dietary changes under each scenario, scaled by NSLP/SBP participation | `mean_changes_by_stratum`, `added_sugars_rule_detail`, `participation_used` |
| 4 | `step04_childhood` | childhood BMI/SBP effects | `childhood_effects_summary` |
| 5 | `step05_adult_cra` | PIFs and burden averted | `cra_summary` |
| 6 | `step06_valuation` | healthcare savings; mortality and morbidity values over time | `welfare_trajectory`, `economic_summary` |
| 7 | `step07_uncertainty` | Monte Carlo; one-way arms | `mc_raw_results`, `one_way_sensitivity` |
| 8 | `step08_cost_benefit` | NPV, BCR, break-even for Scenario VI | `cba_summary`, `cba_by_year` |
| 9 | `step09_persistence_sweep` | break-even across persistence 1–35% | `persistence_sweep` |
| 10 | `step10_report` | Excel tables and PNG figures | `outputs/cost_benefit/` |

## 3. Outputs and Word

### Word: `outputs/cost_benefit/tables/tables_and_figures.docx`

Every table and figure in the RIA's Word style, ready to paste: Word captions with automatic
numbering (they renumber in the destination document; select all and press F9), notes in a
"Table Note" style, no vertical rules, right-aligned numbers and number headers, repeating
header rows, and alt text on figures. Where Word's sequential number differs from the
workbook's (8b, 8c), the caption also gives the workbook label.

### Tables: `outputs/cost_benefit/tables/tables.xlsx`

There is one sheet per table, plus an Index sheet with links. On each sheet:

- **row 1** holds the table title, to use as the Word caption;
- **the table** starts at row 3: optional spanner row, header row, body;
- **the notes** sit below the table, one paragraph per row.

To paste a table into Word, click the Name Box (left of the formula bar) and choose
`Table_5` (or the name of the table you want). This selects exactly the table body,
without title or notes. Copy it, then paste into Word. Use Keep Source Formatting to keep
the layout (Arial 10 pt, rules above and below the header and at the foot, no vertical
lines, bold total rows). Numbers are stored as numbers with display formats, so Word
receives what Excel shows. Cells that combine an estimate and an interval, such as
`914 (537–1,255)`, are text.

| Table | Contents |
|---|---|
| 1 | Usual intakes (needs the R step) |
| 2 | Scenario definitions |
| 3 | Change in daily intake per child, by scenario |
| 4 | Scenario I: sugars removed by each part of the rule; meals over the limit |
| 5 | Deaths, YLLs, YLDs and DALYs averted per year, by scenario and cause (95% UI) |
| 6 | Healthcare savings; PV of mortality, morbidity and total benefit at 3% and 7% |
| 7 | Cumulative PV over time, by scenario, component and rate (95% UI) |
| 8 | Benefit–cost analysis, Scenario VI: PV, NPV, BCR, break-even (95% UI) |
| 8b | The same, counting school program costs only (excluding adults' continued diet costs) |
| 9 | Cumulative costs and benefits at 5–75 years |
| 10 | Childhood BMI/SBP effects |
| 11 | One-way sensitivity analyses |
| 12 | Break-even year and BCR by persistence |
| 13 | Relative risks used |
| 14 | Whole-grain dose-response sensitivity: linear vs nonlinear (needs the R step) |
| 15 | Welfare values (published and applied) and the RIA program costs used |
| 16 | Cohort coverage by outcome and year (the data in Figure 9) |

The long-format data behind tables 5, 6, 7, 9 and 12 is also written as CSV alongside the
workbook, for charting.

### Figures: `outputs/cost_benefit/figures/*.png`

The figures are 600 dpi PNGs at most 6.5 in wide (US Letter, 1 in margins), with 10 pt
type and no title or caption on the image. Insert them in Word at 100%. Suggested
caption text for each is in `outputs/cost_benefit/figures/figure_notes.md`. Word compresses pictures
to 220 ppi by default; to keep full resolution, tick File › Options › Advanced › *Do not
compress images in file*.

Colors follow the USDA palette shared with the RIA figures (`src/ria/reporting/palette.py`): the
USDA logo's Dark Blue (#002D72) and Dark Green (#005440), plus U.S. Web Design System color tokens,
which USDA's design guidance tells its sites to use. Each color keeps one meaning across the
figures: dark blue = mortality or coronary heart disease, orange = morbidity or stroke, green = a
health benefit, burnt orange = an adverse diet change, gray = costs. Every chart that relies on
color also has a legend or labels and a matching table, so no figure depends on color alone.

| Figure | Shows |
|---|---|
| 1 | Change in intake by scenario |
| 2 | Deaths averted by cause, with intervals |
| 3 | Cumulative PV of mortality, morbidity and total benefits over time (Scenario VI) |
| 4 | Mortality/morbidity split of PV by scenario |
| 5 | Heatmap of deaths averted, scenario × cause |
| 6, 7 | Deaths and DALYs averted, stacked by cause |
| 8 | One-way sensitivity (tornado) |
| 9 | Burden-weighted coverage ramp |
| 10 | Cumulative benefits vs costs, with break-even |
| 11 | Annual discounted benefits and costs |
| 12 | Break-even year by persistence |

## 4. Customising a run

Assumptions are in the shared `config/` folder (see `config/README.md` and
`docs/HOW_TO.md`), not in code:

| Where | What |
|---|---|
| `config/assumptions.csv`, section `cost-benefit` (ids `cba_…`) | added-sugars limits (competitive foods, weekly limits; the grain limit is the shared `s1_grain_added_sugars_limit_g`), protected food categories, grain-overlap rule, persistence (central = base case; low/high = one-way sensitivity), plate waste, fried-food fallbacks, FPED dairy thresholds, school ages, whether adults' diet costs count |
| `config/assumptions.csv`, `discount_rate_a` / `discount_rate_b` | the presented discount rates, shared with the cost model (HHS values exist only at 3% and 7%) |
| `config/valuation_parameters.csv` | HHS VSLY/VQALY values (checked against HHS Table 3 on every run), cost of illness, horizons |
| `config/relative_risks.csv` | relative risks and CIs by pathway and outcome, sensitivity arms, childhood slopes |

Model settings that are not assumptions stay in `smcra/config.py`: `N_SIMS` (Monte Carlo
draws), seeds, `FOCAL_SCENARIO`, figure horizons, NHANES cycles, and scenario labels.
Scenario logic is one function per scenario in `smcra/scenarios.py`; a new scenario needs
a function returning person-day deltas, a line in `build_all()`, entries in
`config.SCENARIOS` and `SCENARIO_LABELS`, and its RIA sections in
`config.SCENARIO_PROVISIONS`.

Parameter files in `data/cost_benefit/parameters/` can be edited directly:

| File | Edit when |
|---|---|
| `program_costs.csv` | never by hand: rerun `python -m ria` after changing `config/assumptions.csv` |
| `plate_waste.csv` | new plate-waste evidence |
| `mma_breakfast_mix.csv` | the Scenario V breakfast mix or displaced items change |
| `fried_food_codes.csv`, `fried_nonfried_pairs.csv` | the Scenario IV food lists change |

After editing, re-run from the first step that reads the file, or from step 3 to be safe.

## 5. Refreshing source data

| Data | Command | Notes |
|---|---|---|
| NHANES, FPED | delete `data/raw/nhanes/` or `data/raw/fped/` and re-run step 1 | downloaded automatically |
| CDC WONDER deaths | `python -m smcra.data_import.cdc_wonder` | about 5 minutes (WONDER asks for gaps between queries); rewrites the three `mortality_by_*.csv` files; then re-run the GBD import |
| GBD YLL/YLD/DALY | download from the GBD Results Tool (needs a free IHME login) into `data/raw/gbd/`, then `python -m smcra.data_import.gbd` | query settings are in the module docstring |
| Food prices, CPI, population | `python -m smcra.data_import.food_costs` | set `BLS_CONTACT_EMAIL` to refresh CPI (BLS refuses requests without a contact) |

The things most likely to change in a later year:

- FPED for 2021–2023 (not yet released; cycle L uses FPED 2017–2020): add `"L": "2123"`
  to `CYCLE_FPED` in `config.py` once it is out;
- new NHANES cycles: `CYCLES` and `CYCLE_START_YEAR` in `config.py`;
- HHS standard values, which are revised periodically;
- the PP-NAP 2021–2023 release (ERS expects it no earlier than spring 2027).

## 6. Troubleshooting

| Symptom | Cause / fix |
|---|---|
| `dalys_by_stratum.csv: N rows have no YLL/YLD values` | run `python -m smcra.data_import.gbd` |
| `valuation_parameters.csv does not match HHS 2026 Table 3` | an edited value no longer matches the published grid; correct it, or update `HHS_TABLE3` in `smcra/valuation.py` if HHS has published new values |
| step 1 download errors | check network access to wwwn.cdc.gov and www.ars.usda.gov; partial files are not kept, so re-running resumes |
| Table 1 missing | R or nciusual not installed (§1); see `outputs/cost_benefit/logs/usual_intake_R.log` |
| `FileNotFoundError ... .parquet` | an earlier step has not run; use `--from` with that step |
