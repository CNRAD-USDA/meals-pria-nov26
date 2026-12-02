# data/cost_benefit/parameters

Model inputs that are committed to the repository and read by the pipeline. Every file,
its columns, source and refresh command are listed in
[docs/data_dictionary.md](../../docs/data_dictionary.md#parameter-files-dataparameters-committed);
the methods behind them are in [docs/methods.md](../../docs/methods.md).

Points to remember when editing:

- **Valuation parameters, relative risks and all assumptions** now live in `config/`
  (`valuation_parameters.csv`, `relative_risks.csv`, `assumptions.csv`).
- **`program_costs.csv`**: **generated — do not edit.** Written by the RIA cost model
  (`python -m ria`): years 1–5 (FY 2027–2031), low/central/high incremental cost in constant
  October 2026 dollars. Change cost assumptions in `config/assumptions.csv` instead.
- **`dalys_by_stratum.csv`**: built by `python -m smcra.data_import.gbd` from the GBD
  download in `data/raw/gbd/`; YLL + YLD = DALY in every row.
- **`mortality_by_*.csv`**: built together by `python -m smcra.data_import.cdc_wonder`;
  re-run the GBD import afterwards.
- **`mma_breakfast_mix.csv`**: `juice_cupeq_removed_per_breakfast` (0.25 cup-eq) is an
  assumption (half of a 4 fl oz serving). It matters because juice → type 2 diabetes is
  in the base case.
- **`effect_sizes.csv`** is a reference list with citations. The values the model uses
  live in `config/relative_risks.csv` and are printed in output Table 13.
