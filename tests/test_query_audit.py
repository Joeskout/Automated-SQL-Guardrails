from __future__ import annotations

import sqlite3

from src.query_audit import QueryAuditLogger, classify_error, fingerprint_sql


def test_fingerprint_sql_normalizes_literals_and_whitespace() -> None:
    q1 = "SELECT  category, SUM(sales) FROM orders WHERE region = 'West' AND year = 2025"
    q2 = "select category, sum(sales) from orders where region = 'East' and year = 2026"
    assert fingerprint_sql(q1) == fingerprint_sql(q2)


def test_classify_error_categories() -> None:
    assert classify_error("not authorized by read-only authorizer") == "guardrail_blocked"
    assert classify_error(sqlite3.OperationalError("no such table: orders")) == "missing_table"
    assert classify_error(sqlite3.OperationalError("no such column: total")) == "missing_column"
    assert classify_error('near "FORM": syntax error') == "sql_syntax"
    assert classify_error("429 RESOURCE_EXHAUSTED quota exceeded") == "llm_or_quota"
    assert classify_error("something unexpected") == "execution_error"


def test_record_load_and_summary_metrics(tmp_path) -> None:
    log_file = tmp_path / "audit.jsonl"
    logger = QueryAuditLogger(log_file)

    logger.record(
        question="Top 5 categories by sales",
        sql="SELECT category, SUM(sales) FROM orders GROUP BY 1 LIMIT 5",
        status="ok",
        latency_ms=120.456,
        row_count=5,
        cache_hit=False,
        db_name="ecommerce.db",
    )
    logger.record(
        question="  top 5 categories by sales  ",
        sql="SELECT category, SUM(sales) FROM orders GROUP BY 1 LIMIT 5",
        status="ok",
        latency_ms=8.2,
        row_count=5,
        cache_hit=True,
        db_name="ecommerce.db",
    )
    logger.record(
        question="Delete all orders",
        sql="DELETE FROM orders",
        status="error",
        latency_ms=3.1,
        row_count=999,
        cache_hit=False,
        error="blocked by read-only guardrail",
        db_name="ecommerce.db",
    )

    entries = logger.load_entries()
    assert len(entries) == 3
    assert entries[0]["question_hash"] == entries[1]["question_hash"]
    assert entries[2]["row_count"] is None
    assert entries[2]["error_category"] == "guardrail_blocked"

    summary = logger.summary()
    assert summary["total_runs"] == 3
    assert summary["cache_hit_rate"] == 0.3333
    assert summary["total_rows"] == 10
    assert summary["error_categories"] == {"guardrail_blocked": 1}


def test_load_entries_respects_limit_and_missing_file(tmp_path) -> None:
    logger = QueryAuditLogger(tmp_path / "missing.jsonl")
    assert logger.load_entries() == []
    assert logger.summary()["total_runs"] == 0

    for i in range(5):
        logger.record(question=f"Q{i}", latency_ms=float(i + 1), row_count=i)

    recent = logger.load_entries(limit=2)
    assert [e["row_count"] for e in recent] == [3, 4]
