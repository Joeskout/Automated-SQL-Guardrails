import pytest

from src.database import execute_read_only, init_db
from src.nl_to_sql import validate_select_only


def test_allows_valid_select():
    sql = validate_select_only("SELECT customer_id, full_name FROM customers LIMIT 5;")
    assert sql.startswith("SELECT ")
    assert sql.endswith(";")


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DROP TABLE customers;",
        "DELETE FROM orders WHERE order_id = 1;",
        "UPDATE products SET unit_price = 0;",
        "INSERT INTO customers (full_name, email, country, segment) VALUES ('X', 'x@y.com', 'EG', 'SMB');",
        "SELECT 1; DROP TABLE customers;",
        "PRAGMA table_info(customers);",
    ],
)
def test_blocks_unsafe_sql(bad_sql):
    with pytest.raises(ValueError):
        validate_select_only(bad_sql)


def test_init_seed_and_read_only_query(tmp_path):
    db_file = tmp_path / "test_ecom.db"
    db_url = f"sqlite:///{db_file}"

    init_db(db_url=db_url, seed=True)
    # Seed should be idempotent
    init_db(db_url=db_url, seed=True)

    df = execute_read_only("SELECT COUNT(*) AS cnt FROM customers;", db_url=db_url)
    assert int(df.loc[0, "cnt"]) == 5
