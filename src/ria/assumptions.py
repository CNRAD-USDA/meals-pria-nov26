"""Single assumptions registry for the RIA cost model.

All parameters live in ``config/assumptions.csv`` (one row per parameter, with
low/central/high values, units, price basis, source and status) and all
phase-in schedules in ``config/schedules.csv``. Code never hard-codes a
policy or source number: it asks the registry.

Conventions
-----------
* ``central`` may be the literal ``midpoint``: it is then (low + high) / 2.
* Numeric rows must satisfy low <= central <= high, so a scenario label always
  means the same direction (low cost -> high cost).
* Monetary rows carry ``price_basis`` (``YYYY-MM`` or ``YYYY``) and, unless the
  basis already equals the analysis basis, a ``price_index``.
  :meth:`Assumptions.usd` converts them to the analysis price basis; nothing
  else in the code inflates dollar values.
* ``distribution`` (optional) marks a parameter sampled in a Monte Carlo:
  ``uniform`` (low to high) or ``triangular`` (low, mode = central, high).
  :meth:`Assumptions.draw` samples it.
* Every parameter read is recorded, so tests can flag registry rows no code
  uses (``Assumptions.unused``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import numpy as np
import pandas as pd

from . import paths

SCENARIOS = ("low", "central", "high")
REQUIRED_COLUMNS = ["id", "section", "description", "unit", "low", "central", "high",
                    "distribution", "price_basis", "price_index", "source", "status"]
MIDPOINT = "midpoint"
DISTRIBUTIONS = {"", "uniform", "triangular"}


def _parse(text):
    """Parse one registry cell into bool, float or str (None when blank)."""
    if text is None or (isinstance(text, float) and pd.isna(text)):
        return None
    s = str(text).strip()
    if s == "":
        return None
    if s.lower() in {"true", "false"}:
        return s.lower() == "true"
    try:
        return float(s)
    except ValueError:
        return s


class PriceIndexes:
    """Published price-index levels keyed by (series, period)."""

    def __init__(self, frame: pd.DataFrame):
        self._values = {(r.series, str(r.period)): float(r.value) for r in frame.itertuples()}

    @classmethod
    def load(cls, reference_dir: Path | None = None) -> "PriceIndexes":
        ref = Path(reference_dir or paths.REFERENCE_DIR)
        frames = [pd.read_csv(ref / "price_indexes.csv", dtype={"period": str})]
        ppi = pd.read_csv(ref / "ppi_wpufd4111.csv")
        frames.append(pd.DataFrame({
            "series": "PPI_WPUFD4111",
            "period": pd.to_datetime(ppi["observation_date"]).dt.strftime("%Y-%m"),
            "value": ppi["WPUFD4111"].astype(float),
        }))
        return cls(pd.concat(frames, ignore_index=True))

    def level(self, series: str, period: str) -> float:
        try:
            return self._values[(series, str(period))]
        except KeyError:
            raise KeyError(f"No {series} value for period {period!r}; add it to "
                           f"data/reference/") from None

    def factor(self, series: str, source: str, target: str) -> float:
        """Multiplier converting dollars of ``source`` period to ``target``."""
        if str(source) == str(target):
            return 1.0
        return self.level(series, target) / self.level(series, source)


@dataclass
class Assumptions:
    table: pd.DataFrame
    schedules: pd.DataFrame
    prices: PriceIndexes
    _used: set = field(default_factory=set, repr=False)

    # ── loading and validation ────────────────────────────────────────────
    @classmethod
    def load(cls, config_dir: Path | None = None, reference_dir: Path | None = None) -> "Assumptions":
        cfg = Path(config_dir or paths.CONFIG_DIR)
        table = pd.read_csv(cfg / "assumptions.csv", dtype=str, keep_default_na=False)
        schedules = pd.read_csv(cfg / "schedules.csv")
        obj = cls(table.set_index("id", drop=False), schedules, PriceIndexes.load(reference_dir))
        obj.validate()
        return obj

    def validate(self) -> None:
        t = self.table
        missing = [c for c in REQUIRED_COLUMNS if c not in t.columns]
        if missing:
            raise ValueError(f"assumptions.csv is missing columns {missing}")
        dupes = t.index[t.index.duplicated()].tolist()
        if dupes:
            raise ValueError(f"Duplicate assumption ids: {dupes}")
        problems = []
        for pid, row in t.iterrows():
            vals = [_parse(row[s]) for s in SCENARIOS]
            if vals[1] == MIDPOINT:
                if not all(isinstance(v, float) for v in (vals[0], vals[2])):
                    problems.append(f"{pid}: 'midpoint' needs numeric low and high")
                    continue
                vals[1] = (vals[0] + vals[2]) / 2
            if any(v is None for v in vals):
                problems.append(f"{pid}: blank low/central/high value")
            elif all(isinstance(v, float) for v in vals) and not vals[0] <= vals[1] <= vals[2]:
                problems.append(f"{pid}: values must satisfy low <= central <= high, got {vals}")
            if row["distribution"].strip() not in DISTRIBUTIONS:
                problems.append(f"{pid}: unknown distribution {row['distribution']!r}")
            basis = row["price_basis"].strip()
            if basis and basis != self.analysis_basis and not row["price_index"].strip():
                problems.append(f"{pid}: price_basis {basis} needs a price_index")
        sched = self.schedules
        dup_sched = sched.duplicated(["schedule", "fiscal_year"])
        if dup_sched.any():
            problems.append(f"duplicate schedule rows: {sched[dup_sched].values.tolist()}")
        out_of_range = sched[list(SCENARIOS)].lt(0).any(axis=1) | sched[list(SCENARIOS)].gt(1).any(axis=1)
        if out_of_range.any():
            problems.append(f"schedule shares outside [0, 1]: {sched[out_of_range].values.tolist()}")
        if problems:
            raise ValueError("Invalid assumptions registry:\n  " + "\n  ".join(problems))

    # ── access ────────────────────────────────────────────────────────────
    @property
    def analysis_basis(self) -> str:
        self._used.add("analysis_price_basis")
        return str(self.table.loc["analysis_price_basis", "central"]).strip()

    @property
    def years(self) -> list[int]:
        first = int(self.value("first_fiscal_year"))
        last = int(self.value("last_fiscal_year"))
        return list(range(first, last + 1))

    def _row(self, pid: str) -> pd.Series:
        if pid not in self.table.index:
            raise KeyError(f"Assumption {pid!r} is not in config/assumptions.csv")
        self._used.add(pid)
        return self.table.loc[pid]

    def value(self, pid: str, scenario: str = "central"):
        """Raw registry value (bool, float or str) for a scenario."""
        if scenario not in SCENARIOS:
            raise ValueError(f"scenario must be one of {SCENARIOS}")
        row = self._row(pid)
        v = _parse(row[scenario])
        if v == MIDPOINT:
            v = (_parse(row["low"]) + _parse(row["high"])) / 2
        return v

    def num(self, pid: str, scenario: str = "central") -> float:
        v = self.value(pid, scenario)
        if not isinstance(v, float):
            raise TypeError(f"Assumption {pid!r} is not numeric: {v!r}")
        return v

    def share(self, pid: str, scenario: str = "central") -> float:
        v = self.num(pid, scenario)
        if not 0 <= v <= 1:
            raise ValueError(f"{pid} must be a share in [0, 1]; got {v}")
        return v

    def text(self, pid: str, scenario: str = "central") -> str:
        v = self.value(pid, scenario)
        if isinstance(v, float) and v.is_integer():  # codes and years such as 2002 or 611003
            return str(int(v))
        return str(v)

    def items(self, pid: str, scenario: str = "central") -> list[str]:
        return [s.strip() for s in self.text(pid, scenario).split(";") if s.strip()]

    def usd(self, pid: str, scenario: str = "central") -> float:
        """Monetary value converted to the analysis price basis."""
        row = self._row(pid)
        value = self.num(pid, scenario)
        basis, index = row["price_basis"].strip(), row["price_index"].strip()
        if not basis or basis == self.analysis_basis:
            return value
        return value * self.prices.factor(index, basis, self.analysis_basis)

    def price_factor(self, pid: str) -> float:
        """The conversion factor :meth:`usd` applies to ``pid`` (1 if none)."""
        row = self._row(pid)
        basis, index = row["price_basis"].strip(), row["price_index"].strip()
        if not basis or basis == self.analysis_basis:
            return 1.0
        return self.prices.factor(index, basis, self.analysis_basis)

    def draw(self, pid: str, rng: np.random.Generator, n: int) -> np.ndarray:
        """Monte Carlo draws for a parameter with a ``distribution``."""
        kind = self._row(pid)["distribution"].strip()
        lo, mode, hi = (self.num(pid, s) for s in SCENARIOS)
        if kind == "uniform":
            return rng.uniform(lo, hi, n)
        if kind == "triangular":
            return rng.triangular(lo, mode, hi, n)
        raise ValueError(f"Assumption {pid!r} has no sampling distribution")

    def schedule(self, name: str, scenario: str = "central") -> dict[int, float]:
        """Implementation shares by fiscal year; must cover the full horizon."""
        rows = self.schedules[self.schedules["schedule"].eq(name)]
        if rows.empty:
            raise KeyError(f"Schedule {name!r} is not in config/schedules.csv")
        self._used.add(f"schedule:{name}")
        out = dict(zip(rows["fiscal_year"].astype(int), rows[scenario].astype(float)))
        missing = [y for y in self.years if y not in out]
        if missing:
            raise ValueError(f"Schedule {name!r} is missing fiscal years {missing}")
        return {y: out[y] for y in self.years}

    # ── housekeeping ──────────────────────────────────────────────────────
    def unused(self) -> list[str]:
        ids = set(self.table.index) | {f"schedule:{s}" for s in self.schedules["schedule"].unique()}
        return sorted(ids - self._used)

    def final_checks(self) -> pd.DataFrame:
        """Rows whose status starts with ``placeholder``: values to confirm before publication.
        Every run lists them (console and key_results.md)."""
        t = self.table
        flagged = t[t["status"].str.strip().str.lower().str.startswith("placeholder")]
        return flagged.reset_index(drop=True)[["id", "description", "central", "status"]]

    def register(self) -> pd.DataFrame:
        """The registry as a report table (central 'midpoint' resolved)."""
        used = set(self._used)  # reading the register does not count as use
        out = self.table.reset_index(drop=True).copy()
        out["central (resolved)"] = [self.value(i, "central") for i in out["id"]]
        self._used = used
        return out
