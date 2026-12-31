import math

import pandas as pd

from src.excel_hardening import (
    format_sql_for_audit,
    prepare_chart_frame,
    sanitize_excel_cell,
)


def test_sanitize_excel_cell_blocks_formula_prefixes_and_non_finite_floats():
    assert sanitize_excel_cell("=SUM(A1:A10)") == "'=SUM(A1:A10)"
    assert sanitize_excel_cell(" +cmd|'/C calc'!A0") == "' +cmd|'/C calc'!A0"
    assert sanitize_excel_cell("-10+20") == "'-10+20"
    assert sanitize_excel_cell("@IMPORTXML()") == "'@IMPORTXML()"
    assert sanitize_excel_cell("\t=1+1") == "'\t=1+1"
    assert sanitize_excel_cell("Normal Category") == "Normal Category"
    assert sanitize_excel_cell(123.45) == 123.45
    assert sanitize_excel_cell(float("nan")) is None
    assert sanitize_excel_cell(math.inf) is None


def test_format_sql_for_audit_wraps_long_sql_and_caps_length():
    long_sql = "SELECT " + ", ".join(f"col_{i}" for i in range(4000)) + " FROM big_table"
    formatted, height = format_sql_for_audit(long_sql, max_chars=500)

    assert len(formatted) <= 560
    assert "[truncated for Excel cell limit]" in formatted
    assert 28 <= height <= 420


def test_prepare_chart_frame_handles_empty_and_non_numeric_data():
    empty_df = pd.DataFrame()
    chart_df, cat_col, num_cols = prepare_chart_frame(empty_df)
    assert chart_df.empty and cat_col is None and num_cols == []

    text_only = pd.DataFrame({"region": ["North", "South"], "status": ["Open", "Closed"]})
    chart_df, cat_col, num_cols = prepare_chart_frame(text_only)
    assert chart_df.empty and cat_col is None and num_cols == []


def test_prepare_chart_frame_caps_rows_and_keeps_valid_series():
    df = pd.DataFrame(
        {
            "category": [f"Cat {i}" for i in range(60)],
            "sales": [float(i * 10) for i in range(60)],
            "profit": [float(i * 2) for i in range(60)],
        }
    )
    chart_df, cat_col, num_cols = prepare_chart_frame(df, max_rows=15)

    assert cat_col == "category"
    assert num_cols == ["sales", "profit"]
    assert len(chart_df) == 15
