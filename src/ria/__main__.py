"""Run the RIA cost model: ``python -m ria``.

Runs every provision and cross-cutting component for the low, central and
high scenarios, then writes
  outputs/ria/ria_cost_tables.docx   paste-ready Word tables and figures
  outputs/ria/figures/*.png          the figures as 300-dpi images
  outputs/ria/ria_cost_tables.xlsx   the same tables + ledger, detail, assumptions
  outputs/ria/cost_ledger.csv        every cost line (tidy)
  outputs/ria/key_results.md         headline numbers of this run
  data/cost_benefit/parameters/program_costs.csv   costs for the cost-benefit model
"""

from __future__ import annotations

import argparse
import sys

from . import bridge, model, paths
from .reporting.excel import write_excel
from .reporting.figures import all_figures
from .reporting.summary import write_key_results
from .reporting.tables import Reporter
from .reporting.word import write_word


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out", default=str(paths.OUTPUT_DIR), help="output directory")
    ap.add_argument("--no-bridge", action="store_true", help="do not update the cost-benefit cost file")
    args = ap.parse_args(argv)

    results = model.run()
    reporter = Reporter(results)
    tables = reporter.all()
    out = paths.Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    figures = all_figures(reporter, out / "figures")
    results.ledger.to_csv(out / "cost_ledger.csv", index=False)
    word = write_word(tables, out / "ria_cost_tables.docx",
                      "Regulatory Impact Analysis: Cost Tables",
                      "Child Nutrition Programs: Aligning Program Requirements with the 2025-2030 Dietary "
                      "Guidelines for Americans.", figures=figures)
    excel = write_excel(results, tables, out / "ria_cost_tables.xlsx")
    key = write_key_results(reporter, out / "key_results.md")
    from .reporting import menus
    menu_doc, _ = menus.write(out)
    print(f"Word tables:  {word}\nExcel tables: {excel}\nCost ledger:  {out / 'cost_ledger.csv'}\n"
          f"Key results:  {key}\nSample menus: {menu_doc}")
    if not args.no_bridge:
        print(f"Cost-benefit costs: {bridge.write(results)}")

    totals = results.ledger.groupby("scenario")["cost_usd"].sum().div(1e6)
    print("Five-year undiscounted total ($M): " +
          ", ".join(f"{s} {totals[s]:,.1f}" for s in ("low", "central", "high")))
    checks = results.ctx.A.final_checks()
    if len(checks):
        print("Final checks before publication (placeholder values): "
              + "; ".join(f"{r.id} = {r.central}" for r in checks.itertuples()), file=sys.stderr)
    cba_rows = set(results.ctx.A.table.query("section == 'cost-benefit'")["id"])  # read by the benefit model
    unused = [u for u in results.ctx.A.unused() if u not in cba_rows]
    if unused:
        print(f"Warning: registry entries not used by the model: {unused}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
