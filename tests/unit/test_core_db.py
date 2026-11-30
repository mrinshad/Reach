import os
import uuid
from reach.core.db import get_connection, run_migrations, set_stage, check_stage_consistency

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


def test_stage_consistency_baseline():
    """Verify all existing posts in reach_dev have matching status and stage."""
    mismatches = check_stage_consistency()
    assert mismatches == 0, f"Expected 0 mismatches, found {mismatches}"


def test_set_stage_dual_write():
    """Verify set_stage correctly dual-writes status and stage in lockstep."""
    test_id = f"test_dual_write_{uuid.uuid4().hex[:8]}"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO posts (id, author_name, full_text, status, stage, category, source, route)
                VALUES (%s, 'Test Author', 'Test JD', 'DISCOVERED', 'new', 'EMAIL_OUTREACH', 'manual', 'email');
            """, (test_id,))
        conn.commit()

    try:
        # 1. Update using stage
        set_stage(test_id, stage="drafted")
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status, stage FROM posts WHERE id = %s;", (test_id,))
                status, stage = cur.fetchone()
                assert status == "EMAIL_GENERATED"
                assert stage == "drafted"

        # 2. Update using status
        set_stage(test_id, status="SENT")
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status, stage, sent_at FROM posts WHERE id = %s;", (test_id,))
                status, stage, sent_at = cur.fetchone()
                assert status == "SENT"
                assert stage == "sent"
                assert sent_at is not None

        # 3. Update to dismissed with reason
        set_stage(test_id, stage="dismissed", rejection_reason="Dismissed by candidate")
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status, stage, rejection_reason, is_dismissed FROM posts WHERE id = %s;", (test_id,))
                status, stage, reason, is_dismissed = cur.fetchone()
                assert status == "REJECTED"
                assert stage == "dismissed"
                assert reason == "Dismissed by candidate"
                assert is_dismissed is True

        assert check_stage_consistency() == 0
    finally:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM posts WHERE id = %s;", (test_id,))
            conn.commit()
