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


def test_question_bank_single_store():
    """Verify screening questions are stored relationally with DELETED status and match baseline count."""
    from reach.apply.question_bank_store import (
        delete_screening_question,
        get_aggregated_question_bank,
        upsert_screening_question,
    )

    # 1. Capture current question bank count
    bank = get_aggregated_question_bank()
    base_count = bank["total_count"]

    # 2. Upsert a temporary test question
    test_key = f"test_q_{uuid.uuid4().hex[:8]}"
    created = upsert_screening_question(
        question_text=f"Is this a temporary test question? {test_key}",
        category="profile",
        answer="Yes definitely",
        status="ANSWERED"
    )
    assert created["status"] == "ANSWERED"

    try:
        # Bank total count increments by 1
        bank_updated = get_aggregated_question_bank()
        assert bank_updated["total_count"] == base_count + 1

        # 3. Soft-delete the question -> marks status = 'DELETED'
        deleted = delete_screening_question(created["id"])
        assert deleted is True

        # 4. Bank total count returns to base_count
        bank_after_delete = get_aggregated_question_bank()
        assert bank_after_delete["total_count"] == base_count
    finally:
        # 5. Clean up row completely from DB
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM screening_questions WHERE id = %s;", (created["id"],))
            conn.commit()


def test_tasks_table_and_activity_logs_view():
    """Verify tasks table exists with runner column and activity_logs updatable view preserves baseline."""
    from reach.track.activity import get_activity_logs

    # 1. activity_logs view count matches underlying tasks table
    logs_res = get_activity_logs(limit=5)
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM tasks;")
            tasks_total = cur.fetchone()[0]
    assert logs_res["total"] == tasks_total
    assert len(logs_res["runs"]) == min(5, tasks_total)

    # 2. Test view updatability (insert, update, delete via activity_logs view)
    test_task_id = f"test_task_{uuid.uuid4().hex[:8]}"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO activity_logs (id, task_type, task_name, status)
                VALUES (%s, 'test_crawl', 'Test Crawl Task', 'queued');
            """, (test_task_id,))
            cur.execute("SELECT runner, status FROM tasks WHERE id = %s;", (test_task_id,))
            runner, status = cur.fetchone()
            assert runner is None
            assert status == "queued"

            cur.execute("""
                UPDATE activity_logs SET status = 'completed' WHERE id = %s;
            """, (test_task_id,))
            cur.execute("SELECT status FROM tasks WHERE id = %s;", (test_task_id,))
            assert cur.fetchone()[0] == "completed"

            cur.execute("DELETE FROM activity_logs WHERE id = %s;", (test_task_id,))
            cur.execute("SELECT count(*) FROM tasks WHERE id = %s;", (test_task_id,))
            assert cur.fetchone()[0] == 0
        conn.commit()
