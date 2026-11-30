import os
from reach.core.db import get_connection, run_migrations

def test_db_connection_pool():
    """Verify pooled database connection yields a valid cursor and returns connection."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT 1;")
            assert cur.fetchone()[0] == 1

def test_run_migrations_idempotency():
    """Verify running migrations again returns empty list when all migrations are applied."""
    applied = run_migrations()
    assert applied == []
    
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT version FROM schema_migrations ORDER BY version;")
            versions = [r[0] for r in cur.fetchall()]
            assert "0001_baseline.sql" in versions
