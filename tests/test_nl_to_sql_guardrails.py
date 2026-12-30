import pytest

from src.nl_to_sql import validate_select_only


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT category_name, SUM(sales) AS total_sales FROM supply_chain GROUP BY category_name",
        "-- leading comment\nSELECT COUNT(*) AS cnt FROM orders;",
        "/* block comment */ SELECT id FROM customers -- trailing comment",
        """
        WITH monthly AS (
            SELECT substr(order_date, 1, 7) AS ym, SUM(sales) AS rev
            FROM supply_chain
            GROUP BY 1
        )
        SELECT ym, rev FROM monthly ORDER BY ym DESC
        """,
        """
        WITH RECURSIVE nums(n) AS (
            SELECT 1
            UNION ALL
            SELECT n + 1 FROM nums WHERE n < 5
        )
        SELECT n FROM nums
        """,
    ],
)
def test_allows_valid_read_only_queries_and_ctes(sql):
    validate_select_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        # Writable CTEs
        "WITH deleted AS (DELETE FROM orders RETURNING *) SELECT * FROM deleted",
        "WITH upd AS (UPDATE customers SET segment = 'X') SELECT 1",
        # Comment-obfuscated mutations & multi-statement smuggling
        "SELECT 1; /* comment */ DROP TABLE orders",
        "SELECT * FROM orders -- ; DROP TABLE orders",
        "/* SELECT 1 */ DELETE FROM supply_chain",
        # ATTACH / SQLite escape hatches
        "ATTACH DATABASE 'data/other.db' AS other_db",
        "SELECT 1; ATTACH DATABASE ':memory:' AS mem",
        "/* attach */ ATTACH DATABASE 'evil.db' AS evil",
        "DETACH DATABASE other_db",
        "PRAGMA table_info(orders)",
        "PRAGMA writable_schema = ON",
        "VACUUM",
    ],
)
def test_blocks_writable_ctes_comments_attachments_and_pragmas(sql):
    with pytest.raises(ValueError):
        validate_select_only(sql)


@pytest.mark.parametrize(
    "sql",
    [
        "SELECT updated_at, attached_flag, pragma_version FROM audit_log",
    ],
)
def test_avoids_substring_false_positives_on_column_names(sql):
    validate_select_only(sql)
