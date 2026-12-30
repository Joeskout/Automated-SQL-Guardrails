import pytest
from sqlalchemy import create_engine, text

from src.database import enforce_sqlite_read_only


def test_sqlite_authorizer_allows_select_and_blocks_writes(tmp_path):
    db_path = tmp_path / "readonly_check.db"

    writer = create_engine(f"sqlite:///{db_path}")
    with writer.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)"))
        conn.execute(text("INSERT INTO items (name) VALUES ('alpha'), ('beta')"))

    reader = create_engine(f"sqlite:///{db_path}")
    enforce_sqlite_read_only(reader)

    with reader.connect() as conn:
        rows = conn.execute(text("SELECT COUNT(*) FROM items")).scalar()
        assert rows == 2

    with pytest.raises(Exception):
        with reader.begin() as conn:
            conn.execute(text("INSERT INTO items (name) VALUES ('gamma')"))

    with pytest.raises(Exception):
        with reader.begin() as conn:
            conn.execute(text("DROP TABLE items"))


def test_sqlite_authorizer_blocks_attach_database(tmp_path):
    db_path = tmp_path / "main_check.db"
    other_path = tmp_path / "other_check.db"

    create_engine(f"sqlite:///{db_path}").dispose()
    create_engine(f"sqlite:///{other_path}").dispose()

    reader = create_engine(f"sqlite:///{db_path}")
    enforce_sqlite_read_only(reader)

    with pytest.raises(Exception):
        with reader.connect() as conn:
            conn.execute(text(f"ATTACH DATABASE '{other_path}' AS other_db"))


def test_sqlite_authorizer_denies_pragma_table_info(tmp_path):
    db_path = tmp_path / "pragma_check.db"

    writer = create_engine(f"sqlite:///{db_path}")
    with writer.begin() as conn:
        conn.execute(text("CREATE TABLE items (id INTEGER PRIMARY KEY, name TEXT)"))

    reader = create_engine(f"sqlite:///{db_path}")
    enforce_sqlite_read_only(reader)

    # Current authorizer denies SQLITE_PRAGMA, so PRAGMA table_info raises.
    with pytest.raises(Exception):
        with reader.connect() as conn:
            conn.execute(text("PRAGMA table_info('items')")).fetchall()
