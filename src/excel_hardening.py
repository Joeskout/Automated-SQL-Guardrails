import math
import re
from typing import Any

import pandas as pd

_FORMULA_PREFIX_RE = re.compile(r"^[\s\u0000-\u001f]*[=+\-@\t\r]")

def sanitize_excel_cell(value: Any) -> Any:
    """Prevent spreadsheet formula injection while preserving numbers and Nones."""
    if value is None:
        return None
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return None
    if isinstance(value, (int, float, bool)):
        return value

    text = str(value).replace("\r\n", "\n").replace("\r", "\n")
    if _FORMULA_PREFIX_RE.match(text):
        return "'" + text
    return text

def format_sql_for_audit(sql: str, max_chars: int = 15000) -> tuple[str, int]:
    """Normalize SQL formatting and return (text, estimated_row_height)."""
    cleaned = (sql or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not cleaned:
        cleaned = "-- No SQL recorded"
    if len(cleaned) > max_chars:
        cleaned = cleaned[:max_chars].rstrip() + "\n-- [truncated for Excel cell limit]"

    wrapped_lines = 0
    for line in cleaned.split("\n"):
        wrapped_lines += max(1, math.ceil(len(line) / 96))

    row_height = min(420, max(28, wrapped_lines * 15 + 12))
    return cleaned, row_height

def prepare_chart_frame(df: pd.DataFrame, max_rows: int = 25) -> tuple[pd.DataFrame, str | None, list[str]]:
    """Return a safe (chart_df, category_col, numeric_cols) tuple for OpenPyXL."""
    if df is None or df.empty or len(df) < 2 or len(df.columns) < 2:
        return pd.DataFrame(), None, []

    numeric_cols: list[str] = []
    coerced = df.copy()
    for col in coerced.columns:
        series = pd.to_numeric(coerced[col], errors="coerce")
        valid_ratio = series.notna().mean()
        if valid_ratio >= 0.8 and series.notna().sum() >= 2:
            coerced[col] = series.where(series.apply(lambda v: pd.isna(v) or math.isfinite(float(v))), None)
            numeric_cols.append(str(col))

    if not numeric_cols:
        return pd.DataFrame(), None, []

    non_numeric_cols = [str(c) for c in coerced.columns if str(c) not in numeric_cols]
    category_col = non_numeric_cols[0] if non_numeric_cols else str(coerced.columns[0])

    selected_cols = ([category_col] if category_col not in numeric_cols else []) + numeric_cols[:2]
    chart_df = coerced[selected_cols].head(max_rows).copy()
    chart_df[category_col] = chart_df[category_col].fillna("(blank)").astype(str).str.slice(0, 40)

    # Drop rows where all plotted numeric values are missing
    plotted_numeric = [c for c in selected_cols if c != category_col]
    if not plotted_numeric:
        plotted_numeric = numeric_cols[:1]
    chart_df = chart_df.dropna(how="all", subset=plotted_numeric)

    if len(chart_df) < 2:
        return pd.DataFrame(), None, []

    return chart_df, category_col, plotted_numeric

import re


import re

_INVALID_SHEET_CHARS = re.compile(r"[:\\/?*\[\]]")


def sanitize_excel_sheet_name(
    name: str,
    existing_names: set[str] | list[str] | None = None,
    fallback: str = "Sheet",
) -> str:
    cleaned = _INVALID_SHEET_CHARS.sub(" ", str(name or ""))
    cleaned = " ".join(cleaned.split()).strip("'")
    base = cleaned[:31].strip().strip("'") or fallback[:31]

    taken = set(existing_names or ())
    if base not in taken:
        return base

    candidate = base
    counter = 2
    while candidate in taken:
        suffix = f"_{counter}"
        candidate = f"{base[: 31 - len(suffix)]}{suffix}"
        counter += 1
    return candidate
