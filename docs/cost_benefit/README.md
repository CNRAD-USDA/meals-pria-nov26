# School Meal Comparative Risk Assessment

Estimates the long-run health and economic effects of strengthening US school meal
nutrition standards. It is a comparative risk assessment built on Wang et al. (2023,
*Am J Clin Nutr* 118:605), using NHANES 2015–2016, 2017–2018 and 2021–2023 dietary
recalls, with a benefit–cost analysis against the incremental program cost.

**Language:** Python 3.11+. One optional step (usual-intake distributions for Table 1)
calls R.

## Scenarios

| | Policy (RIA sections in brackets) |
|---|---|
| **I** | **Added-sugars limits** [1, 2]: grain items in school meals ≤ 10 g added sugars each; competitive school foods ≤ 5 g; weekly limits of < 8% of breakfast and < 5% of lunch calories from added sugars. Flavored milk and yogurt are not reformulated, but their sugars count toward the weekly limits. |
| **II** | 100% whole grains [11] |
| **III** | 100% juice replaced by whole fruit [8] |
| **IV** | Fried foods replaced by non-fried equivalents [5] |
| **V** | Breakfast meat/meat-alternate requirement [7] |
| **VI** | All provisions (I + II + III + IV + V) |

## What it reports

- Annual **deaths, years of life lost (YLL), years lived with disability (YLD) and
  DALYs** averted, by scenario and cause, with Monte Carlo intervals.
- **Welfare benefits split into mortality and morbidity**: mortality = YLLs × Value of a
  Statistical Life Year (VSLY); morbidity = YLDs × Value of a Quality-Adjusted Life Year
  (VQALY). Each DALY component is valued once, so the two add to a total. Present values
  at 3% and 7% (HHS 2026 values), phased in as treated cohorts age.
- **Benefit–cost analysis** for the full policy: NPV, benefit–cost ratio and break-even
  year, plus a sweep of the break-even year across persistence assumptions.
- Annual healthcare cost savings and concurrent childhood BMI effects, reported
  separately.

Juice → type 2 diabetes (Imamura et al. 2015) is part of the **base case**.

## Quickstart

```bash
pip install -e .   # from the repository root
python -m smcra          # downloads NHANES and FPED on the first run
```

Outputs:

- `outputs/cost_benefit/tables/tables.xlsx`: every table on its own sheet, formatted for copying into
  Word. Each table body is a named range (`Table_5`, …); select it from the Name Box,
  copy, and paste.
- `outputs/cost_benefit/figures/*.png`: Word-ready figures (600 dpi, ≤ 6.5 in wide, no titles or
  captions), with suggested captions in `figure_notes.md`.

## Documentation

| Document | For |
|---|---|
| [methods.md](methods.md) | the model: data, scenarios, equations, relative risks, valuation, uncertainty, limitations, references |
| [user_guide.md](user_guide.md) | setup, running, outputs and Word, customising, refreshing data, troubleshooting |
| [data_dictionary.md](data_dictionary.md) | every parameter, intermediate and output file |

## Repository layout

```
src/smcra/                 Python package (python -m smcra runs steps 1-10)
  __main__.py              pipeline runner (--from/--to/--list)
  config.py                paths, scenarios and model settings (assumptions come from config/)
  nhanes.py, foods.py      NHANES/FPED download and food classification
  scenarios.py             scenario definitions and stratum means
  rr.py, adult_cra.py      relative risks (loaded from config/relative_risks.csv); PIFs and burden averted
  valuation.py, cba.py     mortality/morbidity valuation; costs and break-even
  food_costs.py            household food-cost stream
  excel.py, figures.py     Word-ready tables and figures
  steps/                   step01_extract ... step10_report
  data_import/             refresh CDC WONDER deaths, GBD burden, food prices
  R/usual_intake.R         NCI usual intake (optional; Table 1)
data/cost_benefit/parameters/  committed model inputs (program_costs.csv is written by the RIA model)
data/cost_benefit/raw/gbd/     GBD download (manual)
docs/cost_benefit/             this documentation and FPED/FNDDS reference files
tests/cost_benefit/            unit tests (python -m pytest)
outputs/cost_benefit/          tables, figures and logs (regenerated)
```

## Key limitations

The persistence of childhood dietary change into adulthood (base case 25%) is the most
influential and least certain assumption: results scale almost linearly with it. Other
limitations are discussed in [methods §10](docs/methods.md#10-limitations):

- the weekly sugar limit is applied to each child's one or two observed days;
- plate-waste scaling is probably double-counted, which makes the estimates conservative;
- mean-shift PIFs assume independence across pathways;
- whole-grain relative risks come from heterogeneous meta-analyses (the stroke effect is non-significant);
- disease burden is held at current levels;
- school meal participation is held at baseline unless the RIA's participation switch is
  set (methods §4.3).

