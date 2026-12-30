import re
import os
from pathlib import Path

import pandas as pd

from src.database import PROJECT_ROOT, get_engine


def sanitize_identifier(raw: str, fallback: str) -> str:
    cleaned = re.sub(r"[^0-9a-zA-Z_]+", "_", raw.strip().lower()).strip("_")
    if not cleaned:
        cleaned = fallback
    if cleaned[0].isdigit():
        cleaned = f"t_{cleaned}"
    return cleaned


def sanitize_columns(columns: list[object]) -> list[str]:
    seen: dict[str, int] = {}
    result: list[str] = []
    for idx, col in enumerate(columns):
        base = sanitize_identifier(str(col), f"col_{idx}")
        count = seen.get(base, 0) + 1
        seen[base] = count
        result.append(base if count == 1 else f"{base}_{count}")
    return result


def _read_csv_with_encoding_fallback(source) -> tuple[pd.DataFrame, str]:
    if hasattr(source, "seek"):
        try:
            source.seek(0)
        except (OSError, ValueError):
            pass

    if hasattr(source, "read") and not isinstance(source, (str, bytes, os.PathLike)):
        sample = source.read(1)
        if hasattr(source, "seek"):
            try:
                source.seek(0)
            except (OSError, ValueError):
                pass
        if isinstance(sample, str):
            return pd.read_csv(source), "text-stream"

    encodings = ("utf-8-sig", "utf-8", "cp1252", "latin-1")
    last_err: Exception | None = None
    label = (
        Path(source).name
        if isinstance(source, (str, os.PathLike))
        else getattr(source, "name", "upload")
    )

    for enc in encodings:
        if hasattr(source, "seek"):
            try:
                source.seek(0)
            except (OSError, ValueError):
                pass
        try:
            df = pd.read_csv(source, encoding=enc)
            return df, enc
        except UnicodeDecodeError as exc:
            last_err = exc

    raise ValueError(
        f"Unable to decode CSV {label} with encodings {encodings}: {last_err}"
    )


def import_csv_to_sqlite(
    uploaded_file,
    target_db_rel: str,
    table_name_raw: str,
    if_exists: str = "replace",
) -> tuple[Path, str, int, int]:
    df = _read_csv_with_encoding_fallback(uploaded_file)[0]
    if df.empty:
        raise ValueError("Uploaded CSV has no rows.")

    df.columns = sanitize_columns(list(df.columns))
    table_name = sanitize_identifier(
        table_name_raw or Path(uploaded_file.name).stem,
        "imported_table",
    )

    db_path = (PROJECT_ROOT / target_db_rel).resolve()
    data_root = (PROJECT_ROOT / "data").resolve()
    if data_root not in db_path.parents and db_path.parent != data_root:
        raise ValueError("Target database must stay inside data/.")
    if db_path.suffix != ".db":
        db_path = db_path.with_suffix(".db")
    db_path.parent.mkdir(parents=True, exist_ok=True)

    engine = get_engine(f"sqlite:///{db_path}", read_only=False)
    df.to_sql(table_name, engine, if_exists=if_exists, index=False)
    return db_path, table_name, len(df), len(df.columns)
