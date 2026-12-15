"""SQLite connection handling and schema setup."""

import sqlite3
from pathlib import Path

from flask import current_app, g

from .validation import GENRES

SCHEMA_PATH = Path(__file__).with_name("schema.sql")
TABLES_IN_DROP_ORDER = (
    "watchlist", "ratings", "user_genre_preferences", "users",
    "movie_genres", "genres", "movies",
)


def connect(path: str) -> sqlite3.Connection:
    """Open a connection with the settings this app relies on."""
    if path != ":memory:":
        Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.row_factory = sqlite3.Row  # rows behave like dicts: row["title"]
    # SQLite leaves foreign keys OFF unless asked; without this, ON DELETE
    # CASCADE would silently do nothing.
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def get_db() -> sqlite3.Connection:
    """One connection per request, created on first use and reused after."""
    if "db" not in g:
        g.db = connect(current_app.config["DATABASE"])
    return g.db


def close_db(_exc=None) -> None:
    conn = g.pop("db", None)
    if conn is not None:
        conn.close()


# Columns added after the first version. Databases created earlier get them
# through ALTER TABLE, so nobody has to delete their data to upgrade.
MIGRATIONS = {
    "movies": [
        ("tmdb_id", "INTEGER"),
        ("poster_path", "TEXT"),
        ("backdrop_path", "TEXT"),
        ("trailer_key", "TEXT"),
    ],
}


def _migrate(conn: sqlite3.Connection) -> None:
    for table, columns in MIGRATIONS.items():
        existing = {row["name"] for row in conn.execute(f"PRAGMA table_info({table})")}
        for name, sql_type in columns:
            if name not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {name} {sql_type}")  # constants only
    conn.commit()


def init_schema(conn: sqlite3.Connection) -> None:
    """Create any missing tables and the fixed genre list. Safe to run twice."""
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    _migrate(conn)
    with conn:
        conn.executemany("INSERT OR IGNORE INTO genres (name) VALUES (?)", [(g_,) for g_ in GENRES])


def drop_all(conn: sqlite3.Connection) -> None:
    with conn:
        for table in TABLES_IN_DROP_ORDER:
            conn.execute(f"DROP TABLE IF EXISTS {table}")  # names are constants, not user input
