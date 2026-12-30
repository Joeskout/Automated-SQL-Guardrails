from datetime import datetime, timezone
from pathlib import Path
import re

import pandas as pd
from openpyxl import Workbook
from openpyxl.chart import BarChart, Reference
from openpyxl.formatting.rule import DataBarRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from src.excel_hardening import (
    format_sql_for_audit,
    prepare_chart_frame,
    sanitize_excel_cell,
)

from src.insights import InsightReport

# Palette
NAVY = "1B365D"
SLATE = "334E68"
ACCENT = "2B6CB0"
ZEBRA = "F4F7FA"
CARD_BG = "EBF3FA"
BORDER_COLOR = "CBD5E1"
WHITE = "FFFFFF"
TEXT_DARK = "1E293B"
TEXT_MUTED = "475569"

THIN_BORDER = Border(
    left=Side(style="thin", color=BORDER_COLOR),
    right=Side(style="thin", color=BORDER_COLOR),
    top=Side(style="thin", color=BORDER_COLOR),
    bottom=Side(style="thin", color=BORDER_COLOR),
)


def _sanitize_cell(value):
    if isinstance(value, str) and value.startswith(("=", "+", "-", "@", "\t", "\r")):
        return "'" + value
    return value


def _detect_number_format(col_name: str) -> str | None:
    name = col_name.lower()
    if any(k in name for k in ("rate", "pct", "percent", "ratio", "margin")):
        return "0.0%"
    if any(k in name for k in ("sales", "revenue", "amount", "price", "profit", "cost", "total_")):
        return "$#,##0.00"
    if any(k in name for k in ("count", "qty", "quantity", "orders", "items", "customers")):
        return "#,##0"
    return None


def _auto_fit_columns(ws, max_width: int = 58, min_width: int = 12) -> None:
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        longest = 0
        for cell in col:
            if cell.value is None:
                continue
            text = str(cell.value)
            longest = max(longest, *(len(line) for line in text.splitlines() or [""]))
        ws.column_dimensions[col_letter].width = max(min_width, min(longest + 4, max_width))


def _style_banner(ws, title: str, subtitle: str, max_col: int = 4) -> None:
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    title_cell = ws.cell(row=1, column=1, value=title)
    title_cell.font = Font(name="Calibri", size=16, bold=True, color=WHITE)
    title_cell.fill = PatternFill("solid", fgColor=NAVY)
    title_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 34

    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=max_col)
    sub_cell = ws.cell(row=2, column=1, value=subtitle)
    sub_cell.font = Font(name="Calibri", size=10, italic=True, color="E2E8F0")
    sub_cell.fill = PatternFill("solid", fgColor=SLATE)
    sub_cell.alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[2].height = 22


def _write_safe_cell(ws, row: int, col: int, value) -> None:
    ws.cell(row=row, column=col, value=sanitize_excel_cell(value))


