
import logging
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


logger = logging.getLogger(__name__)

BACKEND_DIR = Path(__file__).resolve().parents[2]

DATA_DIR = BACKEND_DIR / "data"
DB_PATH = DATA_DIR / "tracebench.db"

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


def get_db_path() -> Path:
    """
    Return the configured SQLite database path.
    Defaults to backend/data/tracebench.db.
    """

    configured = os.environ.get("TRACEBENCH_DB_PATH")
    if configured:
        return Path(configured)

    return DB_PATH


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """
    Provide a database connection.

    Automatically commits on success,
    rolls back on exceptions, and closes the connection.
    """

    db_path = get_db_path()

    connection = sqlite3.connect(
        db_path,
        timeout=5.0
    )

    connection.row_factory = sqlite3.Row

    # SQLite foreign keys must be enabled per connection.
    connection.execute("PRAGMA foreign_keys = ON")

    try:
        yield connection
        connection.commit()

    except Exception:
        connection.rollback()
        raise

    finally:
        connection.close()


def initialize_database() -> None:
    """
    Create the database directory and initialize tables
    using the SQL schema file.
    """

    db_path = get_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    schema = SCHEMA_PATH.read_text(encoding="utf-8")

    with get_connection() as connection:

        # Enable Write-Ahead Logging for better reader/writer coexistence.
        connection.execute("PRAGMA journal_mode = WAL")

        connection.executescript(schema)

        columns = {
            row["name"]
            for row in connection.execute("PRAGMA table_info(runs)").fetchall()
        }
        if "user_id" not in columns:
            connection.execute("ALTER TABLE runs ADD COLUMN user_id TEXT REFERENCES users(id)")
        connection.execute("CREATE INDEX IF NOT EXISTS idx_runs_user_id ON runs(user_id)")

    logger.info("Database initialized at: %s", db_path)
