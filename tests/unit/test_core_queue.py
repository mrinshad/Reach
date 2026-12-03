"""Unit tests for reach.core.queue (Step 3.5).

Verifies:
1. Enqueue and double-click guard.
2. Sequential execution (one task at a time).
3. Cancelling queued and active tasks.
4. Pausing and resuming tasks.
5. Start-up cleanups and crash recovery.
"""

import os
import time
import uuid
import pytest
from urllib.parse import quote_plus
from reach.core.config import DEFAULT_DB_URL
from reach.core.db import _pools, get_connection
from reach.core.queue import TaskQueue, register_runner


def _build_isolated_queue_url(schema_name: str) -> str:
    base_url = os.getenv("DATABASE_URL", DEFAULT_DB_URL)
    sep = "&" if "?" in base_url else "?"
    opts = quote_plus(f"-csearch_path={schema_name},public")
    return f"{base_url}{sep}options={opts}"


@pytest.fixture(scope="module")
def isolated_queue_db():
    schema_name = f"reach_test_q_{uuid.uuid4().hex[:8]}"
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema_name};")
            cur.execute(f"CREATE TABLE IF NOT EXISTS {schema_name}.tasks (LIKE public.tasks INCLUDING ALL);")
        conn.commit()
    iso_url = _build_isolated_queue_url(schema_name)
    try:
        yield iso_url
    finally:
        pool_obj = _pools.pop(iso_url, None)
        if pool_obj is not None:
            pool_obj.closeall()
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE;")
            conn.commit()


@pytest.fixture
def queue_instance(isolated_queue_db):
    q = TaskQueue(db_url=isolated_queue_db)
    yield q
    q.stop(timeout=2.0)


def test_enqueue_and_double_click_guard(queue_instance, isolated_queue_db):
    """Verify task enqueueing and double-click deduplication guard."""
    unique_key = f"double_click_{uuid.uuid4().hex[:8]}"
    params = {"target": unique_key, "count": 5}

    res1 = queue_instance.enqueue_task(
        task_type="test_crawler",
        task_name=f"Test Crawl {unique_key}",
        parameters=params,
        runner="mock_runner",
    )
    assert res1["status"] == "queued"
    assert "task_id" in res1
    t_id = res1["task_id"]

    try:
        # Double-click guard check: identical task while first is queued
        res2 = queue_instance.enqueue_task(
            task_type="test_crawler",
            task_name=f"Test Crawl {unique_key}",
            parameters=params,
            runner="mock_runner",
        )
        assert res2["status"] == "already_queued"
        assert res2["task_id"] == t_id
    finally:
        with get_connection(isolated_queue_db) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM tasks WHERE id = %s;", (t_id,))
            conn.commit()


def test_sequential_execution_one_at_a_time(queue_instance, isolated_queue_db):
    """Verify tasks run one at a time sequentially with no overlap."""
    history = []
    runner_name = f"runner_{uuid.uuid4().hex[:8]}"

    def mock_runner(task_id, task_manager=None, parameters=None):
        idx = parameters.get("index")
        start = time.time()
        time.sleep(0.15)
        end = time.time()
        history.append((idx, start, end))

    register_runner(runner_name, mock_runner)

    task_ids = []
    for i in range(3):
        res = queue_instance.enqueue_task(
            task_type="test_seq",
            task_name=f"Seq Task {i}",
            parameters={"index": i},
            runner=runner_name,
        )
        task_ids.append(res["task_id"])

    try:
        queue_instance.start()
        # Wait for all 3 to finish
        deadline = time.time() + 10.0
        while len(history) < 3 and time.time() < deadline:
            time.sleep(0.05)

        assert len(history) == 3
        # Check sequential order: each task start >= previous task end
        for i in range(1, len(history)):
            prev_end = history[i - 1][2]
            curr_start = history[i][1]
            assert curr_start >= prev_end - 0.01, "Tasks overlapped in sequential queue!"
    finally:
        queue_instance.stop()
        with get_connection(isolated_queue_db) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM tasks WHERE id = ANY(%s);", (task_ids,))
            conn.commit()


