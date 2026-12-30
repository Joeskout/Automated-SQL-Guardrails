from __future__ import annotations

import sqlite3

import pytest

from src.nl_to_sql import (
    enforce_sql_limit,
    introspect_sqlite_schema,
    validate_sql_against_schema,
)


def _make_live_db() -> sqlite3.Connection:
    conn = sqlite3.connect(":memory:")
    conn.execute("CREATE TABLE orders (id INTEGER PRIMARY KEY, region TEXT, amount REAL)")
    conn.execute("CREATE TABLE customers (id INTEGER PRIMARY KEY, tier TEXT)")
    conn.execute("INSERT INTO orders VALUES (1, 'West', 120.0), (2, 'East', 80.0)")
    conn.commit()
    return conn


def test_enforce_sql_limit_appends_and_preserves_semicolon() -> None:
    assert enforce_sql_limit("SELECT * FROM orders", max_rows=100) == "SELECT * FROM orders LIMIT 100"
    assert (
        enforce_sql_limit("SELECT * FROM orders;", max_rows=100)
        == "SELECT * FROM orders LIMIT 100;"
    )


def test_enforce_sql_limit_clamps_excessive_limit() -> None:
    sql = "SELECT * FROM orders LIMIT 5000 OFFSET 10"
    assert enforce_sql_limit(sql, max_rows=250) == "SELECT * FROM orders LIMIT 250 OFFSET 10"


def test_enforce_sql_limit_keeps_smaller_limit_and_scalar_aggregates() -> None:
    assert enforce_sql_limit("SELECT * FROM orders LIMIT 5", max_rows=250) == "SELECT * FROM orders LIMIT 5"
    assert enforce_sql_limit("SELECT COUNT(*) FROM orders", max_rows=250) == "SELECT COUNT(*) FROM orders"


def test_enforce_sql_limit_rejects_invalid_max_rows() -> None:
    with pytest.raises(ValueError):
        enforce_sql_limit("SELECT * FROM orders", max_rows=0)


def test_live_sqlite_schema_validation_and_cte_handling() -> None:
    conn = _make_live_db()
    try:
        schema = introspect_sqlite_schema(conn)
        assert schema["orders"] == {"id", "region", "amount"}
        assert "customers" in schema

        valid_join = """
        WITH regional_totals AS (
            SELECT region, SUM(amount) AS total FROM orders GROUP BY region
        )
        SELECT rt.region, rt.total
        FROM regional_totals rt
        JOIN customers c ON c.id = c.id
        WHERE rt.region = 'orders_fake_name'
        """
        assert validate_sql_against_schema(valid_join, schema) == []

        bad_sql = "SELECT * FROM orders o JOIN shipments s ON o.id = s.order_id"
        assert validate_sql_against_schema(bad_sql, schema) == ["shipments"]
    finally:
        conn.close()
