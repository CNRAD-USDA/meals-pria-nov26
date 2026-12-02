"""Shared objects passed to every model component."""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

from .assumptions import Assumptions
from .inputs import Inputs


@dataclass
class Context:
    assumptions: Assumptions
    inputs: Inputs = field(default_factory=Inputs)

    @classmethod
    def load(cls) -> "Context":
        return cls(Assumptions.load(), Inputs())

    @property
    def A(self) -> Assumptions:  # short alias used throughout the model
        return self.assumptions

    @property
    def years(self) -> list[int]:
        return self.assumptions.years


class Provision:
    """Base class for an RIA section.

    ``run`` adds the provision's costs to the ledger and returns its detail
    tables (name -> DataFrame) for the scenario.
    """
    id: str = ""
    name: str = ""

    def run(self, ctx: Context, scenario: str, ledger) -> dict[str, pd.DataFrame]:
        raise NotImplementedError


def weighted_cost(total_items: float, shares: dict[str, float], unit_costs: dict[str, float],
                  normalize: bool = False) -> tuple[float, pd.DataFrame]:
    """Cost of ``total_items`` split across components by ``shares``.

    With ``normalize`` the shares are rescaled to sum to one (published shares
    that do not sum to one because of rounding); otherwise they must sum to one.
    """
    if set(shares) != set(unit_costs):
        raise ValueError(f"Shares and unit costs cover different items: {set(shares) ^ set(unit_costs)}")
    total_share = sum(shares.values())
    if normalize:
        shares = {k: v / total_share for k, v in shares.items()}
    elif abs(total_share - 1) > 1e-9:
        raise ValueError(f"Shares must sum to 1 (got {total_share:.6f}); pass normalize=True if rounded")
    detail = pd.DataFrame([
        {"Item": k, "Share": s, "Servings": total_items * s, "Unit cost ($)": unit_costs[k],
         "Cost ($M)": total_items * s * unit_costs[k] / 1e6}
        for k, s in shares.items()])
    return float(detail["Cost ($M)"].sum() * 1e6), detail
