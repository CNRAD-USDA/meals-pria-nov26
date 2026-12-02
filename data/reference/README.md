# Reference data

Published statistical series used to convert source values to the analysis
price basis (October 2026 dollars). These are *data*, not assumptions: edit
them only to correct or update a published value, and record the source.

| File | Contents |
|---|---|
| `price_indexes.csv` | Index levels (long format: series, period, value): `CPI_FAFH` food away from home, `CPI_FAH` food at home, `CPI_U` all items, `CPI_MED` medical care. Annual averages for years without an October 2025 value are the mean of the published half-year averages. |
| `ppnap_prices.csv` | USDA ERS Purchase to Plate National Average Prices (per 100 edible grams, by FNDDS food code and price cycle). Shared: Section 11 whole-grain price gaps. Refresh with `python -m smcra.data_import.food_costs`. |
| `price_indexes.csv`, series `ECI_SL_SERVICE_TC` | BLS Employment Cost Index, total compensation, state and local government workers, service occupations (CIU3010000300000I, Dec 2005 = 100). Quarterly: the September (Q3) value of each year is stored under October, the labor price basis. Used for the per-meal labor costs. |
| `price_indexes.csv`, series `ECI_SL_ALL_TC` | BLS ECI, total compensation, all state and local government workers (CIU3010000000000I): 2022 average of the four quarters, and Q3 2026 stored under October. Converts the 2024 rule's 2022 recordkeeping wage (Section 13). |
| `ppi_wpufd4111.csv` | BLS PPI WPUFD4111, Final demand: finished consumer foods, monthly (FRED download). Loaded as series `PPI_WPUFD4111`. |
| `oews_wages.csv` | BLS OEWS May 2025 hourly mean wage, Food Service Managers (11-9051), industry 611003. |
| `atlanta_fed_wage_growth.csv` | Atlanta Fed Wage Growth Tracker, overall median, 3-month moving average (percent, year over year). |

Periods are `YYYY-MM` for monthly values, `YYYY` for annual averages and `FYYYYY` for
federal fiscal-year averages (October-September; for example `FY2025`).
