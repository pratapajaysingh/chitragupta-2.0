"""Database connection and initialization."""

import contextlib
import sqlite3
from pathlib import Path

from .config import get_settings


def get_connection() -> sqlite3.Connection:
    """Open a connection to the SQLite database with configured pragmas."""
    conn = sqlite3.connect(
        get_settings().db_path,
        isolation_level=None,
        check_same_thread=False,
    )
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def init_db() -> None:
    """Initialize the database schema from schema.sql."""
    schema_path = Path(__file__).with_name("schema.sql")
    sql = schema_path.read_text()
    with contextlib.closing(get_connection()) as conn:
        conn.executescript(sql)
        # SQLite cannot alter a CHECK constraint in place. Keep child run IDs
        # intact while replacing the parent table, then validate before commit.
        conn.execute("PRAGMA foreign_keys=OFF")
        with transaction(conn):
            if "source_excerpt" not in {row[1] for row in conn.execute("PRAGMA table_info(extractions)")}:
                conn.execute("ALTER TABLE extractions ADD COLUMN source_excerpt TEXT")
            if "progress_detail" not in {row[1] for row in conn.execute("PRAGMA table_info(analysis_runs)")}:
                conn.execute("ALTER TABLE analysis_runs ADD COLUMN progress_detail TEXT")
            definition = conn.execute(
                "SELECT sql FROM sqlite_master WHERE type='table' AND name='analysis_runs'"
            ).fetchone()[0]
            if "'partial'" not in definition:
                conn.execute(definition.replace("analysis_runs", "new_analysis_runs", 1)
                             .replace("'failed'", "'failed','partial'"))
                conn.execute("INSERT INTO new_analysis_runs SELECT * FROM analysis_runs")
                conn.execute("""UPDATE new_analysis_runs SET status='partial'
                                WHERE status='failed' AND error_detail LIKE 'Partial analysis:%'""")
                conn.execute("DROP TABLE analysis_runs")
                conn.execute("ALTER TABLE new_analysis_runs RENAME TO analysis_runs")
                if conn.execute("PRAGMA foreign_key_check").fetchone():
                    raise sqlite3.IntegrityError("Invalid references after analysis migration")


def get_db():
    """FastAPI dependency that yields a database connection."""
    conn = get_connection()
    try:
        yield conn
    finally:
        conn.close()


@contextlib.contextmanager
def transaction(conn: sqlite3.Connection):
    """Context manager for a database transaction."""
    conn.execute("BEGIN IMMEDIATE")
    try:
        yield
        conn.execute("COMMIT")
    except Exception:
        conn.execute("ROLLBACK")
        raise
