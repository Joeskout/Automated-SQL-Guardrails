# NL-to-SQL & Automated Excel Insights

Local portfolio project built with Python, SQLite, and Excel.

## Structure
- `src/` — database setup, read-only SQL guardrails, NL-to-SQL, insights, Excel export
- `data/` — local SQLite DB and sample inputs (ignored by git)
- `outputs/` — generated Excel reports (ignored by git)
- `tests/` — guardrail and query tests

## Planned Workflow
1. Initialize and seed the local SQLite database.
2. Translate a natural-language question into a validated `SELECT`-only SQL query.
3. Summarize results with pandas and export a workbook to `outputs/`.
