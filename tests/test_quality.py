import pandas as pd

from quality import checks, supersession
from quality.run_checks import clean_orders, main


def orders(**over):
    base = {
        "Sales_Document": ["1", "2", "3"],
        "Material": ["A", "B", "C"],
        "Order_Quantity_Item": ["1,500", "2", "3"],
        "Sales_Type": ["Sale", "Credit", "Returned"],
        "Sold-to_Party": ["D1", "D1", "D2"],
        "Document_Date": ["2026-01-05", "2026-02-01", "2026-03-01"],
    }
    base.update(over)
    return pd.DataFrame(base)


def failed(results, fragment):
    return next(r for r in results if fragment in r.check).failed_rows


def test_clean_orders_pass_every_check():
    res = checks.check_orders(orders(), pd.DataFrame({"Dealer_Code": ["D1", "D2"]}))
    assert all(r.passed for r in res), [r.check for r in res if not r.passed]


def test_each_defect_is_caught_with_examples():
    bad = orders(
        Sales_Document=["1", "1", "3"],
        Material=["A", "A", "C"],
        Order_Quantity_Item=["1", "-2", "x"],
        Sales_Type=["Sale", "Refund", "Sale"],
        Document_Date=["2026-01-05", "2026-13-01", "2026-03-01"],
    )
    res = checks.check_orders(bad, pd.DataFrame({"Dealer_Code": ["D1"]}))
    assert failed(res, "is unique") == 2
    assert failed(res, "Sales_Type in") == 1
    assert failed(res, "number >= 0") == 2
    assert failed(res, "is a date") == 1
    dealer = next(r for r in res if "found in dealers" in r.check)
    assert dealer.failed_rows == 1 and dealer.severity == "error"  # 67% matched: a broken join
    assert dealer.examples == [{"Sold-to_Party": "D2"}]


def test_missing_columns_stop_the_table_checks():
    res = checks.check_orders(pd.DataFrame({"Material": ["A"]}))
    assert len(res) == 1 and not res[0].passed


def test_row_count_reconciliation_flags_losses_and_fan_out():
    assert checks.row_count_reconciles({"bronze": 100, "silver": 99, "gold": 99}, "t").passed
    assert not checks.row_count_reconciles({"bronze": 100, "silver": 90}, "t").passed  # 10% lost
    assert not checks.row_count_reconciles({"silver": 100, "gold": 104}, "t").passed  # join fan-out


def test_clean_orders_quarantines_with_reasons():
    df = pd.concat([orders(), orders().iloc[[0]]], ignore_index=True)
    df.loc[1, "Order_Quantity_Item"] = "-1"
    clean, bad = clean_orders(df)
    assert len(clean) == 2 and len(bad) == 2
    assert set(bad["quarantine_reason"]) == {"duplicate line", "quantity not a number >= 0"}


def chain_table(rows):
    return pd.DataFrame(rows, columns=["Material", "Latest_SS", "1st_Supersede", "2nd_Supersede"])


def test_supersession_resolves_multi_step_chains():
    t = chain_table([["C", "C", "A", "B"]])  # A -> B -> C
    out, rep = supersession.resolve(t)
    res = out.set_index("Material")
    assert res.loc["A", "Latest_resolved"] == "C" and res.loc["A", "steps"] == 2
    assert res.loc["C", "steps"] == 0
    assert rep["counts"] == {"loops": 0, "conflicts": 0, "disagreements": 0, "dangling": 0}


def test_supersession_reports_loops_and_conflicts():
    t = chain_table([["A", "B", None, None], ["B", "A", None, None], ["C", "C", "X", None], ["D", "D", "X", None]])
    out, rep = supersession.resolve(t)
    res = out.set_index("Material")
    assert res.loc["A", "status"] == "loop" and pd.isna(res.loc["A", "Latest_resolved"])
    assert res.loc["X", "status"] == "conflict"
    assert rep["counts"]["loops"] == 1 and rep["counts"]["conflicts"] == 1


def test_demo_end_to_end_catches_every_planted_defect(tmp_path):
    rep = main(["--demo", "--out", str(tmp_path)])
    assert rep["orders_quarantined"] == 17  # 15 duplicates, 1 negative, 1 bad date
    assert rep["supersession"]["counts"]["loops"] == 1
    assert rep["supersession"]["counts"]["conflicts"] == 1
    published = pd.read_parquet(tmp_path / "published" / "gld_mc_spareparts_orders.parquet")
    assert not published.duplicated(["Sales_Document", "Material"]).any()
    assert (tmp_path / "published" / "gld_supersession_chain.parquet").exists()
