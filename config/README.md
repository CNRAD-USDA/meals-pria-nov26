# Assumptions and parameters

Every assumption in both models lives in this folder. The code reads these files and
contains no policy, behavioral or source values of its own. For a step-by-step guide,
see [docs/HOW_TO.md](../docs/HOW_TO.md).

| File | What it holds | Used by |
|---|---|---|
| `assumptions.csv` | Every scalar assumption, with low/central/high values | both models |
| `schedules.csv` | Implementation shares by fiscal year (phase-in) | cost model |
| `valuation_parameters.csv` | Published valuation inputs: HHS VSLY/VQALY, cost of illness, horizons | benefit model |
| `relative_risks.csv` | Diet–disease relative risks with 95% CIs and sources | benefit model |
| `qualitative_provisions.csv` | RIA sections with no monetized cost, and the reason | cost model |

Published statistics (price indexes, wages, Purchase to Plate prices) are data, not
assumptions; they are in `data/reference/`. Program data (meals, the grain catalog by type,
burden hours, reimbursements) are in `data/inputs/`; FNS-742 SFA and school counts are
registry rows.

## `assumptions.csv`

| Column | Meaning |
|---|---|
| `id` | Name used in code. Prefixed by RIA section (`s7_`) or topic (`labor_`, `equip_`, `admin_`, `software_`, `reimb_`, `participation_` for the participation switch, `cba_` for the benefit model). |
| `section` | RIA section number, topic, or `cost-benefit`. |
| `description`, `unit` | What the number is. |
| `low`, `central`, `high` | Values for each estimate. Repeat a value that does not vary. `central` may be `midpoint`. |
| `distribution` | Blank, or `uniform` / `triangular` for a value sampled in a Monte Carlo (triangular uses `central` as the mode). |
| `price_basis`, `price_index` | For dollar values: the source period and the index used to convert to the analysis basis (`analysis_price_basis`, October 2026). |
| `source`, `status` | Citation, and what kind of value it is: `defined` (from a cited source), `derived` (calculated from a cited source), `source-reported`, `assumed` (an analytic assumption, no source; the `source` says why), `analytic range` (sourced or assumed central with analyst-chosen low and high), or `placeholder` (a value to confirm before publication; every run of `python -m ria` lists these under "Final checks" in `outputs/ria/key_results.md`). |

Checked on every run (`ria.assumptions.Assumptions.validate`): unique ids, no blank
values, `low <= central <= high` for numbers, a price index for every dollar value with a
source period, known distributions, and schedule shares within [0, 1] covering every year.
The tests also fail if a row is not used by the model or a dollar row has no price basis.

## `schedules.csv`

One row per schedule × fiscal year, with low/central/high shares of full implementation.

## `valuation_parameters.csv` and `relative_risks.csv`

The HHS values are checked against the published HHS table on every run and converted
from their published 2025 dollars to October 2026 dollars. Relative risks are checked to
lie within their confidence intervals. The `set` column in `relative_risks.csv` separates
the base case from sensitivity arms (`wg_conservative`, `juice_null`) and the childhood
effect slopes (`childhood`).
