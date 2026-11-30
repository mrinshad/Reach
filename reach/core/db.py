"""Reach Core Database & Migration Engine.

Provides connection pooling and a lightweight, tracked migration runner.
"""

import os
from pathlib import Path
from contextlib import contextmanager
from typing import List, Optional
import psycopg2
from psycopg2 import pool

DEFAULT_DB_URL = os.getenv("DATABASE_URL", "postgresql://apple@localhost:5432/reach_dev")
MIGRATIONS_DIR = Path(__file__).resolve().parent.parent.parent / "migrations"

_pools = {}


def get_pool(db_url: Optional[str] = None) -> pool.ThreadedConnectionPool:
    """Get or initialize a thread-safe connection pool for the given DB URL."""
    url = db_url or os.getenv("DATABASE_URL", DEFAULT_DB_URL)
    if url not in _pools:
        _pools[url] = pool.ThreadedConnectionPool(minconn=1, maxconn=10, dsn=url)
    return _pools[url]


@contextmanager
def get_connection(db_url: Optional[str] = None):
    """Context manager yielding a pooled database connection."""
    url = db_url or os.getenv("DATABASE_URL", DEFAULT_DB_URL)
    conn_pool = get_pool(url)
    conn = conn_pool.getconn()
    try:
        yield conn
    finally:
        conn_pool.putconn(conn)


def run_migrations(db_url: Optional[str] = None, migrations_dir: Optional[Path] = None) -> List[str]:
    """
    Run all pending numbered .sql migrations from migrations_dir in order.
    Tracks applied migrations in schema_migrations.
    Returns list of newly applied migration versions.
    """
    url = db_url or os.getenv("DATABASE_URL", DEFAULT_DB_URL)
    mig_dir = migrations_dir or MIGRATIONS_DIR

    applied = []
    # Use direct connection for migration runner to manage transactions explicitly
    conn = psycopg2.connect(url)
    try:
        with conn.cursor() as cur:
            # 1. Ensure schema_migrations table exists
            cur.execute("""
                CREATE TABLE IF NOT EXISTS schema_migrations (
                    version VARCHAR(255) PRIMARY KEY,
                    applied_at TIMESTAMP WITH TIME ZONE DEFAULT CURRENT_TIMESTAMP
                );
            """)
            cur.execute("SELECT version FROM schema_migrations;")
            existing_versions = set(row[0] for row in cur.fetchall())

            # 2. Find and sort migration files
            if mig_dir.exists():
                sql_files = sorted(mig_dir.glob("*.sql"))
                for sql_file in sql_files:
                    version = sql_file.name
                    if version not in existing_versions:
                        print(f"Applying migration: {version}...")
                        sql_content = sql_file.read_text(encoding="utf-8")
                        cur.execute(sql_content)
                        cur.execute(
                            "INSERT INTO schema_migrations (version) VALUES (%s);",
                            (version,)
                        )
                        applied.append(version)
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()

    return applied
