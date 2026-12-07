"""Run the gold-layer checks, resolve supersession, and publish clean tables.

    python -m quality.run_checks --demo --out gold_demo        # generate demo gold, check, publish
    python -m quality.run_checks --gold D:/gold_export --out D:/gold_clean

Outputs in ``--out``:
* ``published/``: the gold tables with rows that failed row-level checks removed
  (duplicates collapsed, unreadable quantities and dates dropped), plus
  ``gld_supersession_chain``; this is what downstream projects should read,
* ``quarantine/``: every removed row, with the check that removed it,
* ``quality_report.json``: every check, pass or fail, with counts and examples.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import pandas as pd

from quality import checks, supersession
from quality.demo import generate


def _read(folder: Path, name: str) -> pd.DataFrame | None:
    for ext, reader in ((".parquet", pd.read_parquet), (".csv", lambda p: pd.read_csv(p, dtype=str))):
        p = folder / f"{name}{ext}"
        if p.exists():
            return reader(p)
    return None


def clean_orders(orders: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Remove rows that would corrupt demand; return (clean, quarantined with reasons)."""
    reasons = pd.Series("", index=orders.index)
    dup = orders.duplicated(subset=["Sales_Document", "Material"], keep="first")
    reasons[dup] += "duplicate line; "
    qty = checks.number(orders["Order_Quantity_Item"])
    reasons[qty.isna() | (qty < 0)] += "quantity not a number >= 0; "
    dates = pd.to_datetime(orders["Document_Date"], errors="coerce")
    reasons[dates.isna()] += "unreadable date; "
    bad = reasons != ""
    return orders[~bad].copy(), orders[bad].assign(quarantine_reason=reasons[bad].str.rstrip("; "))


def main(argv: list[str] | None = None) -> dict:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--gold", type=Path, help="folder of exported gold tables")
    parser.add_argument("--demo", action="store_true", help="generate demo gold tables with planted defects")
    parser.add_argument("--out", type=Path, default=Path("gold_out"))
    args = parser.parse_args(argv)

    if args.demo:
        tables = generate()
    else:
        tables = {
            n: t
            for n in ("dealers", "gld_mc_spareparts_orders", "gld_stock_position", "gld_unit_sales")
            if (t := _read(args.gold, n)) is not None
        }
    results: list[checks.CheckResult] = []
    orders, stock, sales = (tables.get(n) for n in ("gld_mc_spareparts_orders", "gld_stock_position", "gld_unit_sales"))
    if orders is not None:
        results += checks.check_orders(orders, tables.get("dealers"))
    if stock is not None:
        results += checks.check_stock_position(stock)
    if sales is not None:
        results += checks.check_unit_sales(sales)

    published, quarantine = args.out / "published", args.out / "quarantine"
    published.mkdir(parents=True, exist_ok=True)
    quarantine.mkdir(parents=True, exist_ok=True)
    report: dict = {}
    if orders is not None:
        clean, bad = clean_orders(orders)
        clean.to_parquet(published / "gld_mc_spareparts_orders.parquet", index=False)
        bad.to_csv(quarantine / "gld_mc_spareparts_orders.csv", index=False)
        report["orders_quarantined"] = len(bad)
        results.append(
            checks.row_count_reconciles({"exported": len(orders), "published": len(clean)}, "gld_mc_spareparts_orders")
        )
    if stock is not None:
        chain, chain_report = supersession.resolve(stock)
        chain.to_parquet(published / "gld_supersession_chain.parquet", index=False)
        report["supersession"] = chain_report
        # Publish one row per material: the first row wins; duplicates are in the report.
        stock.drop_duplicates("Material").to_parquet(published / "gld_stock_position.parquet", index=False)
    if sales is not None:
        sales.drop_duplicates("VIN").to_parquet(published / "gld_unit_sales.parquet", index=False)
    if "dealers" in tables:
        tables["dealers"].to_parquet(published / "dealers.parquet", index=False)

    report["checks"] = [r.as_dict() for r in results]
    report["summary"] = {
        "checks": len(results),
        "errors": sum(1 for r in results if not r.passed and r.severity == "error"),
        "warnings": sum(1 for r in results if not r.passed and r.severity == "warn"),
    }
    (args.out / "quality_report.json").write_text(json.dumps(report, indent=2, default=str))
    for r in results:
        mark = "PASS" if r.passed else r.severity.upper()
        print(f"{mark:5} {r.table:28} {r.check}  ({r.failed_rows}/{r.total_rows})")
    if "supersession" in report:
        print("supersession:", report["supersession"]["counts"])
    print("published to", published)
    return report


if __name__ == "__main__":
    main()
