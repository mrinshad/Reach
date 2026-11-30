"""Reach Core Database & Migration Engine.

Provides connection pooling and a lightweight, tracked migration runner.
"""

import os
from pathlib import Path
from contextlib import contextmanager
from typing import Any, Dict, List, Optional, Union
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


STAGE_TO_STATUS = {
    "new": "DISCOVERED",
    "drafted": "EMAIL_GENERATED",
    "needs_answers": "REQUIRES_QUESTIONNAIRE",
    "sent": "SENT",
    "applied": "APPLIED",
    "external": "EXTERNAL_APPLY",
    "dismissed": "REJECTED",
}

STATUS_TO_STAGE = {
    "DISCOVERED": "new",
    "SELECTED": "new",
    "GENERATING_EMAIL": "new",
    "EMAIL_GENERATED": "drafted",
    "REQUIRES_QUESTIONNAIRE": "needs_answers",
    "SENT": "sent",
    "APPLIED": "applied",
    "EXTERNAL_APPLY": "external",
    "NOT_FOUND": "external",
    "REJECTED": "dismissed",
    "CANCELLED": "dismissed",
}


def set_stage(
    post_ids: Union[str, List[str]],
    stage: Optional[str] = None,
    status: Optional[str] = None,
    rejection_reason: Optional[str] = None,
    is_potential_spam: Optional[bool] = None,
    potential_spam_reason: Optional[str] = None,
    extra_updates: Optional[Dict[str, Any]] = None,
    db_url: Optional[str] = None,
) -> int:
    """
    Dual-write helper for posts table: updates both old 'status' and new 'stage'.
    Accepts a single post ID or a list of IDs.
    Returns the number of updated rows.
    """
    if isinstance(post_ids, str):
        ids = [post_ids]
    else:
        ids = list(post_ids)
    if not ids:
        return 0

    if stage is None and status is None:
        raise ValueError("Either stage or status must be provided to set_stage()")

    if stage is None:
        stage = STATUS_TO_STAGE.get(status, "new")
    elif status is None:
        status = STAGE_TO_STATUS.get(stage, "DISCOVERED")

    set_clauses = ["status = %s", "stage = %s", "updated_at = CURRENT_TIMESTAMP"]
    params: List[Any] = [status, stage]

    if rejection_reason is not None:
        if status == "REQUIRES_QUESTIONNAIRE" or stage == "needs_answers":
            cleaned_reason = rejection_reason
        else:
            from reach.core.text import clean_and_truncate_reason
            cleaned_reason = clean_and_truncate_reason(rejection_reason)
        set_clauses.append("rejection_reason = %s")
        params.append(cleaned_reason)

        if is_potential_spam is None and (
            "potential scam" in rejection_reason.lower()
            or "potential spam" in rejection_reason.lower()
            or "scam" in rejection_reason.lower()
        ):
            is_potential_spam = True
            if potential_spam_reason is None:
                potential_spam_reason = cleaned_reason

    if is_potential_spam is not None:
        set_clauses.append("is_potential_spam = %s")
        params.append(is_potential_spam)

    if potential_spam_reason is not None:
        set_clauses.append("potential_spam_reason = %s")
        params.append(potential_spam_reason)

    if status in ("REJECTED", "CANCELLED") or stage == "dismissed":
        if rejection_reason and "dismiss" in rejection_reason.lower():
            set_clauses.append("is_dismissed = TRUE")
    elif status in ("DISCOVERED", "APPLIED", "EMAIL_GENERATED", "REQUIRES_QUESTIONNAIRE", "SENT") or stage in (
        "new", "drafted", "needs_answers", "sent", "applied", "external"
    ):
        set_clauses.append("is_dismissed = FALSE")

    if status == "SENT" or stage == "sent":
        set_clauses.append("sent_at = CURRENT_TIMESTAMP")

    if extra_updates:
        for k, v in extra_updates.items():
            set_clauses.append(f"{k} = %s")
            params.append(v)

    params.append(ids)
    sql = f"UPDATE posts SET {', '.join(set_clauses)} WHERE id = ANY(%s);"

    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, tuple(params))
            count = cur.rowcount
        conn.commit()
    return count


def check_stage_consistency(db_url: Optional[str] = None) -> int:
    """
    Check for mismatches between old 'status' and new 'stage' columns in posts table.
    Returns the count of mismatched rows (0 means perfectly consistent).
    """
    sql = """
        SELECT count(*) FROM posts
        WHERE NOT (
            (stage = 'new' AND status IN ('DISCOVERED', 'SELECTED', 'GENERATING_EMAIL'))
            OR (stage = 'drafted' AND status = 'EMAIL_GENERATED')
            OR (stage = 'needs_answers' AND status = 'REQUIRES_QUESTIONNAIRE')
            OR (stage = 'sent' AND status = 'SENT')
            OR (stage = 'applied' AND status = 'APPLIED')
            OR (stage = 'external' AND status IN ('EXTERNAL_APPLY', 'NOT_FOUND'))
            OR (stage = 'dismissed' AND status IN ('REJECTED', 'CANCELLED'))
        );
    """
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            count = cur.fetchone()[0]
            if count > 0:
                print(f"WARNING: Detected {count} stage/status inconsistencies in posts table!")
            return count
