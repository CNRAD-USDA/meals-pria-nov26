"""Run the school meal CRA pipeline (steps 1-10) in order.

Usage:
  python -m smcra                 run every step
  python -m smcra --from 3        resume from step 3
  python -m smcra --from 5 --to 7
  python -m smcra --list          list the steps

Each step's log is written to outputs/cost_benefit/logs/<step>.log as well as the console.
Steps 1 needs internet access the first time (NHANES and FPED downloads are
cached in data/cost_benefit/raw/). All dollar values are in October 2026 dollars
(the repository-wide analysis price basis; see smcra.prices).
"""

from __future__ import annotations

import argparse
import importlib
import logging
import sys
import time

from . import config, log
from .log import setup
from .steps import STEPS


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--from", dest="start", type=int, default=1)
    ap.add_argument("--to", dest="stop", type=int, default=len(STEPS))
    ap.add_argument("--list", action="store_true")
    args = ap.parse_args(argv)
    if args.list:
        for i, s in enumerate(STEPS, 1):
            mod = importlib.import_module(f"smcra.steps.{s}")
            print(f"{i:2d}  {s:28s} {mod.__doc__.strip().splitlines()[0]}")
        return 0
    if not (1 <= args.start <= args.stop <= len(STEPS)):
        ap.error(f"--from/--to must satisfy 1 <= from <= to <= {len(STEPS)}")

    config.ensure_dirs()
    setup()
    root = logging.getLogger()
    t0 = time.time()
    for i in range(args.start, args.stop + 1):
        name = STEPS[i - 1]
        fh = logging.FileHandler(config.LOG_DIR / f"{name}.log", mode="w", encoding="utf-8")
        fh.setFormatter(log.formatter())
        root.addHandler(fh)
        logging.info("=" * 70)
        logging.info("[%d/%d] %s", i, len(STEPS), name)
        t = time.time()
        try:
            importlib.import_module(f"smcra.steps.{name}").main()
        except Exception:
            logging.exception("FAILED at step %d (%s). Fix the error and resume with --from %d.",
                              i, name, i)
            return 1
        finally:
            root.removeHandler(fh)
            fh.close()
        logging.info("Step %d done in %.0fs", i, time.time() - t)
    logging.info("Steps %d-%d finished in %.0fs. Tables: outputs/cost_benefit/tables/tables.xlsx; "
                 "figures: outputs/cost_benefit/figures/", args.start, args.stop, time.time() - t0)
    return 0


if __name__ == "__main__":
    sys.exit(main())
