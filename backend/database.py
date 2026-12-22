
import os
import sqlite3
import stat
from contextlib import contextmanager
from pathlib import Path

DB_PATH = Path(__file__).resolve().parent.parent / "storage" / "swiftshare.db"


@contextmanager
def get_connection():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    if os.name != "nt":
        DB_PATH.parent.chmod(stat.S_IRWXU)
    connection = sqlite3.connect(DB_PATH)
    if os.name != "nt":
        DB_PATH.chmod(stat.S_IRUSR | stat.S_IWUSR)
    connection.row_factory = sqlite3.Row
    try:
        yield connection
        connection.commit()
    except Exception:
        connection.rollback()
        raise
    finally:
        connection.close()


def initialize_database():
    with get_connection() as conn:
        conn.execute("""
            CREATE TABLE IF NOT EXISTS transfers (
                code TEXT PRIMARY KEY,
                status TEXT NOT NULL DEFAULT 'waiting',
                created_at REAL NOT NULL,
                expires_at REAL NOT NULL,
                filename TEXT,
                file_size INTEGER DEFAULT 0,
                file_path TEXT
            )
        """)
        conn.execute("""
            CREATE INDEX IF NOT EXISTS idx_transfers_expires_at
            ON transfers (expires_at)
        """)
        conn.execute("""
            CREATE TABLE IF NOT EXISTS api_rate_limits (
                client_key TEXT NOT NULL,
                route TEXT NOT NULL,
                window_start INTEGER NOT NULL,
                request_count INTEGER NOT NULL,
                PRIMARY KEY (client_key, route, window_start)
            )
        """)
        conn.commit()
