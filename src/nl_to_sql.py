import os
import time
import re

import sqlparse
from google import genai
from pandas import DataFrame
from pydantic import BaseModel, Field

from src.database import execute_read_only, get_schema_summary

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
            df = execute_read_only(safe_sql, db_url=db_url, max_rows=max_rows)
            return safe_sql, parsed.explanation, df, attempt
        except Exception as exc:
            last_error = str(exc)

    raise RuntimeError(f"NL-to-SQL failed after 1 retry: {last_error}")
