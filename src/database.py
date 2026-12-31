import os
import random
import sqlite3
from datetime import datetime, timedelta
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine

PROJECT_ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"
DEFAULT_DB_URL = f"sqlite:///{PROJECT_ROOT / 'data' / 'ecommerce.db'}"


def resolve_db_url(db_url: str | None = None) -> str:
    raw = (db_url or os.getenv("DATABASE_URL") or DEFAULT_DB_URL).strip()
    if raw.startswith("sqlite:///") and not raw.startswith("sqlite:////"):
        rel_path = raw.removeprefix("sqlite:///")
        path = Path(rel_path)
        if not path.is_absolute():
            path = (PROJECT_ROOT / path).resolve()
        return f"sqlite:///{path}"
    return raw


def _sqlite_file_path(db_url: str) -> Path | None:
    resolved = resolve_db_url(db_url)
    if resolved.startswith("sqlite:///"):
        target = resolved.removeprefix("sqlite:///")
        if target.startswith("file:"):
            return None
        return Path(target)
    return None


def get_engine(db_url: str | None = None, read_only: bool = False) -> Engine:
    resolved = resolve_db_url(db_url)
    if read_only:
        db_path = _sqlite_file_path(resolved)
        if db_path is not None:
            engine = create_engine(
                f"sqlite:///file:{db_path}?mode=ro&uri=true",
                connect_args={"uri": True},
                future=True,
            )
            if engine.dialect.name == "sqlite":
                enforce_sqlite_read_only(engine)
            return engine
    engine = create_engine(resolved, future=True)
    if read_only and engine.dialect.name == "sqlite":
        enforce_sqlite_read_only(engine)
    return engine


def init_db(db_url: str | None = None, seed: bool = True) -> Path:
    resolved = resolve_db_url(db_url)
    db_path = _sqlite_file_path(resolved)
    if db_path is not None:
        db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = get_engine(resolved, read_only=False)
    ddl = SCHEMA_PATH.read_text(encoding="utf-8")
    with engine.begin() as conn:
        for stmt in [s.strip() for s in ddl.split(";") if s.strip()]:
            conn.execute(text(stmt))

    if seed:
        seed_sample_data(engine)
    return db_path or Path(resolved)


def seed_sample_data(engine: Engine) -> None:
    with engine.begin() as conn:
        existing = conn.execute(text("SELECT COUNT(*) FROM customers")).scalar_one()
        if existing > 0:
            return

        customers = [
            ("Ali Hassan", "ali@example.com", "Egypt", "Consumer"),
            ("Sara Mansour", "sara@example.com", "UAE", "SMB"),
            ("Omar Khaled", "omar@example.com", "Saudi Arabia", "Enterprise"),
            ("Mona Adel", "mona@example.com", "Egypt", "SMB"),
            ("Liam Chen", "liam@example.com", "UK", "Enterprise"),
        ]
        conn.execute(
            text(
                "INSERT INTO customers (full_name, email, country, segment) "
                "VALUES (:full_name, :email, :country, :segment)"
            ),
            [
                {"full_name": n, "email": e, "country": c, "segment": s}
                for n, e, c, s in customers
            ],
        )

        products = [
            ("SKU-101", "Pro Laptop 14", "Electronics", 1200.0),
            ("SKU-102", "Wireless Mouse", "Accessories", 35.0),
            ("SKU-103", "Mechanical Keyboard", "Accessories", 110.0),
            ("SKU-104", "27-inch Monitor", "Electronics", 340.0),
            ("SKU-105", "USB-C Hub", "Accessories", 55.0),
        ]
        conn.execute(
            text(
                "INSERT INTO products (sku, name, category, unit_price) "
                "VALUES (:sku, :name, :category, :unit_price)"
            ),
            [
                {"sku": sku, "name": name, "category": cat, "unit_price": price}
                for sku, name, cat, price in products
            ],
        )

        customer_ids = [
            row[0]
            for row in conn.execute(text("SELECT customer_id FROM customers ORDER BY customer_id")).fetchall()
        ]
        product_rows = conn.execute(
            text("SELECT product_id, unit_price FROM products ORDER BY product_id")
        ).fetchall()

        rng = random.Random(42)
        base_date = datetime(2026, 1, 1)
        statuses = ["paid", "shipped", "delivered", "cancelled"]

        for _ in range(40):
            customer_id = rng.choice(customer_ids)
            order_date = (base_date + timedelta(days=rng.randint(0, 350))).strftime("%Y-%m-%d")
            status = rng.choice(statuses)
            product_id, unit_price = rng.choice(product_rows)
            quantity = rng.randint(1, 4)
            total_amount = round(quantity * float(unit_price), 2)

            result = conn.execute(
                text(
                    "INSERT INTO orders (customer_id, order_date, status, total_amount) "
                    "VALUES (:customer_id, :order_date, :status, :total_amount)"
                ),
                {
                    "customer_id": customer_id,
                    "order_date": order_date,
                    "status": status,
                    "total_amount": total_amount,
                },
            )
            order_id = result.lastrowid
            conn.execute(
                text(
                    "INSERT INTO order_items (order_id, product_id, quantity, unit_price) "
                    "VALUES (:order_id, :product_id, :quantity, :unit_price)"
                ),
                {
                    "order_id": order_id,
                    "product_id": order_id and product_id,
                    "quantity": quantity,
                    "unit_price": unit_price,
                },
            )


def get_schema_summary(db_url: str | None = None) -> str:
    engine = get_engine(db_url, read_only=True)
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT sql FROM sqlite_master "
                "WHERE type='table' AND name NOT LIKE 'sqlite_%' AND sql IS NOT NULL"
            )
        ).fetchall()
    if rows:
        return "\n\n".join(r[0] + ";" for r in rows)
    return SCHEMA_PATH.read_text(encoding="utf-8")


def execute_read_only(
    sql: str,
    db_url: str | None = None,
    max_rows: int = 500,
) -> pd.DataFrame:
    """Execute a read-only SQL query through the shared NL-to-SQL guardrails."""
    from src.nl_to_sql import _run_guarded_sql

    _, df = _run_guarded_sql(sql, db_url=db_url, max_rows=max_rows)
    return df

_SQLITE_ALLOWED_AUTHORIZER_CODES = {
    sqlite3.SQLITE_READ,
    sqlite3.SQLITE_SELECT,
    sqlite3.SQLITE_FUNCTION,
}


def _sqlite_read_only_authorizer(action_code: int, arg1, arg2, db_name, trigger_name) -> int:
    if action_code in _SQLITE_ALLOWED_AUTHORIZER_CODES:
        return sqlite3.SQLITE_OK
    # Allow PRAGMA reads only if needed, or keep strictly SELECT/READ/FUNCTION
    return sqlite3.SQLITE_DENY


def enforce_sqlite_read_only(engine) -> None:
    """Attach a SQLite authorizer so connections reject DDL, DML, ATTACH, and PRAGMA writes."""
    if engine.dialect.name != "sqlite":
        return

    @event.listens_for(engine, "connect")
    def _on_connect(dbapi_connection, _connection_record):
        raw_conn = dbapi_connection
        if hasattr(raw_conn, "set_authorizer"):
            raw_conn.set_authorizer(_sqlite_read_only_authorizer)
