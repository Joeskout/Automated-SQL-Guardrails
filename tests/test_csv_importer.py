import io
import sqlite3

import pytest

import src.csv_importer as csv_importer
from src.csv_importer import import_csv_to_sqlite, sanitize_columns, sanitize_identifier


def test_sanitize_identifier_cleans_names_and_prefixes_digits():
    assert sanitize_identifier("Order Date", "fallback") == "order_date"
    assert sanitize_identifier("Total ($)", "fallback") == "total"
    assert sanitize_identifier("   ", "fallback_tbl") == "fallback_tbl"
    assert sanitize_identifier("2026_sales", "fallback_tbl") == "t_2026_sales"


def test_sanitize_columns_deduplicates_and_handles_blanks():
    cols = ["Revenue ($)", "revenue ($)", "", "Revenue ($)", "1st_col"]
    assert sanitize_columns(cols) == [
        "revenue",
        "revenue_2",
        "col_2",
        "revenue_3",
        "t_1st_col",
    ]


def test_import_csv_to_sqlite_creates_db_and_replaces_or_appends(tmp_path, monkeypatch):
    project_root = tmp_path / "proj"
    (project_root / "data").mkdir(parents=True)
    monkeypatch.setattr(csv_importer, "PROJECT_ROOT", project_root)

    csv_v1 = io.StringIO("Order Date,Total ($),Region\n2026-01-01,100,North\n2026-01-02,200,South\n")
    csv_v1.name = "orders_jan.csv"

    db_path, table_name, rows, cols = import_csv_to_sqlite(
        csv_v1,
        target_db_rel="data/imported.db",
        table_name_raw="Sales Orders!",
        if_exists="replace",
    )

    assert db_path == (project_root / "data/imported.db").resolve()
    assert table_name == "sales_orders"
    assert (rows, cols) == (2, 3)

    csv_v2 = io.StringIO("Order Date,Total ($),Region\n2026-01-03,300,West\n")
    csv_v2.name = "orders_jan.csv"

    _, _, rows_appended, _ = import_csv_to_sqlite(
        csv_v2,
        target_db_rel="data/imported.db",
        table_name_raw="sales_orders",
        if_exists="append",
    )
    assert rows_appended == 1

    with sqlite3.connect(db_path) as conn:
        count = conn.execute("SELECT COUNT(*) FROM sales_orders").fetchone()[0]
        columns = [r[1] for r in conn.execute("PRAGMA table_info(sales_orders)").fetchall()]

    assert count == 3
    assert columns == ["order_date", "total", "region"]


def test_import_csv_to_sqlite_rejects_empty_csv_and_outside_data_dir(tmp_path, monkeypatch):
    project_root = tmp_path / "proj"
    (project_root / "data").mkdir(parents=True)
    monkeypatch.setattr(csv_importer, "PROJECT_ROOT", project_root)

    empty_csv = io.StringIO("a,b\n")
    empty_csv.name = "empty.csv"
    with pytest.raises(ValueError, match="no rows"):
        import_csv_to_sqlite(empty_csv, "data/imported.db", "empty_tbl")

    valid_csv = io.StringIO("a,b\n1,2\n")
    valid_csv.name = "ok.csv"
    with pytest.raises(ValueError, match="inside data/"):
        import_csv_to_sqlite(valid_csv, "../outside.db", "ok_tbl")
