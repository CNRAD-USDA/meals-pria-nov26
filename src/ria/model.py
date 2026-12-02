"""Run every provision and cross-cutting component for every scenario."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from .assumptions import SCENARIOS
from .context import Context
from .crosscutting import COMPONENTS
from .ledger import Ledger
from .provisions import PROVISIONS


@dataclass
class Results:
    ctx: Context
    ledger: pd.DataFrame                                  # all scenarios
    details: dict[str, dict[str, dict[str, pd.DataFrame]]]  # scenario -> component -> table -> frame

    def detail(self, component: str, table: str, scenario: str = "central") -> pd.DataFrame:
        return self.details[scenario][component][table]


def run(ctx: Context | None = None, scenarios=SCENARIOS) -> Results:
    ctx = ctx or Context.load()
    frames, details = [], {}
    for scenario in scenarios:
        ledger = Ledger(scenario)
        out = {}
        for provision in PROVISIONS:
            out[f"s{provision.id}"] = provision.run(ctx, scenario, ledger)
        for name, module in COMPONENTS:
            out[name] = module.run(ctx, scenario, ledger)
        frame = ledger.frame()
        outside = frame[~frame["fiscal_year"].isin(ctx.years)]
        if not outside.empty:
            raise ValueError(f"Cost lines outside the horizon {ctx.years}: {outside['provision'].unique()}")
        frames.append(frame)
        details[scenario] = out
    return Results(ctx, pd.concat(frames, ignore_index=True), details)
