from __future__ import annotations

import pytest
from sqlalchemy import create_engine, text

import src.database as db_mod
import src.nl_to_sql as nl_mod


def _make_sqlite_engine(tmp_path):
    db_file = tmp_path / "guarded_test.db"
    engine = create_engine(f"sqlite:///{db_file}")
    with engine.begin() as conn:
        conn.execute(text("CREATE TABLE orders (id INTEGER PRIMARY KEY, region TEXT, amount REAL)"))
        conn.execute(
            text(
                """
                INSERT INTO orders (id, region, amount) VALUES
                    (1, 'North', 10.0),
                    (2, 'South', 20.0),
                    (3, 'East', 30.0),
                    (4, 'West', 40.0),
                    (5, 'Central', 50.0)
                """
            )
        )
    return engine


def test_run_guarded_sql_blocks_unknown_table_before_execution(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    # Sentinel: if schema validation ever fails to block, explode inside read_sql_query
    def _fail_if_executed(*args, **kwargs):
        raise AssertionError("read_sql_query should not be called for unknown tables")

    monkeypatch.setattr(nl_mod.pd, "read_sql_query", _fail_if_executed)

    with pytest.raises(ValueError, match="unknown table"):
        nl_mod._run_guarded_sql("SELECT * FROM nonexistent_orders", max_rows=2)


def test_run_guarded_sql_clamps_excessive_limit_and_returns_bounded_sql(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    executed_sql: list[str] = []
    orig_read_sql = nl_mod.pd.read_sql_query

    def _spy_read_sql(sql_arg, con, *args, **kwargs):
        executed_sql.append(str(sql_arg))
        return orig_read_sql(sql_arg, con, *args, **kwargs)

    monkeypatch.setattr(nl_mod.pd, "read_sql_query", _spy_read_sql)

    bounded_sql, df = nl_mod._run_guarded_sql(
        "SELECT id, region, amount FROM orders ORDER BY id LIMIT 9999",
        max_rows=2,
    )

    assert "LIMIT 2" in bounded_sql.upper()
    assert "9999" not in bounded_sql
    assert len(executed_sql) == 1
    assert "LIMIT 2" in executed_sql[0].upper()
    assert len(df) == 2


@pytest.mark.parametrize(
    "mutating_sql",
    [
        "DELETE FROM orders WHERE id = 1",
        "DROP TABLE orders",
    ],
)
def test_run_guarded_sql_rejects_dml_and_ddl_before_schema_checks(
    tmp_path,
    monkeypatch,
    mutating_sql,
):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    def _fail_schema(*args, **kwargs):
        raise AssertionError("introspect_sqlite_schema should not run for DML/DDL")

    def _fail_query(*args, **kwargs):
        raise AssertionError("read_sql_query should not run for DML/DDL")

    monkeypatch.setattr(nl_mod, "introspect_sqlite_schema", _fail_schema)
    monkeypatch.setattr(nl_mod.pd, "read_sql_query", _fail_query)

    with pytest.raises(Exception):
        nl_mod._run_guarded_sql(mutating_sql, max_rows=2)


def test_run_guarded_sql_allows_cte_alias_against_known_schema(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    cte_sql = """
    WITH regional_totals AS (
        SELECT region, SUM(amount) AS total_amount
        FROM orders
        GROUP BY region
    )
    SELECT region, total_amount
    FROM regional_totals
    ORDER BY total_amount DESC
    """

    bounded_sql, df = nl_mod._run_guarded_sql(cte_sql, max_rows=3)

    assert "LIMIT 3" in bounded_sql.upper()
    assert list(df.columns) == ["region", "total_amount"]
    assert len(df) <= 3


def test_run_guarded_sql_blocks_unknown_join_before_execution(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    def _fail_if_executed(*args, **kwargs):
        raise AssertionError("read_sql_query should not be called when JOIN references unknown table")

    monkeypatch.setattr(nl_mod.pd, "read_sql_query", _fail_if_executed)

    bad_join_sql = """
    WITH recent_orders AS (
        SELECT id, region FROM orders
    )
    SELECT r.id, s.carrier
    FROM recent_orders r
    JOIN shipments s ON r.id = s.order_id
    """

    with pytest.raises(ValueError, match="shipments"):
        nl_mod._run_guarded_sql(bad_join_sql, max_rows=5)


def test_run_guarded_sql_skips_limit_for_scalar_aggregate(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    executed_sql: list[str] = []
    orig_read_sql = nl_mod.pd.read_sql_query

    def _spy_read_sql(sql_arg, con, *args, **kwargs):
        executed_sql.append(str(sql_arg))
        return orig_read_sql(sql_arg, con, *args, **kwargs)

    monkeypatch.setattr(nl_mod.pd, "read_sql_query", _spy_read_sql)

    bounded_sql, df = nl_mod._run_guarded_sql(
        "SELECT COUNT(*) AS order_count FROM orders",
        max_rows=1,
    )

    assert "LIMIT" not in bounded_sql.upper()
    assert len(executed_sql) == 1
    assert "LIMIT" not in executed_sql[0].upper()
    assert int(df.iloc[0]["order_count"]) == 5


def test_generate_and_run_sql_retries_after_unknown_table_guardrail(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    monkeypatch.setattr(
        nl_mod,
        "get_schema_summary",
        lambda db_url=None: "orders(id, region, amount)",
    )

    prompts_seen: list[str] = []
    responses = iter(
        [
            nl_mod.SQLResponse(
                sql="SELECT carrier FROM shipments",
                explanation="Attempt 1 using hallucinated table",
            ),
            nl_mod.SQLResponse(
                sql="SELECT region, amount FROM orders",
                explanation="Attempt 2 using orders table",
            ),
        ]
    )

    def _fake_call_gemini_sql(prompt: str):
        prompts_seen.append(prompt)
        return next(responses)

    monkeypatch.setattr(nl_mod, "_call_gemini_sql", _fake_call_gemini_sql)

    sql, explanation, df, attempt = nl_mod.generate_and_run_sql(
        "Show orders by region",
        max_rows=5,
    )

    assert len(prompts_seen) == 2
    assert "shipments" in prompts_seen[1]
    assert attempt == 1
    assert "orders" in sql.lower()
    assert explanation == "Attempt 2 using orders table"
    assert list(df.columns) == ["region", "amount"]
    assert len(df) <= 5


def test_execute_read_only_rejects_unknown_table(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    with pytest.raises(ValueError, match="shipments"):
        db_mod.execute_read_only("SELECT * FROM shipments")


def test_generate_and_run_sql_raises_after_exhausted_retries(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    monkeypatch.setattr(
        nl_mod,
        "get_schema_summary",
        lambda db_url=None: "orders(id, region, amount)",
    )
    monkeypatch.setattr(
        nl_mod,
        "_call_gemini_sql",
        lambda _prompt: nl_mod.SQLResponse(
            sql="SELECT * FROM shipments",
            explanation="Always hallucinates shipments",
        ),
    )

    with pytest.raises(RuntimeError, match="shipments"):
        nl_mod.generate_and_run_sql("Show shipments", max_rows=5)


def test_run_guarded_sql_clamps_group_by_limit(tmp_path, monkeypatch):
    engine = _make_sqlite_engine(tmp_path)
    monkeypatch.setattr(db_mod, "get_engine", lambda _url=None: engine)
    if hasattr(nl_mod, "get_engine"):
        monkeypatch.setattr(nl_mod, "get_engine", lambda _url=None: engine)

    bounded_sql, df = nl_mod._run_guarded_sql(
        "SELECT region, SUM(amount) AS total FROM orders GROUP BY region ORDER BY total DESC",
        max_rows=1,
    )

    assert "LIMIT 1" in bounded_sql.upper()
    assert len(df) <= 1
