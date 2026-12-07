"""Data-quality checks for the gold layer, written once and run anywhere.

The checks take pandas DataFrames, so the same code runs:
* locally on gold tables exported as Parquet or CSV (``python -m quality.run_checks``),
* in Databricks, on ``spark.table(...).toPandas()`` (see ``3_quality/quality_checks.py``),
* in the tests, on small tables with planted defects.

Each check returns a ``CheckResult`` with a severity. ``error`` means downstream models
must not use the table as is; ``warn`` means a person should look. Every result says how
many rows failed and shows a few examples, so a failed check is something to act on,
not just a red light.
"""

from __future__ import annotations

from dataclasses import dataclass, field

import pandas as pd

ORDER_SALES_TYPES = {"Sale", "Credit", "Cash", "Returned"}


@dataclass
class CheckResult:
    table: str
    check: str
    severity: str  # "error" or "warn"
    failed_rows: int
    total_rows: int
    examples: list = field(default_factory=list)

    @property
    def passed(self) -> bool:
        return self.failed_rows == 0

    def as_dict(self) -> dict:
        return {
            "table": self.table,
            "check": self.check,
            "severity": self.severity,
            "passed": self.passed,
            "failed_rows": self.failed_rows,
            "total_rows": self.total_rows,
            "examples": self.examples[:5],
        }


def _result(table, check, severity, mask: pd.Series, df: pd.DataFrame, cols) -> CheckResult:
    bad = df[mask]
    return CheckResult(table, check, severity, int(mask.sum()), len(df), bad[cols].head(5).to_dict(orient="records"))


def number(s: pd.Series) -> pd.Series:
    """SAP exports format numbers as text with thousands separators ("1,500")."""
    return pd.to_numeric(s.astype(str).str.replace(",", "", regex=False), errors="coerce")


def required_columns(df: pd.DataFrame, table: str, cols: list[str]) -> CheckResult:
    missing = [c for c in cols if c not in df.columns]
    return CheckResult(
        table, f"required columns present: {cols}", "error", len(missing), len(cols), [{"missing": m} for m in missing]
    )


def not_null(df: pd.DataFrame, table: str, cols: list[str]) -> list[CheckResult]:
    out = []
    for c in cols:
        if c in df:
            blank = df[c].isna() | df[c].astype(str).str.strip().isin(["", "nan", "None"])
            out.append(_result(table, f"{c} is never empty", "error", blank, df, [c]))
    return out


def unique_key(df: pd.DataFrame, table: str, key: list[str]) -> CheckResult:
    dup = df.duplicated(subset=key, keep=False)
    return _result(table, f"key {key} is unique", "error", dup, df, key)


def in_set(df: pd.DataFrame, table: str, col: str, allowed: set[str]) -> CheckResult:
    bad = ~df[col].isin(allowed)
    return _result(table, f"{col} in {sorted(allowed)}", "error", bad, df, [col])


def non_negative(df: pd.DataFrame, table: str, col: str) -> CheckResult:
    v = number(df[col])
    return _result(table, f"{col} is a number >= 0", "error", v.isna() | (v < 0), df, [col])


def valid_dates(df: pd.DataFrame, table: str, col: str, earliest="2000-01-01", latest=None) -> CheckResult:
    d = pd.to_datetime(df[col], errors="coerce")
    latest = pd.Timestamp(latest) if latest else pd.Timestamp.today() + pd.Timedelta(days=366)
    bad = d.isna() | (d < pd.Timestamp(earliest)) | (d > latest)
    return _result(table, f"{col} is a date between {earliest} and {latest.date()}", "error", bad, df, [col])


def match_rate(
    df: pd.DataFrame, table: str, col: str, reference: pd.Series, ref_name: str, min_rate=0.98
) -> CheckResult:
    """Rows whose ``col`` value is missing from ``reference``. Always reported; it is an
    ``error`` below ``min_rate`` and a ``warn`` above it (a few unknown codes are common,
    many mean a broken join). The gold notebook prints unmatched dealers; this makes it a check."""
    ok = df[col].isin(set(reference.dropna()))
    rate = ok.mean() if len(df) else 1.0
    severity = "warn" if rate >= min_rate else "error"
    return _result(
        table, f"{col} found in {ref_name} ({rate:.1%} matched; error below {min_rate:.0%})", severity, ~ok, df, [col]
    )


def row_count_reconciles(counts: dict[str, int], table: str, allowed_drop: float = 0.02) -> CheckResult:
    """Rows should only fall between layers by the filters the pipeline applies on purpose.

    ``counts`` is e.g. {"bronze": 120_000, "silver": 119_400, "gold": 119_400}. A fall of
    more than ``allowed_drop`` between consecutive layers is flagged: rows silently lost
    in a join or a filter are the most common pipeline bug, and the hardest to notice."""
    layers = list(counts)
    problems = []
    for a, b in zip(layers, layers[1:], strict=False):
        if counts[a] and (counts[a] - counts[b]) / counts[a] > allowed_drop:
            problems.append({"from": a, "to": b, "rows_from": counts[a], "rows_to": counts[b]})
        if counts[b] > counts[a]:
            problems.append({"from": a, "to": b, "fan_out": counts[b] - counts[a]})
    return CheckResult(
        table,
        f"row counts reconcile across layers (drop <= {allowed_drop:.0%}, no fan-out)",
        "error",
        len(problems),
        len(layers) - 1,
        problems,
    )


def check_orders(
    df: pd.DataFrame, dealers: pd.DataFrame | None = None, table="gld_mc_spareparts_orders"
) -> list[CheckResult]:
    cols = ["Sales_Document", "Material", "Order_Quantity_Item", "Sales_Type", "Sold-to_Party", "Document_Date"]
    res = [required_columns(df, table, cols)]
    if not res[0].passed:
        return res
    res += not_null(df, table, ["Sales_Document", "Material", "Document_Date"])
    res.append(unique_key(df, table, ["Sales_Document", "Material"]))
    res.append(in_set(df, table, "Sales_Type", ORDER_SALES_TYPES))
    res.append(non_negative(df, table, "Order_Quantity_Item"))
    res.append(valid_dates(df, table, "Document_Date"))
    if dealers is not None and "Dealer_Code" in dealers:
        res.append(match_rate(df, table, "Sold-to_Party", dealers["Dealer_Code"], "dealers"))
    return res


def check_stock_position(df: pd.DataFrame, table="gld_stock_position") -> list[CheckResult]:
    res = [required_columns(df, table, ["Material", "Latest_SS"])]
    if not res[0].passed:
        return res
    res += not_null(df, table, ["Material"])
    res.append(unique_key(df, table, ["Material"]))
    if "Unrestricted" in df:
        on_hand = df[df["Unrestricted"].notna()]
        res.append(non_negative(on_hand, table, "Unrestricted"))
    return res


def check_unit_sales(df: pd.DataFrame, table="gld_unit_sales") -> list[CheckResult]:
    res = [required_columns(df, table, ["VIN", "Billing_Date", "Model", "SlsVolQty"])]
    if not res[0].passed:
        return res
    res += not_null(df, table, ["VIN", "Model"])
    res.append(unique_key(df, table, ["VIN"]))
    res.append(valid_dates(df, table, "Billing_Date"))
    return res
