"""Sections with no separately monetized cost, and why.

The list and each reason live in ``config/qualitative_provisions.csv`` so the
RIA's provision table is complete and each zero has a documented reason.
Administrative burden from any provision is captured once, in the ICR-based
administrative estimate.
"""

from __future__ import annotations

import pandas as pd

from .. import paths
from ..context import Context, Provision


class Qualitative(Provision):
    id = "qualitative"
    name = "Provisions without separately monetized costs"

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        table = pd.read_csv(paths.CONFIG_DIR / "qualitative_provisions.csv", dtype=str)
        return {"summary": table.rename(columns=str.capitalize)}
