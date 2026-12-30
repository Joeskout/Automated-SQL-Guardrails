import pandas as pd
from openpyxl import load_workbook

from src.excel_reporter import build_excel_report


class _DummyInsights:
    executive_summary = "=SUM(1,1) summary check"
    key_takeaways = ["+cmd takeaway", "Steady revenue"]
    anomalies_or_risks = ["-10% margin outlier"]


def test_build_excel_report_four_tabs_empty_and_formula_safe(tmp_path):
    empty_df = pd.DataFrame()
    out_empty = build_excel_report(
        "Empty query",
        "SELECT 1 WHERE 0",
        "No rows",
        empty_df,
        _DummyInsights(),
        out_dir=tmp_path,
    )
    wb_empty = load_workbook(out_empty)
    assert {"Executive Summary", "Query Data", "Visualizations", "SQL Audit"}.issubset(set(wb_empty.sheetnames))

    df = pd.DataFrame(
        {
            "category": ["=EVIL", "Books", "Games"],
            "sales": [100.0, 250.0, 175.0],
        }
    )
    out_path = build_excel_report(
        "Top categories",
        "SELECT category, sales FROM t",
        "Read-only aggregate",
        df,
        _DummyInsights(),
        out_dir=tmp_path,
    )
    wb = load_workbook(out_path)
    assert {"Executive Summary", "Query Data", "Visualizations", "SQL Audit"}.issubset(set(wb.sheetnames))

    all_values = [
        cell.value
        for ws in wb.worksheets
        for row in ws.iter_rows()
        for cell in row
        if isinstance(cell.value, str)
    ]
    assert "=EVIL" not in all_values
    assert "=SUM(1,1) summary check" not in all_values


def test_sanitize_excel_sheet_name_length_chars_and_collisions():
    from src.excel_hardening import sanitize_excel_sheet_name

    # Strips Excel-forbidden characters (\ / ? * : [ ]) and enforces the 31-char limit
    dirty = "Q1/Q2: Sales*Report? [Final]\\v1"
    cleaned = sanitize_excel_sheet_name(dirty)
    assert len(cleaned) <= 31
    for bad_char in [":", "\\", "/", "?", "*", "[", "]"]:
        assert bad_char not in cleaned

    # Deduplicates collisions while keeping names within 31 characters
    existing = {"Executive Summary", "Query Data", "Query Data_2"}
    deduped = sanitize_excel_sheet_name("Query Data", existing_names=existing)
    assert deduped == "Query Data_3"
    assert len(deduped) <= 31

    # Falls back cleanly on empty or punctuation-only names
    assert sanitize_excel_sheet_name("   ", fallback="Fallback") == "Fallback"
    assert sanitize_excel_sheet_name(":::///???", fallback="Fallback") == "Fallback"