def test_cancel_queued_task(queue_instance, isolated_queue_db):
    """Verify cancelling a queued task marks it stopped."""
    res = queue_instance.enqueue_task(
        task_type="test_cancel",
        task_name="Task To Cancel",
        parameters={"item": "cancel_me"},
        runner="mock_runner",
    )
    tid = res["task_id"]
    try:
        cancelled = queue_instance.cancel_queued_task(tid)
        assert cancelled is True

        with get_connection(isolated_queue_db) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status, result_summary FROM tasks WHERE id = %s;", (tid,))
                row = cur.fetchone()
                assert row[0] == "stopped"
                assert "Cancelled by user" in row[1]
    finally:
        with get_connection(isolated_queue_db) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM tasks WHERE id = %s;", (tid,))
            conn.commit()


def test_pause_and_resume(queue_instance, isolated_queue_db):
    """Verify pausing a running task and then resuming it to completion."""
    import threading
    runner_name = f"pause_runner_{uuid.uuid4().hex[:8]}"
    started_event = threading.Event()
    completed_flag = []

    def mock_pausing_runner(task_id, task_manager=None, parameters=None):
        started_event.set()
        # Loop briefly until pause is engaged
        while task_manager and not task_manager.is_paused() and not task_manager.is_cancel_requested():
            time.sleep(0.01)
        if task_manager:
            task_manager.check_pause()
        completed_flag.append(True)

    register_runner(runner_name, mock_pausing_runner)

    res = queue_instance.enqueue_task(
        task_type="test_pause",
        task_name="Task To Pause",
        parameters={},
        runner=runner_name,
    )
    tid = res["task_id"]

    try:
        queue_instance.start()
        # Wait until runner starts
        assert started_event.wait(timeout=3.0) is True

        # Pause active task
        paused = queue_instance.pause_active_task(tid)
        assert paused is True
        assert queue_instance.is_paused() is True

        # Ensure task is held paused
        time.sleep(0.1)
        assert len(completed_flag) == 0

        # Resume task
        resumed = queue_instance.resume_task(tid)
        assert resumed is True

        # Wait for completion
        deadline = time.time() + 3.0
        while not completed_flag and time.time() < deadline:
            time.sleep(0.02)

        assert len(completed_flag) == 1
    finally:
        queue_instance.stop()
        with get_connection(isolated_queue_db) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM tasks WHERE id = %s;", (tid,))
            conn.commit()


def test_startup_cleanups_and_crash_recovery(queue_instance, isolated_queue_db):
    """Verify recovery dialog detection, startup cleanup, and re-enqueueing."""
    fake_crash_id = f"crash_task_{uuid.uuid4().hex[:8]}"

    with get_connection(isolated_queue_db) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO tasks (id, task_type, task_name, status, started_at)
                VALUES (%s, 'crawler', 'Interrupted Crawler Run', 'running', CURRENT_TIMESTAMP);
            """, (fake_crash_id,))
        conn.commit()

    try:
        # Simulate boot cleanup
        cleaned_count = queue_instance.cleanup_at_startup()
        assert cleaned_count >= 1

        # Check recovery detection
        recovery = queue_instance.get_recovery_status()
        assert recovery["has_recoverable"] is True
        task_ids = [t["id"] for t in recovery["tasks"]]
        assert fake_crash_id in task_ids

        # Test resume recovery
        resumed_count = queue_instance.resume_recoverable_tasks()
        assert resumed_count >= 1

        with get_connection(isolated_queue_db) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status FROM tasks WHERE id = %s;", (fake_crash_id,))
                status = cur.fetchone()[0]
                assert status == "queued"
    finally:
        with get_connection(isolated_queue_db) as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM tasks WHERE id = %s;", (fake_crash_id,))
            conn.commit()
