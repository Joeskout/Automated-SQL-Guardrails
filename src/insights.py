import os
import time

import pandas as pd
from google import genai
from pydantic import BaseModel, Field


class InsightReport(BaseModel):
    executive_summary: str = Field(description="Concise executive summary of the query results")
    key_takeaways: list[str] = Field(description="Up to 3 concrete data-backed takeaways")
    anomalies_or_risks: list[str] = Field(description="Notable outliers, nulls, or caveats")


def compute_stats(df: pd.DataFrame) -> dict:
    stats: dict = {
        "row_count": len(df),
        "columns": list(df.columns),
        "null_counts": {col: int(cnt) for col, cnt in df.isna().sum().items()},
    }
    numeric_cols = df.select_dtypes(include="number").columns
    if len(numeric_cols) > 0 and len(df) > 0:
        stats["numeric_summary"] = df[numeric_cols].describe().round(2).to_dict()
    return stats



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


def generate_insights(question: str, sql: str, df: pd.DataFrame) -> InsightReport:
    if df.empty:
        return InsightReport(
            executive_summary="The query returned no rows for the requested question.",
            key_takeaways=["No matching records were found in the current database state."],
            anomalies_or_risks=["Verify filters, date ranges, or seed data before drawing conclusions."],
        )

    api_key = os.getenv("GEMINI_API_KEY")
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set in the environment or .env.")

    stats = compute_stats(df)
    preview_csv = df.head(20).to_csv(index=False)
    model = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")

    prompt = (
        "You are a business intelligence analyst. Summarize the SQL results accurately "
        "without inventing numbers beyond the provided stats and preview.\n"
        f"Question: {question}\n"
        f"SQL: {sql}\n"
        f"Stats: {stats}\n"
        f"Sample rows (CSV):\n{preview_csv}"
    )

    client = genai.Client(api_key=api_key)
    response = _generate_with_retry(
        client,
        model,
        prompt,
        {
            "response_mime_type": "application/json",
            "response_schema": InsightReport,
        },
    )
    if not response.text:
        raise RuntimeError("Gemini returned an empty insights response.")
    return InsightReport.model_validate_json(response.text)
