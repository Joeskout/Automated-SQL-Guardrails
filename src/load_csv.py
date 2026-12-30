import argparse
import re
from pathlib import Path

import pandas as pd
from sqlalchemy import create_engine


def sanitize_name(name: str) -> str:
    cleaned = re.sub(r"[^a-zA-Z0-9_]+", "_", name.strip().lower()).strip("_")
    return cleaned or "table_data"


def main() -> None:
    parser = argparse.ArgumentParser(description="Load a CSV file into a SQLite database")
    parser.add_argument("csv_path", help="Path to the CSV file")
    parser.add_argument("--db", default="data/real_data.db", help="Target SQLite DB path")
    parser.add_argument("--table", default=None, help="Target table name (defaults to filename)")
    args = parser.parse_args()

    csv_file = Path(args.csv_path).expanduser().resolve()
    if not csv_file.exists():
        raise FileNotFoundError(f"CSV not found: {csv_file}")

    df = pd.read_csv(csv_file, low_memory=False)
    df.columns = [sanitize_name(str(c)) for c in df.columns]

    table_name = sanitize_name(args.table or csv_file.stem)
    db_path = Path(args.db).expanduser().resolve()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = create_engine(f"sqlite:///{db_path}", future=True)
    df.to_sql(table_name, engine, if_exists="replace", index=False)

    print(f"Loaded {len(df):,} rows into '{table_name}' at {db_path}")
    print(f"Columns ({len(df.columns)}): {', '.join(df.columns)}")


if __name__ == "__main__":
    main()
