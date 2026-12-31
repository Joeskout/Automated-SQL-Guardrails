import os
import sqlite3
import time
from collections.abc import Mapping, Sequence

import pandas as pd
import sqlparse
from google import genai
from pandas import DataFrame
from pydantic import BaseModel, Field
from sqlalchemy import text

from src.database import get_engine, get_schema_summary

FORBIDDEN_KEYWORDS = {
    "INSERT",
    "UPDATE",
    "DELETE",
    "DROP",
    "ALTER",
    "CREATE",
    "ATTACH",
    "DETACH",
    "REPLACE",
    "PRAGMA",
    "VACUUM",
    "TRUNCATE",
}


class SQLResponse(BaseModel):
    sql: str = Field(description="Single read-only SQLite SELECT query")
    explanation: str = Field(description="Brief explanation of what the query computes")


def validate_select_only(sql: str) -> str:
    cleaned = sql.strip().rstrip(";").strip()
    if not cleaned:
        raise ValueError("Empty SQL query.")

    statements = [s for s in sqlparse.parse(cleaned) if str(s).strip()]
    if len(statements) != 1:
        raise ValueError("Only a single SQL statement is allowed.")

    stmt = statements[0]
    if stmt.get_type() != "SELECT":
        raise ValueError(f"Only SELECT statements are allowed, got: {stmt.get_type()}")

    tokens = {tok.upper() for tok in re.findall(r"\b[A-Za-z_]+\b", cleaned)}
    blocked = sorted(tokens & FORBIDDEN_KEYWORDS)
    if blocked:
        raise ValueError(f"Forbidden SQL keywords detected: {', '.join(blocked)}")

    if re.search(r";", cleaned):
        raise ValueError("Multiple SQL statements are not allowed.")

    return cleaned + ";"



def _generate_with_retry(client, primary_model: str, contents: str, config: dict):
    fallback_model = os.getenv("GEMINI_FALLBACK_MODEL", "").strip()
    models = [primary_model] + ([fallback_model] if fallback_model and fallback_model != primary_model else [])
    last_exc = None

    for model_name in models:
        for attempt in range(3):
            try:
                return client.models.generate_content(
                    model=model_name,
                    contents=contents,
                    config=config,
                )
            except Exception as exc:
                last_exc = exc
                msg = str(exc)
                is_transient = any(code in msg for code in ("503", "UNAVAILABLE", "429", "RESOURCE_EXHAUSTED"))
                if not is_transient or attempt == 2:
                    break
                time.sleep(1.5 * (attempt + 1))

    raise last_exc


def _call_gemini_sql(prompt: str) -> SQLResponse:
    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in the environment or .env.")

    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    client = genai.Client(api_key=api_key)
    response = _generate_with_retry(
        client,
        model,
        prompt,
        {
            "response_mime_type": "application/json",
            "response_schema": SQLResponse,
        },
    )
    if not response.text:
        raise RuntimeError("Gemini returned an empty response.")
    return SQLResponse.model_validate_json(response.text)


def generate_and_run_sql(
    question: str,
    db_url: str | None = None,
    max_rows: int = 500,
) -> tuple[str, str, DataFrame, int]:
    schema = get_schema_summary(db_url=db_url)
    last_error = ""

    for attempt in range(2):
        retry_note = (
            f"\nPrevious SQL failed with error: {last_error}\nFix the SQL query."
            if last_error
            else ""
        )
        prompt = (
            "You are a senior data analyst. Convert the user's question into ONE "
            f"read-only SQLite SELECT query (include LIMIT {max_rows} if unaggregated).\n"
            f"Schema:\n{schema}\n"
            f"Question: {question}{retry_note}"
        )
        parsed = _call_gemini_sql(prompt)
        try:
            safe_sql = validate_select_only(parsed.sql)
            safe_sql, df = _run_guarded_sql(safe_sql, db_url=db_url, max_rows=max_rows)
            return safe_sql, parsed.explanation, df, attempt
        except Exception as exc:
            last_error = str(exc)

    raise RuntimeError(f"NL-to-SQL failed after 1 retry: {last_error}")


