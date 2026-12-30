import hashlib
import json
import os
from pathlib import Path

from google import genai
from google.genai import types
from pydantic import BaseModel, Field
from sqlalchemy import text

from src.database import PROJECT_ROOT, get_engine

CATEGORIES = [
    "Overview",
    "Trends",
    "Segments & Breakdowns",
    "Geography & Comparisons",
    "Risks & Outliers",
]


class SampleQuestionBank(BaseModel):
    overview: list[str] = Field(min_length=2, max_length=3)
    trends: list[str] = Field(min_length=2, max_length=3)
    segments_and_breakdowns: list[str] = Field(min_length=2, max_length=3)
    geography_and_comparisons: list[str] = Field(min_length=2, max_length=3)
    risks_and_outliers: list[str] = Field(min_length=2, max_length=3)

    def to_dict(self) -> dict[str, list[str]]:
        return {
            "Overview": self.overview,
            "Trends": self.trends,
            "Segments & Breakdowns": self.segments_and_breakdowns,
            "Geography & Comparisons": self.geography_and_comparisons,
            "Risks & Outliers": self.risks_and_outliers,
        }


def _sqlite_ro_uri_from_url(db_url: str) -> str | None:
    prefix = "sqlite:///"
    if not db_url.startswith(prefix):
        return None
    raw_path = db_url[len(prefix):].split("?", 1)[0]
    if not raw_path or raw_path == ":memory:":
        return None
    resolved = Path(raw_path).resolve()
    return f"{resolved.as_uri()}?mode=ro"


def inspect_schema(db_url: str) -> dict[str, list[str]]:
    """Inspect tables and columns via a short-lived read-only metadata connection.

    Does not attach the strict SQLITE_PRAGMA-denying query authorizer to this
    metadata probe, so query engines can keep SQLITE_PRAGMA blocked.
    """
    tables: dict[str, list[str]] = {}
    uri = _sqlite_ro_uri_from_url(db_url)

    try:
        if uri is not None:
            import sqlite3

            with sqlite3.connect(uri, uri=True) as conn:
                table_rows = conn.execute(
                    "SELECT name FROM sqlite_master "
                    "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                    "ORDER BY name"
                ).fetchall()
                for (t_name,) in table_rows:
                    safe_name = str(t_name).replace('"', '""')
                    cols = conn.execute(f'PRAGMA table_info("{safe_name}")').fetchall()
                    tables[str(t_name)] = [str(c[1]) for c in cols]
            return tables

        engine = get_engine(db_url, read_only=False)
        with engine.connect() as conn:
            table_rows = conn.execute(
                text(
                    "SELECT name FROM sqlite_master "
                    "WHERE type='table' AND name NOT LIKE 'sqlite_%' "
                    "ORDER BY name"
                )
            ).fetchall()
            for (t_name,) in table_rows:
                safe_name = str(t_name).replace('"', '""')
                cols = conn.execute(text(f'PRAGMA table_info("{safe_name}")')).fetchall()
                tables[str(t_name)] = [str(c[1]) for c in cols]
    except Exception:
        pass
    return tables

def schema_fingerprint(schema_map: dict[str, list[str]]) -> str:
    payload = json.dumps(schema_map, sort_keys=True)
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _cache_path() -> Path:
    out_dir = PROJECT_ROOT / os.getenv("OUTPUT_DIR", "outputs")
    out_dir.mkdir(parents=True, exist_ok=True)
    return out_dir / "question_cache.json"


def load_cached_questions(fingerprint: str) -> dict[str, list[str]] | None:
    path = _cache_path()
    if not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        bank = data.get(fingerprint)
        if isinstance(bank, dict) and all(k in bank for k in CATEGORIES):
            return bank
    except Exception:
        return None
    return None


