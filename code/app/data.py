"""The only module that reads the data pack. Everything comes from DATA_DIR, read-only."""
import os
import sqlite3
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent


def data_dir() -> Path:
    # Read at call time so the .env file has been loaded. Default: the repository root.
    return Path(os.environ.get("DATA_DIR") or CODE_DIR.parent).resolve()


def query(sql: str, *params) -> list[dict]:
    """Run one SELECT and return rows as dicts. mode=ro means we can never change the source data."""
    db = data_dir() / "data" / "ap.sqlite"
    con = sqlite3.connect(f"{db.as_uri()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    try:
        return [dict(row) for row in con.execute(sql, params)]
    finally:
        con.close()


def read_doc(*parts: str) -> str | None:
    """Text of a file under docs/, or None if there is no such file."""
    path = data_dir() / "docs" / Path(*parts)
    return path.read_text(encoding="utf-8") if path.is_file() else None
