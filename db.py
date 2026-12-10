"""SQLite connection helpers. Every query in the system uses ? placeholders so
values are never joined into SQL text (prevents SQL injection)."""
import sqlite3
from pathlib import Path

from flask import current_app, g

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def connect(path: str) -> sqlite3.Connection:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


NEW_COLUMNS = (
    ("beneficiaries", "payout_method", "TEXT NOT NULL DEFAULT 'cash'"),
    ("beneficiaries", "payout_provider", "TEXT NOT NULL DEFAULT ''"),
    ("beneficiaries", "payout_account", "TEXT NOT NULL DEFAULT ''"),
    ("claims", "method", "TEXT NOT NULL DEFAULT 'cash'"),
    ("claims", "reference_no", "TEXT NOT NULL DEFAULT ''"),
)


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    for table, column, definition in NEW_COLUMNS:   # upgrade databases made before these columns
        existing = {row[1] for row in conn.execute(f"PRAGMA table_info({table})")}
        if column not in existing:
            conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")
    conn.commit()


def is_empty(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT COUNT(*) FROM users").fetchone()[0] == 0
