# How to run and change the model

This guide is for someone who needs to change an assumption, rerun the analysis and
paste the results into the RIA. No programming is needed beyond copying the commands
below into PowerShell. Everything you would normally change is a spreadsheet-style CSV
file in `config/` that opens in Excel.

## 1. One-time setup

You need Python 3.11 or later. From the project folder, in PowerShell:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -e ".[dev]"
```

In later sessions, only the second line (`.venv\Scripts\Activate.ps1`) is needed.

Do this once in every copy of the project: after unzipping it, moving it to another folder,
or opening it on another computer. The `.venv` folder belongs to the place where it was
created and does not work after a move. If a copy came with one, delete its `.venv`
folder and run the three lines again.

## 2. Run the cost model

```powershell
python -m ria
```

It takes about 15 seconds. It writes to `outputs/ria/`:

| File | Use it for |
|---|---|
| `ria_cost_tables.docx` | Tables and figures to copy into the RIA. Each has a numbered title and a note. |
| `ria_cost_tables.xlsx` | The same tables, plus every cost line, every detail table and the full list of assumptions. |
| `key_results.md` | The headline numbers of this run (totals, annualized costs, cost per meal), and a "Final checks" list of placeholder values to confirm before publication. |
| `figures/*.png` | The figures as 300-dpi images. |
| `cost_ledger.csv` | Every cost line: estimate, year, category, provision, program, who pays. |

If Word has `ria_cost_tables.docx` open, the model saves a dated copy instead of
failing.

## 3. Change an assumption

1. Open `config/assumptions.csv` in Excel. Each row is one assumption, with its `low`,
   `central` and `high` values, its unit, its source and its status.
2. Find the row by its `id` or `description` (use Ctrl+F; ids start with the RIA section,
   such as `s7_`, or the topic, such as `labor_`, `equip_`, `admin_` or `cba_`).
3. Change the value, and update `source` and `status` to describe its basis.
4. Save as CSV (keep the file name and format).
5. Run `python -m ria` again, then `python -m pytest` (see section 7).

Rules the model checks every time it starts, so a mistake stops the run with a plain
message instead of producing wrong numbers:

- `low` ≤ `central` ≤ `high`, because "low" always means the low-cost estimate.
  Repeat the same value in all three columns if an assumption does not vary.
- `central` can be the word `midpoint`, meaning halfway between low and high.
- A dollar value needs its `price_basis` (the month or year the source is in, such as
  `2014-10` or `2002`) and a `price_index` (`CPI_FAFH`, `CPI_FAH`, `CPI_U`, `CPI_MED` or
  `PPI_WPUFD4111`). The model converts it to October 2026 dollars. Do not pre-inflate
  values by hand.
- `distribution` is blank for most rows. `uniform` or `triangular` marks a value the
  model samples in a Monte Carlo (currently the labor estimate; see section 5).

### Common changes

| To change | Edit |
|---|---|
| A cost, price or share for a provision | `config/assumptions.csv`, rows starting with the section number (`s5_`, `s7_` …) |
| When a provision takes effect, or how fast it phases in | `config/schedules.csv` (share of full implementation by fiscal year) |
| Labor range or Monte Carlo settings | `config/assumptions.csv`, rows starting `labor_` |
| Administrative wage, loading, or burden hours | rows starting `admin_`; hours are in `data/inputs/icr_burden_hours.csv` |
| Software-update hours | rows starting `software_hours_` |
| Meal counts | `data/inputs/meals.csv` |
| Reimbursement totals or the SY 2026-27 rate increase | `data/inputs/school_meal_reimbursements.csv` and the `reimb_` row |
| A published price index (CPI, PPI) | `data/reference/price_indexes.csv` (add the new period with its source) |
| Which provisions have no monetized cost, and why | `config/qualitative_provisions.csv` |
| Participation (meals) falling because of the rule | rows starting `participation_` (section 6) |
| Cost-benefit assumptions (persistence, added-sugars limits, plate waste …) | `config/assumptions.csv`, rows in section `cost-benefit` (ids start `cba_`) |
| HHS values, cost-of-illness figures | `config/valuation_parameters.csv` |
| Relative risks | `config/relative_risks.csv` |

### Add a low or high value to an assumption that does not vary

Put the new value in `low` or `high` and keep `central` as is. Record the basis in
`source` and update `status`.

## 4. Run the cost-benefit model

The cost-benefit model estimates health benefits and compares them with the costs from
step 2. Run step 2 first, because the cost model writes the costs the benefit model reads.

```powershell
python -m smcra
```

The first run downloads NHANES and FPED data from CDC and USDA, which takes a while.
Later runs reuse the downloads. `python -m smcra --from 8` reruns only the benefit-cost
comparison and the report, after a cost change. After changing participation, rerun from
step 3 (`python -m smcra --from 3`), because participation also changes the dietary
changes. Outputs are in `outputs/cost_benefit/`.
Optional: Table 1 (usual intake) needs R and the `nciusual` package; without them that
table is skipped.

## 5. How the ranges work

Each assumption has a low, central and high value. The model runs all three. Most
results simply use the matching value. The labor estimate instead samples three
uncertain inputs together:
- the share of meals the rule changes in a way that adds preparation (lunches 46.2 to
  77 percent, breakfasts 30 to 75 percent);
- the share of the production-labor difference caused by the rule (25, 50 or 100
  percent);
- breakfast's labor change as a share of lunch's (0 to 100 percent).

Its low, central and high estimates are the 5th percentile, median and 95th percentile
of 10,000 draws. The source and range for each input are recorded in the configuration
files.

### Placeholders and final checks

A value that still needs confirming before publication has a `status` starting with
`placeholder`. Every run of `python -m ria` lists those rows in the console and under
"Final checks before publication" at the end of `outputs/ria/key_results.md`. Once a
value is confirmed, change its `status` to `defined` (or `assumed`) and record the
source.

## 6. Participation (off by default)

The RIA holds meals at the FY 2025 baseline. To model a participation drop:

1. In `config/assumptions.csv`, set `participation_nslp` (or `_sbp`, `_cacfp`, `_sfsp`,
   `_smp`) below 1. For example, 0.97 means 3% fewer meals at full effect.
2. Set the start month (`participation_<program>_start`, YYYY-MM) and the phase-in
   (`participation_step_in`: `immediate` or `linear` over `participation_step_years`).
3. Run `python -m ria`, then `python -m smcra --from 3`.

The rule's food and labor costs for the lost meals fall. The reimbursements lost on those
meals, less the food no longer bought, are added as a cost under "Lost revenue". The
`participation` tables show meals and revenue lost by program, and the accounting
statement shows the gross loss as a transfer. In the cost-benefit model, fewer children
get the dietary change. Details are in `docs/ria/methods.md`, "Participation switch".

## 7. Check your work

```powershell
python -m pytest
```

All tests should pass. A test that checks a hand calculation fails if you change a value
it uses. If the change was intended, update the expected number in the test (the
failing test names the file and line).

## 8. Where to read more

| Document | Contents |
|---|---|
| `docs/ria/methods.md` | How each cost is calculated, with a methods summary for each provision |
| `config/README.md` | The assumption files in detail |
| `docs/cost_benefit/` | The benefit model: methods, user guide, data dictionary |

## Troubleshooting

| Message | What to do |
|---|---|
| `No module named ria` (or `smcra`) | The project's environment is not active, so `python` is the system Python. From the project folder, run `.venv\Scripts\Activate.ps1` in PowerShell or `.venv\Scripts\activate.bat` in Command Prompt (the prompt then starts with `(.venv)`). In VS Code, pick the project interpreter (Python: Select Interpreter). In a fresh copy, do the one-time setup in section 1 first. |
| `Invalid assumptions registry: ... low <= central <= high` | A row has its values out of order; fix the row named. |
| `... needs a price_index` | A dollar value has a `price_basis` but no index; add one. |
| `No CPI_U value for period ...` | Add that period's index level to `data/reference/price_indexes.csv`. |
| `Schedule ... is missing fiscal years` | `config/schedules.csv` must list every year FY 2027–2031 for that schedule. |
| `program_costs.csv must be in constant dollars` | Rerun `python -m ria` before `python -m smcra`. |
| `PermissionError` when saving | Close the Excel or Word output file and rerun. |
| `The dietary changes were computed with different participation values` | Participation changed after the cost-benefit step 3 ran; rerun `python -m smcra --from 3`. |
| `Final checks before publication (placeholder values): ...` | A reminder, not an error: those values still need confirming before publication (section 5). |