def save_cached_questions(fingerprint: str, bank: dict[str, list[str]]) -> None:
    path = _cache_path()
    data: dict[str, dict[str, list[str]]] = {}
    if path.exists():
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            data = {}
    data[fingerprint] = bank
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def build_rule_based_questions(schema_map: dict[str, list[str]]) -> dict[str, list[str]]:
    all_cols = {col.lower() for cols in schema_map.values() for col in cols}
    table_names = set(schema_map.keys())

    if "supply_chain" in table_names or any("delivery" in c or "shipping" in c for c in all_cols):
        return {
            "Overview": [
                "Top 10 product categories by total sales",
                "Total revenue, order volume, and average order value",
                "Overall on-time vs. late delivery rate",
            ],
            "Trends": [
                "Monthly sales and order count over time",
                "How does late delivery rate change by month?",
                "Quarterly profit trend across the dataset",
            ],
            "Segments & Breakdowns": [
                "Top 10 product categories by total sales and late delivery rate",
                "Sales and profit margin by shipping mode",
                "Order volume by customer segment",
            ],
            "Geography & Comparisons": [
                "Total sales and profit by country or region",
                "Compare shipping days vs. scheduled days by market",
                "Top 5 markets by average order value",
            ],
            "Risks & Outliers": [
                "Which regions or categories have the highest negative profit orders?",
                "Top 10 categories with the highest late delivery risk",
                "Orders with extreme discounts and low margins",
            ],
        }

    if {"customers", "orders", "products"}.issubset(table_names):
        return {
            "Overview": [
                "Total revenue and order count by customer segment",
                "Top 5 products by total units sold and revenue",
                "Average order value across all orders",
            ],
            "Trends": [
                "Monthly revenue and order count trends",
                "Average order value by month",
                "New customer signups by month",
            ],
            "Segments & Breakdowns": [
                "Revenue and order status breakdown by segment",
                "Product category performance by average unit price",
                "Order counts by fulfillment status",
            ],
            "Geography & Comparisons": [
                "Total revenue and customer count by country",
                "Compare SMB vs. Enterprise average order size",
                "Top countries by delivered order revenue",
            ],
            "Risks & Outliers": [
                "Cancelled order rate and lost revenue by customer segment",
                "Customers with the highest total spend",
                "Pending orders older than average order value",
            ],
        }

    primary_table = next(iter(table_names), "the main table")
    cols = schema_map.get(primary_table, [])
    metric_col = next((c for c in cols if any(k in c.lower() for k in ("revenue", "sales", "amount", "total", "price", "profit", "salary", "cost"))), None)
    date_col = next((c for c in cols if any(k in c.lower() for k in ("date", "time", "month", "year", "created"))), None)
    cat_col = next((c for c in cols if any(k in c.lower() for k in ("category", "segment", "dept", "department", "status", "type", "role"))), None)
    geo_col = next((c for c in cols if any(k in c.lower() for k in ("country", "region", "city", "state", "market", "location"))), None)

    metric_phrase = metric_col or "main numeric columns"
    date_phrase = date_col or "time"
    cat_phrase = cat_col or "main categories"
    geo_phrase = geo_col or "regions"

    return {
        "Overview": [
            f"Row count and top 10 records in {primary_table}",
            f"Total and average of {metric_phrase} in {primary_table}",
        ],
        "Trends": [
            f"How does {metric_phrase} trend by {date_phrase} in {primary_table}?",
            f"Highest vs. lowest {date_phrase} periods in {primary_table}",
        ],
        "Segments & Breakdowns": [
            f"Top 10 {cat_phrase} by {metric_phrase} in {primary_table}",
            f"Record distribution across {cat_phrase} in {primary_table}",
        ],
        "Geography & Comparisons": [
            f"Compare {metric_phrase} across {geo_phrase} in {primary_table}",
            f"Top vs. bottom {geo_phrase} in {primary_table}",
        ],
        "Risks & Outliers": [
            f"Top 10 extreme or negative {metric_phrase} rows in {primary_table}",
            f"Rows with missing or unusual values in {primary_table}",
        ],
    }


def generate_ai_questions(db_url: str, force_refresh: bool = False) -> tuple[dict[str, list[str]], str]:
    schema_map = inspect_schema(db_url)
    fingerprint = schema_fingerprint(schema_map)

    if not force_refresh:
        cached = load_cached_questions(fingerprint)
        if cached:
            return cached, "cached"

    api_key = os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY / GOOGLE_API_KEY in environment.")

    model_name = os.getenv("GEMINI_MODEL", "gemini-3.5-flash-lite")
    client = genai.Client(api_key=api_key)

    prompt = (
        "Generate concise, executive analytics questions (2 to 3 per category) "
        "that can be answered with read-only SQL SELECT queries against this SQLite schema. "
        "Reference only real table and column names from the schema; do not include raw data.\n\n"
        f"Schema:\n{json.dumps(schema_map, indent=2)}"
    )

    response = client.models.generate_content(
        model=model_name,
        contents=prompt,
        config=types.GenerateContentConfig(
            response_mime_type="application/json",
            response_schema=SampleQuestionBank,
        ),
    )

    parsed = response.parsed
    if isinstance(parsed, SampleQuestionBank):
        bank = parsed.to_dict()
    else:
        bank = SampleQuestionBank.model_validate_json(response.text or "{}").to_dict()

    save_cached_questions(fingerprint, bank)
    return bank, "generated"
