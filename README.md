# School meals RIA: cost model and cost-benefit model

Regulatory impact analysis (OMB Circular A-4) for the proposed rule *Child Nutrition
Programs: Aligning Program Requirements with the 2025–2030 Dietary Guidelines for
Americans*. Two models share one set of assumptions (`config/`) and one set of reference
data (`data/reference/`):

| Model | Run | What it produces |
|---|---|---|
| RIA cost model (`src/ria`) | `python -m ria` | Food costs by provision, lost revenue (Smart Snacks, and reimbursements if participation falls), labor, equipment and supplies, administrative costs (recordkeeping, reporting and software updates) and industry reformulation. Low/central/high estimates for FY 2027–2031 in constant October 2026 dollars, with Word tables and figures, an Excel workbook, and the cost files the benefit model reads. |
| Cost-benefit model (`src/smcra`) | `python -m smcra` | Health benefits (NHANES-based comparative risk assessment), valuation, Monte Carlo uncertainty, and the benefit-cost comparison against the RIA costs. |

**New to the model? Start with [docs/HOW_TO.md](docs/HOW_TO.md)**: setup, running,
changing an assumption, and troubleshooting, with no programming needed.

## Quickstart (PowerShell)

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
python -m ria          # cost tables, figures, key results, and the cost files for the benefit model
python -m smcra        # benefits and benefit-cost (first run downloads NHANES/FPED)
python -m pytest       # tests for both models
```

Run `python -m ria` before `python -m smcra` after any cost change: the cost model writes
the costs the benefit model reads.

The optional usual-intake tables and nonlinear whole-grain sensitivity require R and the
`nciusual` package. The [how-to guide](docs/HOW_TO.md) describes the optional outputs; the
[cost-benefit user guide](docs/cost_benefit/user_guide.md) has R setup instructions.

## Forking

Interested users are welcome to fork this repository. Please keep any fork public, and do
not add restricted microdata or personally identifying information to it.

This release supports transparency and evidence reuse consistent with applicable federal policy.

## Outputs

`outputs/ria/` (regenerated each run; not committed):

| File | Contents |
|---|---|
| `ria_cost_tables.docx` | Tables and figures to paste into the RIA: Word captions that renumber in the destination document, a note under each, alt text on figures, and a cost build-up table for every provision |
| `ria_cost_tables.xlsx` | The same tables (title, table and note on each sheet), every cost line, all detail tables, and the assumptions |
| `sample_menus.docx`, `.xlsx` | Illustrative current and proposed sample weeks (NSLP, SBP), the change behind each item, and a check against the proposed requirements; menus are in `data/inputs/sample_menus.csv` |
| `key_results.md` | Headline numbers of the run, and a "Final checks" list of placeholder values still to confirm |
| `figures/` | The figures as 300-dpi PNGs, in the USDA palette (`src/ria/reporting/palette.py`) |
| `cost_ledger.csv` | Every cost line; every table is a summary of it |

`outputs/cost_benefit/`: tables (`tables.xlsx`, and `tables_and_figures.docx` in the same paste-ready Word style), figures and logs from the benefit model.

## Repository layout

```
config/                 ALL assumptions (see config/README.md)
  assumptions.csv         every scalar assumption, low/central/high, both models
  schedules.csv           phase-in shares by fiscal year
  valuation_parameters.csv  HHS values, cost of illness (benefit model)
  relative_risks.csv      diet-disease relative risks with CIs (benefit model)
  qualitative_provisions.csv  sections with no monetized cost, and why
data/inputs/            program data: meals, grain catalog by type, reformulation model
                        category totals, ICR hours, reimbursements, FNS federal costs by
                        program, whole-grain price pairs, sample menus
data/reference/         published series: CPI, PPI, OEWS wage, Atlanta Fed wage growth,
                        Purchase to Plate prices
data/cost_benefit/      benefit-model data and downloads; the cost files written by the RIA
src/ria/                cost model
  assumptions.py          registry: validation, midpoints, price conversion, Monte Carlo draws
  inputs.py               reads every data file once
  provisions/             one module per RIA section with monetized costs
  crosscutting/           labor (Monte Carlo), equipment, administrative, software,
                          participation switch (off by default)
  reformulation.py        FDA/RTI cost per formula (Sections 1 and 11)
  reimbursement.py        costs relative to NSLP/SBP reimbursements
  meal_revenue.py         federal revenue per meal by program
  ledger.py, model.py     cost-ledger schema and discounting; runs every component
  bridge.py               writes the cost files for the benefit model
  reporting/              tables, figures, Word, Excel, key results
src/smcra/              benefit model
tests/                  tests for both models
docs/                   setup guide, model methods, user guide and data dictionary
```

## Documentation

| Document | Contents |
|---|---|
| [docs/HOW_TO.md](docs/HOW_TO.md) | Run and change the model, step by step |
| [config/README.md](config/README.md) | The assumption files in detail |
| [docs/ria/methods.md](docs/ria/methods.md) | How each cost is calculated |
| [docs/cost_benefit/README.md](docs/cost_benefit/README.md) | The benefit model |
| [docs/cost_benefit/methods.md](docs/cost_benefit/methods.md) | Benefit-model data, scenarios, methods, valuation and limitations |
| [docs/cost_benefit/user_guide.md](docs/cost_benefit/user_guide.md) | Benefit-model setup, outputs, customization and troubleshooting |
| [docs/cost_benefit/data_dictionary.md](docs/cost_benefit/data_dictionary.md) | Benefit-model input, intermediate and output files |

## Generative LLM Disclosure

Agentic large language models were used to assist with some coding and documentation tasks. Models used include GPT-5.6 Terra, GPT-6 Luna, and GPT-6.1 Sol through GitHub Copilot and the USAi platform. Along with human error checking, custom-made verification and fact-checking skills were used to red-team and verify all numbers and assumptions used in the modeling.
