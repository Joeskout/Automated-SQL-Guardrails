import os
import random
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pandas as pd
import streamlit as st
from dotenv import load_dotenv

from src.csv_importer import import_csv_to_sqlite, sanitize_identifier
from src.database import PROJECT_ROOT, get_engine, init_db
from src.excel_reporter import build_excel_report
from src.insights import generate_insights
from src.nl_to_sql import generate_and_run_sql
from src.question_generator import (
    build_rule_based_questions,
    generate_ai_questions,
    inspect_schema,
    load_cached_questions,
    schema_fingerprint,
)

load_dotenv()

st.set_page_config(
    page_title="NL-to-SQL & Automated Insights",
    page_icon="📊",
    layout="wide",
)

st.title("NL-to-SQL & Automated Excel Insights")
st.caption("Read-only SQLite guardrails, structured Gemini insights, and executive 4-tab Excel exports.")


def sanitize_identifier(raw: str, fallback: str) -> str:
    cleaned = re.sub(r"[^0-9a-zA-Z_]+", "_", raw.strip().lower()).strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    return cleaned


def _sanitize_columns(columns: list[object]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    for idx, col in enumerate(columns):
        base = sanitize_identifier(str(col), f"col_{idx}")
        count = seen.get(base, 0) + 1
        seen[base] = count
        result.append(base if count == 1 else f"{base}_{count}")
    return result


def import_csv_to_sqlite(
    uploaded_file,
    target_db_rel: str,
    table_name_raw: str,
    if_exists: str = "replace",
) -> tuple[Path, str, int, int]:
    df = pd.read_csv(uploaded_file)
    if df.empty:
        raise ValueError("Uploaded CSV has no rows.")

    df.columns = _sanitize_columns(list(df.columns))
    table_name = sanitize_identifier(table_name_raw or Path(uploaded_file.name).stem, "imported_table")

    db_path = (PROJECT_ROOT / target_db_rel).resolve()
    data_root = (PROJECT_ROOT / "data").resolve()
    if data_root not in db_path.parents and db_path.parent != data_root:
        raise ValueError("Target database must stay inside data/.")
    if db_path.suffix != ".db":
        db_path = db_path.with_suffix(".db")
    db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = get_engine(f"sqlite:///{db_path}", read_only=False)
    df.to_sql(table_name, engine, if_exists=if_exists, index=False)
    return db_path, table_name, len(df), len(df.columns)


data_dir = PROJECT_ROOT / "data"
data_dir.mkdir(parents=True, exist_ok=True)
db_files = sorted(str(p.relative_to(PROJECT_ROOT)) for p in data_dir.glob("*.db"))
if not db_files:
    db_files = ["data/ecommerce.db"]

if "selected_question" not in st.session_state:
    st.session_state.selected_question = ""
if "active_db" in st.session_state and st.session_state.active_db not in db_files:
    del st.session_state["active_db"]

with st.sidebar:
    st.header("Database & Controls")
    selected_db = st.selectbox(
        "SQLite Database",
        db_files,
        key="active_db",
        index=0,
    )
    db_url = f"sqlite:///{PROJECT_ROOT / selected_db}"
    max_rows = st.slider("Max rows", min_value=25, max_value=1000, value=250, step=25)

    if st.button("Seed Sample E-Commerce DB", use_container_width=True):
        db_path = init_db(seed=True)
        st.success(f"Ready: {db_path.name}")

    with st.expander("Import CSV to SQLite", expanded=False):
        uploaded_csv = st.file_uploader("Choose CSV file", type=["csv"])
        default_table = Path(uploaded_csv.name).stem if uploaded_csv else "imported_data"
        table_name_input = st.text_input("Table name", value=default_table)
        target_mode = st.radio(
            "Destination DB",
            ["Active DB", "New DB in data/"],
            horizontal=True,
        )
        new_db_name = "data/custom_imports.db"
        if target_mode == "New DB in data/":
            raw_db_name = st.text_input("New DB filename", value="custom_imports.db")
            clean_stem = sanitize_identifier(Path(raw_db_name).stem, "custom_imports")
            new_db_name = f"data/{clean_stem}.db"

        if_exists_mode = st.selectbox("If table exists", ["replace", "append"], index=0)

        if st.button("Import CSV", use_container_width=True, disabled=uploaded_csv is None):
            try:
                dest_path = selected_db if target_mode == "Active DB" else new_db_name
                saved_path, saved_table, row_count, col_count = import_csv_to_sqlite(
                    uploaded_csv,
                    target_db_rel=dest_path,
                    table_name_raw=table_name_input,
                    if_exists=if_exists_mode,
                )
                st.session_state.active_db = str(saved_path.relative_to(PROJECT_ROOT))
                st.session_state.selected_question = f"Row count and top 10 records in {saved_table}"
                st.success(f"Imported {row_count} rows × {col_count} cols into `{saved_table}`.")
                st.rerun()
            except Exception as exc:
                st.error(f"CSV import failed: {exc}")

    st.divider()
    st.subheader("Sample Questions")

    schema_map = inspect_schema(db_url)
    fingerprint = schema_fingerprint(schema_map)
    cached_bank = load_cached_questions(fingerprint)

    if cached_bank:
        grouped_questions = cached_bank
        st.caption("Source: AI schema bank (cached)")
    else:
        grouped_questions = build_rule_based_questions(schema_map)
        st.caption("Source: Column-aware rules (instant)")

    btn_col1, btn_col2 = st.columns(2)
    with btn_col1:
        gen_clicked = st.button(
            "Refresh AI" if cached_bank else "AI from Schema",
            use_container_width=True,
        )
    with btn_col2:
        all_questions = [q for qs in grouped_questions.values() for q in qs]
        if st.button("Shuffle", use_container_width=True, disabled=not all_questions):
            candidates = [q for q in all_questions if q != st.session_state.selected_question] or all_questions
            st.session_state.selected_question = random.choice(candidates)
            st.rerun()

    if gen_clicked:
        with st.spinner("Generating schema-aware questions..."):
            try:
                grouped_questions, _ = generate_ai_questions(db_url, force_refresh=bool(cached_bank))
                st.session_state.selected_question = grouped_questions["Overview"][0]
                st.rerun()
            except Exception as exc:
                st.warning(f"Kept rule-based questions ({exc})")

    for category, questions in grouped_questions.items():
        with st.expander(category, expanded=(category == "Overview")):
            for idx, q in enumerate(questions):
                if st.button(q, key=f"q_{fingerprint}_{category}_{idx}", use_container_width=True):
                    st.session_state.selected_question = q

question = st.text_input(
    "Ask a question about your data",
    key="selected_question",
    placeholder="Pick a sample question from the left, click Shuffle, or type your own...",
)

if st.button("Run Analysis", type="primary", disabled=not question.strip()):
    with st.spinner("Generating read-only SQL, computing stats, and building workbook..."):
        try:
            sql, explanation, df, retries = generate_and_run_sql(
                question.strip(),
                db_url=db_url,
                max_rows=max_rows,
            )
            insights = generate_insights(question.strip(), sql, df)
            out_dir = Path(os.getenv("OUTPUT_DIR", "outputs"))
            report_path = build_excel_report(
                question.strip(),
                sql,
                explanation,
                df,
                insights,
                out_dir=out_dir,
            )
        except Exception as exc:
            st.error(f"Analysis failed: {exc}")
            st.stop()

    st.subheader("Executive Summary")
    st.write(insights.executive_summary)

    col1, col2 = st.columns(2)
    with col1:
        st.markdown("**Key Takeaways**")
        for item in insights.key_takeaways:
            st.markdown(f"- {item}")
    with col2:
        st.markdown("**Anomalies & Risks**")
        for item in insights.anomalies_or_risks:
            st.markdown(f"- {item}")

    st.subheader("Results & Chart")
    numeric_cols = df.select_dtypes(include="number").columns.tolist()
    if len(df) > 1 and numeric_cols:
        st.bar_chart(df.set_index(df.columns[0])[numeric_cols[:2]])

    st.dataframe(df, use_container_width=True)

    with st.expander("SQL Audit & Guardrails"):
        st.caption(f"Retries: {retries}  |  Rows: {len(df)}")
        st.write(explanation)
        st.code(sql, language="sql")

    report_bytes = Path(report_path).read_bytes()
    st.download_button(
        label="Download 4-Tab Excel Report (.xlsx)",
        data=report_bytes,
        file_name=Path(report_path).name,
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )
