
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator


BACKEND_DIR = Path(__file__).resolve().parents[2]

DATA_DIR = BACKEND_DIR / "data"
DB_PATH = DATA_DIR / "tracebench.db"

SCHEMA_PATH = Path(__file__).with_name("schema.sql")


@contextmanager
def get_connection() -> Iterator[sqlite3.Connection]:
    """
    Provide a database connection.

    Automatically commits on success,
    rolls back on exceptions, and closes the connection.
    """

    connection = sqlite3.connect(
        DB_PATH,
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

    DATA_DIR.mkdir(parents=True, exist_ok=True)

    schema = SCHEMA_PATH.read_text(encoding="utf-8")

    with get_connection() as connection:

        # Enable Write-Ahead Logging for better reader/writer coexistence.
        connection.execute("PRAGMA journal_mode = WAL")

        connection.executescript(schema)

    print(f"Database initialized at: {DB_PATH}")
