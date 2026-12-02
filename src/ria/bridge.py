"""Bridge from the RIA cost ledger to the cost-benefit model.

Writes two files the cost-benefit model reads for costs, so the two models
cannot drift apart (constant analysis-basis dollars, low/central/high):

* ``program_costs.csv``: total incremental cost by year of the cost horizon.
* ``household_diet_costs.csv``: full-implementation annual food cost of each
  provision that changes what children eat (``cba_diet_cost_provisions``).
  The cost-benefit model divides it by school-age children and carries it
  into adulthood with the same persistence as the health benefits.

Both files carry ``inputs_fingerprint``, a hash of the RIA's own inputs (the
registry rows outside the cost-benefit sections, the schedules, data/inputs
and data/reference). The cost-benefit model recomputes it and warns when the
cost files were written from different inputs, i.e. when `python -m ria` has
not been rerun after a change.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pandas as pd

from . import paths
from .assumptions import SCENARIOS
from .model import Results


CBA_SECTIONS = {"cost-benefit", "cba"}  # registry rows the RIA cost model does not use


def inputs_fingerprint() -> str:
    """Short hash of everything the RIA cost model reads."""
    h = hashlib.sha256()
    reg = pd.read_csv(paths.CONFIG_DIR / "assumptions.csv", dtype=str, keep_default_na=False)
    reg = reg[~reg["section"].isin(CBA_SECTIONS)]
    h.update(reg.to_csv(index=False, lineterminator="\n").encode("utf-8"))
    files = [paths.CONFIG_DIR / "schedules.csv"]
    for d in (paths.INPUTS_DIR, paths.REFERENCE_DIR):
        files += sorted(p for p in d.rglob("*") if p.is_file() and p.suffix.lower() != ".md")
    for p in files:
        h.update(p.relative_to(paths.REPO_ROOT).as_posix().encode("utf-8"))
        h.update(p.read_bytes().replace(b"\r\n", b"\n"))
    return h.hexdigest()[:16]


def program_costs(results: Results) -> pd.DataFrame:
    years = results.ctx.years
    wide = (results.ledger.pivot_table(index="fiscal_year", columns="scenario", values="cost_usd", aggfunc="sum")
            .reindex(index=years, columns=list(SCENARIOS)).fillna(0.0))
    basis = results.ctx.A.analysis_basis
    return pd.DataFrame({
        "year": range(1, len(years) + 1),
        "fiscal_year": years,
        **{f"cost_{s}_usd": wide[s].to_numpy() for s in SCENARIOS},
        "dollar_basis": f"constant {basis}",
        "inputs_fingerprint": inputs_fingerprint(),
        "note": "Written by `python -m ria`; total of all cost categories in outputs/ria cost ledger",
    })


def household_diet_costs(results: Results) -> pd.DataFrame:
    A = results.ctx.A
    year = results.ctx.years[-1]  # every provision is fully implemented by the last year
    ids = A.items("cba_diet_cost_provisions")
    L = results.ledger
    L = L[L["category"].eq("Food") & L["provision_id"].isin(ids) & L["fiscal_year"].eq(year)]
    # Section 7D (lunch meat/meat alternate) changes no diet the benefit model scores: its
    # Scenario V is breakfast only. Its cost stays in program costs, not in adult diet costs.
    from .provisions.s07_protein import NSLP_COMPONENT
    L = L[~L["component"].str.contains(NSLP_COMPONENT, regex=False)]
    wide = (L.pivot_table(index=["provision_id", "provision"], columns="scenario", values="cost_usd",
                          aggfunc="sum").reindex(columns=list(SCENARIOS)).fillna(0.0).reset_index())
    missing = sorted(set(ids) - set(wide["provision_id"]))
    if missing:  # provisions with no food cost (e.g. Section 1) are written as zero
        wide = pd.concat([wide, pd.DataFrame({"provision_id": missing, "provision": "",
                                              **{s: 0.0 for s in SCENARIOS}})], ignore_index=True)
    return pd.DataFrame({
        "provision_id": wide["provision_id"], "provision": wide["provision"],
        **{f"annual_cost_{s}_usd": wide[s] for s in SCENARIOS},
        "fiscal_year": year, "dollar_basis": f"constant {A.analysis_basis}",
        "inputs_fingerprint": inputs_fingerprint(),
    }).sort_values("provision_id", key=lambda c: c.astype(int)).reset_index(drop=True)


def write(results: Results, directory: Path | None = None) -> Path:
    directory = Path(directory or paths.CBA_PARAMS_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "program_costs.csv"
    program_costs(results).to_csv(path, index=False)
    household_diet_costs(results).to_csv(directory / "household_diet_costs.csv", index=False)
    return path
