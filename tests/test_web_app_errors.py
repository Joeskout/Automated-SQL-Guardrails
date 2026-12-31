import sqlite3

from sqlalchemy.exc import SQLAlchemyError

from src.web_app import format_query_error


def test_format_query_error_authorizer_blocked():
    exc = sqlite3.DatabaseError("not authorized to use function load_extension")
    friendly, raw = format_query_error(exc)

    assert "read-only database policy" in friendly.lower()
    assert "select" in friendly.lower()
    assert raw == str(exc)


def test_format_query_error_missing_table():
    exc = sqlite3.OperationalError("no such table: sales_orders")
    friendly, raw = format_query_error(exc)

    assert "table not found" in friendly.lower()
    assert "re-import" in friendly.lower()
    assert raw == str(exc)


def test_format_query_error_missing_column():
    exc = sqlite3.OperationalError("no such column: total_revenue")
    friendly, raw = format_query_error(exc)

    assert "column does not exist" in friendly.lower()
    assert "regenerating sample questions" in friendly.lower()
    assert raw == str(exc)


def test_format_query_error_readonly_and_fallbacks():
    friendly_ro, _ = format_query_error(sqlite3.OperationalError("attempt to write a readonly database"))
    assert "read-only mode" in friendly_ro.lower()

    friendly_sa, _ = format_query_error(SQLAlchemyError("driver connection failed"))
    assert "sql audit" in friendly_sa.lower()

    friendly_other, raw_other = format_query_error(RuntimeError("boom"))
    assert "unexpected error" in friendly_other.lower()
    assert raw_other == "boom"