def build_excel_report(
    question: str,
    sql: str,
    explanation: str,
    df: pd.DataFrame,
    insights: InsightReport,
    out_dir: str | Path = "outputs",
) -> Path:
    out_path = Path(out_dir)
    if not out_path.is_absolute():
        out_path = Path(__file__).resolve().parent.parent / out_path
    out_path.mkdir(parents=True, exist_ok=True)

    slug = re.sub(r"[^a-z0-9]+", "_", question.lower()).strip("_")[:30] or "query"
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    report_path = out_path / f"nl2sql_{slug}_{stamp}.xlsx"

    wb = Workbook()
    header_fill = PatternFill("solid", fgColor=NAVY)
    header_font = Font(name="Calibri", size=11, bold=True, color=WHITE)
    zebra_fill = PatternFill("solid", fgColor=ZEBRA)
    card_fill = PatternFill("solid", fgColor=CARD_BG)

    numeric_cols = df.select_dtypes(include="number").columns.tolist() if not df.empty else []

    # ------------------------------------------------------------------
    # Tab 1: Executive Summary
    # ------------------------------------------------------------------
    ws1 = wb.active
    ws1.title = "Executive Summary"
    ws1.views.sheetView[0].showGridLines = False

    _style_banner(
        ws1,
        "NL-to-SQL Executive Insights Report",
        f"Question: {question}  |  Generated: {datetime.now().strftime('%Y-%m-%d %H:%M')}",
        max_col=4,
    )

    # KPI Cards Row
    kpi_items = [("Rows Returned", f"{len(df):,}")]
    if numeric_cols:
        primary_col = numeric_cols[0]
        fmt = _detect_number_format(primary_col)
        total_val = df[primary_col].sum()
        avg_val = df[primary_col].mean()
        if fmt == "$#,##0.00":
            kpi_items.append((f"Total {primary_col}", f"${total_val:,.2f}"))
            kpi_items.append((f"Avg {primary_col}", f"${avg_val:,.2f}"))
        elif fmt == "0.0%":
            kpi_items.append((f"Avg {primary_col}", f"{avg_val * 100:.1f}%"))
            kpi_items.append((f"Max {primary_col}", f"{df[primary_col].max() * 100:.1f}%"))
        else:
            kpi_items.append((f"Total {primary_col}", f"{total_val:,.2f}"))
            kpi_items.append((f"Avg {primary_col}", f"{avg_val:,.2f}"))
    else:
        kpi_items.extend([("Numeric Columns", "0"), ("Status", "Data Ready")])

    if not df.empty:
        kpi_items.append(("Top Record", str(df.iloc[0, 0])[:24]))

    ws1.row_dimensions[4].height = 18
    ws1.row_dimensions[5].height = 30
    for idx, (label, val) in enumerate(kpi_items[:4], start=1):
        lbl_cell = ws1.cell(row=4, column=idx, value=label.upper())
        lbl_cell.font = Font(name="Calibri", size=9, bold=True, color=TEXT_MUTED)
        lbl_cell.fill = card_fill
        lbl_cell.alignment = Alignment(horizontal="center", vertical="center")
        lbl_cell.border = Border(
            top=Side(style="medium", color=ACCENT),
            left=Side(style="thin", color=BORDER_COLOR),
            right=Side(style="thin", color=BORDER_COLOR),
        )

        val_cell = ws1.cell(row=5, column=idx, value=_sanitize_cell(val))
        val_cell.font = Font(name="Calibri", size=14, bold=True, color=NAVY)
        val_cell.fill = card_fill
        val_cell.alignment = Alignment(horizontal="center", vertical="center")
        val_cell.border = Border(
            bottom=Side(style="thin", color=BORDER_COLOR),
            left=Side(style="thin", color=BORDER_COLOR),
            right=Side(style="thin", color=BORDER_COLOR),
        )

    # Narrative Section
    cur_row = 7
    def _add_section(title: str, items: list[str], fill_hex: str = ZEBRA):
        nonlocal cur_row
        ws1.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=4)
        sec = ws1.cell(row=cur_row, column=1, value=title)
        sec.font = Font(name="Calibri", size=11, bold=True, color=WHITE)
        sec.fill = PatternFill("solid", fgColor=SLATE)
        sec.alignment = Alignment(horizontal="left", vertical="center", indent=1)
        ws1.row_dimensions[cur_row].height = 24
        cur_row += 1

        for item in items:
            ws1.merge_cells(start_row=cur_row, start_column=1, end_row=cur_row, end_column=4)
            body = ws1.cell(row=cur_row, column=1, value=_sanitize_cell(item))
            body.font = Font(name="Calibri", size=10.5, color=TEXT_DARK)
            body.fill = PatternFill("solid", fgColor=fill_hex)
            body.alignment = Alignment(horizontal="left", vertical="center", wrap_text=True, indent=1)
            for c in range(1, 5):
                ws1.cell(row=cur_row, column=c).border = THIN_BORDER
            ws1.row_dimensions[cur_row].height = max(24, min(72, int(len(item) / 85 + 1) * 18))
            cur_row += 1
        cur_row += 1

    _add_section("EXECUTIVE SUMMARY", [insights.executive_summary], fill_hex=WHITE)
    _add_section("KEY TAKEAWAYS", [f"•  {t}" for t in insights.key_takeaways])
    _add_section("ANOMALIES & RISKS", [f"•  {a}" for a in insights.anomalies_or_risks], fill_hex="FFF7ED")

    for col_idx in range(1, 5):
        ws1.column_dimensions[get_column_letter(col_idx)].width = 28

    # ------------------------------------------------------------------
    # Tab 2: Query Data
    # ------------------------------------------------------------------
    ws2 = wb.create_sheet("Query Data")
    if not df.empty:
        ws2.append([_sanitize_cell(col) for col in df.columns])
        for cell in ws2[1]:
            cell.fill = header_fill
            cell.font = header_font
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = THIN_BORDER
        ws2.row_dimensions[1].height = 24

        for r_idx, row in enumerate(df.itertuples(index=False, name=None), start=2):
            for c_idx, val in enumerate(row, start=1):
                cell = ws2.cell(row=r_idx, column=c_idx, value=_sanitize_cell(val))
                cell.font = Font(name="Calibri", size=10, color=TEXT_DARK)
                cell.border = THIN_BORDER
                if r_idx % 2 == 1:
                    cell.fill = zebra_fill

                fmt = _detect_number_format(str(df.columns[c_idx - 1]))
                if fmt and isinstance(val, (int, float)):
                    cell.number_format = fmt

        # Add Data Bars on numeric columns
        for col_name in numeric_cols:
            col_idx = df.columns.get_loc(col_name) + 1
            col_letter = get_column_letter(col_idx)
            cell_range = f"{col_letter}2:{col_letter}{len(df) + 1}"
            ws2.conditional_formatting.add(
                cell_range,
                DataBarRule(start_type="min", end_type="max", color="63B3ED"),
            )

        ws2.freeze_panes = "A2"
        ws2.auto_filter.ref = f"A1:{get_column_letter(len(df.columns))}{len(df) + 1}"
        _auto_fit_columns(ws2)
    else:
        ws2.append(["No rows returned."])

    # ------------------------------------------------------------------
    # Tab 3: Visualizations
    # ------------------------------------------------------------------
    ws3 = wb.create_sheet("Visualizations")
    ws3.views.sheetView[0].showGridLines = False
    _style_banner(ws3, "Visual Analysis", f"Primary metric breakdown for: {question}", max_col=10)

    if len(df) > 1 and numeric_cols:
        num_col = numeric_cols[0]
        num_idx = df.columns.get_loc(num_col) + 1
        max_row = min(len(df) + 1, 16)

        chart_df, _cat_col, _num_cols = prepare_chart_frame(df, max_rows=25)

        if chart_df.empty or not _num_cols:

            _cat_col = None

        chart = BarChart()
        chart.type = "col"
        chart.style = 10
        chart.title = f"{num_col.replace('_', ' ').title()} (Top {max_row - 1})"
        chart.y_axis.title = num_col.replace("_", " ").title()
        chart.x_axis.title = str(df.columns[0]).replace("_", " ").title()
        chart.legend = None

        data_ref = Reference(ws2, min_col=num_idx, min_row=1, max_row=max_row)
        chart.add_data(data_ref, titles_from_data=True)
        if len(df.columns) > 1 and num_idx != 1:
            cats_ref = Reference(ws2, min_col=1, min_row=2, max_row=max_row)
            chart.set_categories(cats_ref)

        chart.series[0].graphicalProperties.solidFill = ACCENT
        chart.width = 24
        chart.height = 13
        ws3.add_chart(chart, "A4")
    else:
        ws3.cell(row=4, column=1, value="Not enough numeric rows to render a chart.")

    # ------------------------------------------------------------------
    # Tab 4: SQL Audit
    # ------------------------------------------------------------------
    ws4 = wb.create_sheet("SQL Audit")
    ws4.views.sheetView[0].showGridLines = False
    _style_banner(ws4, "SQL Audit & Transparency Log", "Verified read-only SELECT execution", max_col=2)

    audit_rows = [
        ("Generated At (UTC)", datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")),
        ("User Question", question),
        ("Plain-English Logic", explanation),
        ("Executed SQL", format_sql_for_audit(sql)[0]),
        ("Rows Returned", f"{len(df):,}"),
    ]
    for r_idx, (label, val) in enumerate(audit_rows, start=4):
        c1 = ws4.cell(row=r_idx, column=1, value=label)
        c1.font = Font(name="Calibri", size=10.5, bold=True, color=NAVY)
        c1.fill = card_fill
        c1.alignment = Alignment(vertical="top", indent=1)
        c1.border = THIN_BORDER

        c2 = ws4.cell(row=r_idx, column=2, value=_sanitize_cell(val))
        c2.font = Font(
            name="Consolas" if label == "Executed SQL" else "Calibri",
            size=10,
            color=TEXT_DARK,
        )
        c2.alignment = Alignment(vertical="top", wrap_text=True)
        c2.border = THIN_BORDER
        ws4.row_dimensions[r_idx].height = 60 if label == "Executed SQL" else 28

    ws4.column_dimensions["A"].width = 24
    ws4.column_dimensions["B"].width = 90

    wb.save(report_path)
    return report_path
