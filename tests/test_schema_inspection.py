from sqlalchemy import create_engine, text

from src.database import enforce_sqlite_read_only
from src.question_generator import _sqlite_ro_uri_from_url, inspect_schema


def test_inspect_schema_reads_tables_while_query_engine_denies_pragma(tmp_path):
    db_path = tmp_path / "catalog_check.db"
    db_url = f"sqlite:///{db_path}"

    writer = create_engine(db_url)
    with writer.begin() as conn:
        conn.execute(text('CREATE TABLE "order items" (id INTEGER PRIMARY KEY, "unit price" REAL)'))

    schema = inspect_schema(db_url)
    assert schema == {"order items": ["id", "unit price"]}

    query_engine = create_engine(db_url)
    enforce_sqlite_read_only(query_engine)
    with query_engine.connect() as conn:
        try:
            conn.execute(text('PRAGMA table_info("order items")')).fetchall()
            raised = False
        except Exception:
            raised = True
    assert raised is True


def test_inspect_schema_returns_empty_on_missing_sqlite_file(tmp_path):
    missing_db = tmp_path / "does_not_exist.db"
    db_url = f"sqlite:///{missing_db}"

    assert _sqlite_ro_uri_from_url(db_url).endswith("?mode=ro")
    assert inspect_schema(db_url) == {}


def test_sqlite_ro_uri_and_inspect_schema_handle_non_file_urls():
    assert _sqlite_ro_uri_from_url("sqlite:///:memory:") is None
    assert _sqlite_ro_uri_from_url("postgresql://user:pass@localhost:5432/db") is None

    # Non-file URLs should fail gracefully without raising out of inspect_schema
    assert inspect_schema("sqlite:///:memory:") == {}
    assert inspect_schema("invalid://not-a-db") == {}