def _run_guarded_sql(
    sql: str,
    *,
    db_url: str | None = None,
    max_rows: int = 500,
) -> tuple[str, pd.DataFrame]:
    """Validate SELECT-only SQL, check SQLite schema, clamp LIMIT, and run."""
    validated_sql = validate_select_only(sql)
    engine = get_engine(db_url) if db_url else get_engine()

    raw_conn = engine.raw_connection()
    try:
        driver_conn = getattr(raw_conn, "driver_connection", None)
        if isinstance(driver_conn, sqlite3.Connection):
            schema = introspect_sqlite_schema(driver_conn)
            missing_tables = validate_sql_against_schema(validated_sql, schema)
            if missing_tables:
                raise ValueError(
                    f"Guardrail blocked query: unknown table(s) {', '.join(missing_tables)}"
                )
    finally:
        raw_conn.close()

    bounded_sql = enforce_sql_limit(validated_sql, max_rows=max_rows)
    bounded_sql = validate_select_only(bounded_sql)

    with engine.connect() as conn:
        df = pd.read_sql_query(text(bounded_sql), conn)

    return bounded_sql, df

# --- Schema & LIMIT Guardrails ---
import re

_SQL_KEYWORDS_NOT_TABLES = {
    "select", "from", "where", "group", "by", "order", "having", "limit",
    "offset", "union", "all", "distinct", "as", "on", "using", "join",
    "inner", "left", "right", "full", "cross", "natural", "and", "or",
    "not", "in", "exists", "case", "when", "then", "else", "end", "with",
}


def enforce_sql_limit(sql: str, max_rows: int = 500) -> str:
    """Enforce an upper row cap on read SQL without breaking CTEs or semicolons."""
    if max_rows < 1:
        raise ValueError("max_rows must be >= 1")

    cleaned = sql.strip()
    has_semicolon = cleaned.endswith(";")
    core = cleaned[:-1].rstrip() if has_semicolon else cleaned

    # Match an outer trailing LIMIT <n> (optional OFFSET <m>)
    limit_match = re.search(
        r"\blimit\s+(\d+)(\s+offset\s+\d+)?\s*$",
        core,
        flags=re.IGNORECASE,
    )
    if limit_match:
        current_limit = int(limit_match.group(1))
        if current_limit > max_rows:
            start, end = limit_match.span(1)
            core = f"{core[:start]}{max_rows}{core[end:]}"
        return f"{core};" if has_semicolon else core

    # Skip appending LIMIT to scalar aggregate queries with no GROUP BY
    lowered = core.lower()
    is_scalar_agg = (
        re.search(r"\b(count|sum|avg|min|max)\s*\(", lowered) is not None
        and " group by " not in f" {lowered} "
    )
    if is_scalar_agg:
        return f"{core};" if has_semicolon else core

    core = f"{core} LIMIT {max_rows}"
    return f"{core};" if has_semicolon else core


def introspect_sqlite_schema(conn: sqlite3.Connection) -> dict[str, set[str]]:
    """Return {table_name_lower: {col_name_lower, ...}} from a live SQLite connection."""
    cursor = conn.cursor()
    rows = cursor.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table', 'view') AND name NOT LIKE 'sqlite_%'"
    ).fetchall()

    schema: dict[str, set[str]] = {}
    for (table_name,) in rows:
        safe_ident = '"' + str(table_name).replace('"', '""') + '"'
        cols = cursor.execute(f"PRAGMA table_info({safe_ident})").fetchall()
        schema[str(table_name).lower()] = {str(col[1]).lower() for col in cols}
    return schema


def _extract_cte_names(sql: str) -> set[str]:
    """Extract CTE names defined in WITH ... AS (...) clauses."""
    cte_names: set[str] = set()
    for match in re.finditer(
        r"(?:\bwith\b|,)\s*([a-zA-Z_][a-zA-Z0-9_]*)\s*(?:\([^)]*\)\s*)?as\s*\(",
        sql,
        flags=re.IGNORECASE,
    ):
        name = match.group(1).lower()
        if name not in _SQL_KEYWORDS_NOT_TABLES:
            cte_names.add(name)
    return cte_names


def validate_sql_against_schema(
    sql: str,
    schema: Mapping[str, Sequence[str] | set[str]],
) -> list[str]:
    """Return missing table names referenced in FROM/JOIN clauses (case-insensitive)."""
    allowed_tables = {k.lower() for k in schema.keys()} | _extract_cte_names(sql)
    # Strip single-quoted string literals so text values aren't misread as tables
    sql_no_strings = re.sub(r"'[^']*'", "''", sql)

    referenced: list[str] = []
    for match in re.finditer(
        r"\b(?:from|join)\s+([`\"\[]?[a-zA-Z_][a-zA-Z0-9_]*[`\"\]]?)",
        sql_no_strings,
        flags=re.IGNORECASE,
    ):
        raw = match.group(1).strip('`"[]').lower()
        if raw in _SQL_KEYWORDS_NOT_TABLES or raw.startswith("sqlite_"):
            continue
        if raw not in allowed_tables and raw not in referenced:
            referenced.append(raw)
    return referenced
