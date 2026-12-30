# Automated SQL Guardrails

Production-oriented Natural Language to SQL and automated Excel reporting for SQLite with Python, SQLAlchemy, Google GenAI, and Streamlit. Queries pass static checks, schema validation, and a read-only SQLite authorizer before execution.

## Structure
- `src/` — database setup, read-only authorizer (`database.py`), SQL guardrails and retry loop (`nl_to_sql.py`), hashed JSONL audit telemetry (`query_audit.py`), CSV import (`csv_importer.py`), hardened Excel reporting (`excel_hardening.py`, `excel_reporter.py`), and Streamlit UI (`web_app.py`)
- `data/` — local SQLite DB and sample inputs (ignored by git)
- `outputs/` — generated Excel reports, cached questions, and `query_audit.jsonl` (ignored by git)
- `tests/` — 71 pytest tests covering guardrails, CTE aliases, joins, `LIMIT` clamping, retries, audit logs, and Excel hardening

## Workflow
1. Initialize and seed the local SQLite database, or import CSVs with encoding fallbacks (`utf-8-sig`, `utf-8`, `cp1252`, `latin-1`).
2. Translate a natural-language question into a `SELECT`-only SQL query validated against live schema introspection, CTE aliases, and `LIMIT` clamping (with a 1-retry fallback and read-only authorizer).
3. Execute through `_run_guarded_sql`, log hashed telemetry to `outputs/query_audit.jsonl`, and export hardened Excel workbooks to `outputs/`.

## Setup & Verification
```bash
git clone [https://github.com/Joeskout/Automated-SQL-Guardrails.git](https://github.com/Joeskout/Automated-SQL-Guardrails.git)
cd Automated-SQL-Guardrails
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
streamlit run src/web_app.py
