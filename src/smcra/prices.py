"""Price basis for the cost-benefit model.

Uses the same price-index loader and analysis price basis as the RIA cost
model (``ria.assumptions``): one basis (``analysis_price_basis`` in
config/assumptions.csv, October 2026) and one set of index levels
(data/reference/). Dollar parameters in config/valuation_parameters.csv carry
their own ``price_basis`` and ``price_index`` and are converted here.
"""

from __future__ import annotations

from functools import lru_cache

import pandas as pd

from ria.assumptions import PriceIndexes

from . import config


def analysis_basis() -> str:
    return config.ASSUMPTIONS.analysis_basis


def basis_label() -> str:
    """Human-readable basis, e.g. 'October 2026 dollars'."""
    return pd.Period(analysis_basis(), "M").strftime("%B %Y") + " dollars"


@lru_cache(maxsize=1)
def _indexes() -> PriceIndexes:
    return PriceIndexes.load()


def level(series: str, period: str) -> float:
    return _indexes().level(series, period)


def factor(series: str, source: str, target: str | None = None) -> float:
    """Multiplier converting dollars of ``source`` period to ``target``
    (default: the analysis price basis)."""
    return _indexes().factor(series, str(source), target or analysis_basis())


def param_factor(params: pd.DataFrame, name: str) -> float:
    """Conversion factor for a dollar parameter in valuation_parameters.csv
    (1.0 for parameters without a price basis)."""
    row = params.loc[params["parameter"] == name]
    if len(row) != 1:
        raise KeyError(f"valuation_parameters.csv: parameter '{name}' missing or duplicated")
    basis = str(row["price_basis"].iloc[0]) if "price_basis" in row else ""
    if basis in ("", "nan"):
        return 1.0
    return factor(str(row["price_index"].iloc[0]), basis.split(".")[0])
