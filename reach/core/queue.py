"""Reach Core Sequential Task Queue Engine (reach/core/queue.py).

Provides a single-worker, database-backed sequential task queue.
All tasks and queue states are stored directly in the PostgreSQL 'tasks' table.
Eliminates file-based backups and multi-lane concurrency hazards.
"""

import os
import sys
import time
import json
import uuid
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple

from reach.core.db import get_connection

RUNNER_REGISTRY: Dict[str, Callable] = {}


def register_runner(name: str, func: Callable):
    """Register a task runner function in the queue runner registry."""
    RUNNER_REGISTRY[name] = func


def get_runner(name: str) -> Optional[Callable]:
    """Retrieve a registered task runner function by name."""
    return RUNNER_REGISTRY.get(name)


class TaskQueue:
    """Sequential database-backed task queue with a single worker thread."""

    def __init__(self, db_url: Optional[str] = None):
        self.db_url = db_url
        self._lock = threading.RLock()
        self._wake_event = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()  # set = running, clear = paused
        self._cancel_event = threading.Event()

        self._current_task_id: Optional[str] = None
        self._current_runner_name: Optional[str] = None
        self._active_logs = deque(maxlen=200)
        self._active_proc = None
        self._active_context = None

        self._running = False
        self._worker_thread: Optional[threading.Thread] = None

    def start(self):
        """Start the single background worker thread."""
        with self._lock:
            if self._running:
                return
            self._running = True
            self.cleanup_at_startup()
            self._worker_thread = threading.Thread(
                target=self._worker_loop, name="ReachQueueWorker", daemon=True
            )
            self._worker_thread.start()

    def stop(self, timeout: float = 5.0):
        """Stop the background worker thread."""
        with self._lock:
            self._running = False
            self._wake_event.set()
        if self._worker_thread and self._worker_thread.is_alive():
            self._worker_thread.join(timeout=timeout)

    # -------------------------------------------------------------------------
    # Enqueue & Double-Click Guard
    # -------------------------------------------------------------------------
    def enqueue_task(
        self,
        task_type: str,
        task_name: str,
        parameters: Optional[Dict[str, Any]] = None,
        runner: Optional[str] = None,
        runner_func: Optional[Callable] = None,
        args: Optional[Tuple[Any, ...]] = None,
        short_name: Optional[str] = None,
        snippet: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Enqueue a task into the 'tasks' table.
        Double-click guard: Rejects if an identical task (same type + parameters)
        is already queued or running.
        """
        params = dict(parameters or {})
        if args is not None and "_args" not in params:
            params["_args"] = list(args)
        if metadata:
            params["_metadata"] = metadata

        clean_type = (task_type or "general").strip().lower()
        runner_name = runner or (getattr(runner_func, "__name__", None) if runner_func else None) or self._resolve_runner_name(clean_type, params)

        with self._lock:
            with get_connection(self.db_url) as conn:
                with conn.cursor() as cur:
                    # Double-click guard query (skipped for explicit retry task_id)
                    if not task_id:
                        cur.execute("""
                            SELECT id, task_name, status FROM tasks
                            WHERE task_type = %s
                              AND status IN ('queued', 'running', 'paused')
                              AND parameters = %s::jsonb
                            LIMIT 1;
                        """, (clean_type, json.dumps(params)))
                        existing = cur.fetchone()
                        if existing:
                            return {
                                "status": "already_queued",
                                "queued": True,
                                "position": self._get_queue_position(existing[0]),
                                "task_id": existing[0],
                                "task_name": existing[1],
                                "message": f"Task is already {existing[2]}.",
                            }

                    # Enqueue new task (or reset existing task on retry)
                    new_id = task_id or f"task_{uuid.uuid4().hex[:12]}"
                    cur.execute("""
                        INSERT INTO tasks (
                            id, task_type, task_name, short_name, runner,
                            parameters, status, created_at
                        ) VALUES (%s, %s, %s, %s, %s, %s::jsonb, 'queued', CURRENT_TIMESTAMP)
                        ON CONFLICT (id) DO UPDATE SET
                            task_type = EXCLUDED.task_type,
                            task_name = EXCLUDED.task_name,
                            short_name = EXCLUDED.short_name,
                            runner = EXCLUDED.runner,
                            parameters = EXCLUDED.parameters,
                            status = 'queued',
                            started_at = NULL,
                            finished_at = NULL,
                            created_at = CURRENT_TIMESTAMP
                        RETURNING id;
                    """, (
                        new_id, clean_type, task_name, short_name or task_name[:30],
                        runner_name, json.dumps(params)
                    ))
                    conn.commit()

            # Wake worker
            self._wake_event.set()

            # Calculate queue position
            pos = self._get_queue_position(new_id)
            return {
                "status": "queued",
                "queued": pos > 1,
                "position": pos,
                "task_id": new_id,
                "task_name": task_name,
                "queue_position": pos,
                "message": f"Enqueued at position {pos}.",
            }

    def _get_queue_position(self, task_id: str) -> int:
        try:
            with get_connection(self.db_url) as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        SELECT count(*) FROM tasks
                        WHERE status = 'queued'
                          AND created_at <= (SELECT created_at FROM tasks WHERE id = %s);
                    """, (task_id,))
                    row = cur.fetchone()
                    return row[0] if row else 1
        except Exception:
            return 1

    def _resolve_runner_name(self, task_type: str, params: Dict[str, Any]) -> str:
        t = task_type.lower()
        source = str(params.get("source") or params.get("_metadata", {}).get("source", "")).lower()

        if t in ("crawler", "scraper", "easy_apply_scraper"):
            if source == "infopark":
                return "run_infopark_scraper"
            elif source in ("linkedin_jobs", "easy_apply"):
                return "run_linkedin_easy_apply_scraper"
            elif source in ("indeed", "indeed_jobs"):
                return "run_indeed_apply_scraper"
            return "run_linkedin_scraper"
        elif t in ("chatgpt", "chatgpt_batch"):
            return "run_chatgpt_batch"
        elif t == "gmail_send":
            return "run_send_single_draft"
        elif t in ("gmail", "gmail_batch", "gmail_send_batch"):
            return "run_send_batch_drafts"
        elif t == "gmail_draft":
            return "run_open_gmail_draft"
        elif t == "easy_apply":
            return "run_single_easy_apply"
        elif t == "easy_apply_batch":
            return "run_batch_easy_apply"
        elif t == "indeed_apply":
            return "run_single_indeed_apply"
        elif t == "indeed_apply_batch":
            return "run_batch_indeed_apply"
        elif t == "answer_questions":
            return "run_answer_pending_questions"
        elif t == "service_login":
            return "run_interactive_login"
        return t

    # -------------------------------------------------------------------------
    # Worker Loop
    # -------------------------------------------------------------------------
    def _worker_loop(self):
        """Worker thread executing queued tasks one by one."""
        while self._running:
            task = self._fetch_next_task()
            if not task:
                self._wake_event.wait(timeout=1.0)
                self._wake_event.clear()
                continue

            task_id, task_type, task_name, runner_name, params = task
            self._execute_single_task(task_id, task_type, task_name, runner_name, params)

    def _fetch_next_task(self) -> Optional[Tuple[str, str, str, str, Dict[str, Any]]]:
        """Fetch next task with status = 'queued' in FIFO order."""
        try:
            with get_connection(self.db_url) as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        SELECT id, task_type, task_name, runner, parameters
                        FROM tasks
                        WHERE status = 'queued'
                        ORDER BY created_at ASC
                        LIMIT 1
                        FOR UPDATE SKIP LOCKED;
                    """)
                    row = cur.fetchone()
                    if not row:
                        return None
                    tid, ttype, tname, trunner, tparams = row
                    return tid, ttype, tname, trunner, (tparams or {})
        except Exception:
            return None

    def _execute_single_task(
        self,
        task_id: str,
        task_type: str,
        task_name: str,
        runner_name: str,
        params: Dict[str, Any],
    ):
        with self._lock:
            self._current_task_id = task_id
            self._current_runner_name = runner_name
            self._active_logs.clear()
            self._pause_event.set()
            self._cancel_event.clear()

        # Update status to 'running'
        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE tasks
                    SET status = 'running', started_at = CURRENT_TIMESTAMP
                    WHERE id = %s;
                """, (task_id,))
            conn.commit()

        self.log(f"🚀 Started sequential task: {task_name}")

        runner = get_runner(runner_name)
        if not runner:
            self.fail_task(f"No runner registered for '{runner_name}'")
            return

        try:
            # Execute runner
            # Most runners accept task_id and/or task_manager=self
            import inspect
            sig = inspect.signature(runner)
            kwargs = {}
            if "task_id" in sig.parameters:
                kwargs["task_id"] = task_id
            if "task_manager" in sig.parameters:
                kwargs["task_manager"] = self
            if "parameters" in sig.parameters:
                kwargs["parameters"] = params
            elif "params" in sig.parameters:
                kwargs["params"] = params

            # Also pass any specific parameters matching runner signature
            for k, v in params.items():
                if k in sig.parameters and k not in kwargs:
                    kwargs[k] = v

            pos_args = params.get("_args") or []
            if pos_args and not any(k in params for k in sig.parameters if k not in ("task_id", "task_manager", "parameters", "params")):
                runner(*pos_args)
            else:
                runner(**kwargs)

            # If runner didn't explicitly finish or fail, mark completed
            with self._lock:
                if self.is_cancel_requested():
                    self._mark_task_status(task_id, "stopped", "Task stopped by user request.")
                elif self._current_task_id == task_id:
                    self._mark_task_status(task_id, "completed", "Task finished successfully.")
        except Exception as e:
            if self.is_cancel_requested():
                self._mark_task_status(task_id, "stopped", "Task stopped by user request.")
            else:
                self.log(f"❌ Error in task execution: {e}")
                self._mark_task_status(task_id, "error", str(e))
        finally:
            with self._lock:
                self._current_task_id = None
                self._current_runner_name = None
                self._active_proc = None
                self._active_context = None

    def _mark_task_status(self, task_id: str, status: str, summary: Optional[str] = None):
        logs_list = list(self._active_logs)
        try:
            with get_connection(self.db_url) as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        UPDATE tasks
                        SET status = %s,
                            finished_at = CURRENT_TIMESTAMP,
                            duration_seconds = EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - started_at)),
                            result_summary = COALESCE(%s, result_summary),
                            logs = %s
                        WHERE id = %s;
                    """, (status, summary, logs_list, task_id))
                conn.commit()
        except Exception:
            pass

    # -------------------------------------------------------------------------
    # Task Control Operations (Cancel, Pause, Resume)
    # -------------------------------------------------------------------------
    def cancel_active_task(self, task_id: Optional[str] = None) -> bool:
        """Cancel the currently running task."""
        with self._lock:
            if not self._current_task_id:
                return False
            if task_id and task_id != self._current_task_id:
                return False

            self._cancel_event.set()
            self._pause_event.set()  # Unblock if paused
            tid = self._current_task_id

            # Terminate active subprocess if any
            if self._active_proc:
                try:
                    self._active_proc.terminate()
                except Exception:
                    pass

            # Close active playwright browser context if any
            if self._active_context:
                try:
                    self._active_context.close()
                except Exception:
                    pass

        self._mark_task_status(tid, "stopped", "Cancelled by user.")
        return True

    def cancel_queued_task(self, task_id: str) -> bool:
        """Cancel a queued task before it executes."""
        if not task_id:
            return False
        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE tasks
                    SET status = 'stopped',
                        finished_at = CURRENT_TIMESTAMP,
                        result_summary = 'Cancelled by user while queued.'
                    WHERE id = %s AND status = 'queued';
                """, (task_id,))
                count = cur.rowcount
            conn.commit()
        return count > 0

    def cancel_paused_task(self, task_id: Optional[str] = None) -> bool:
        """Cancel a currently paused task."""
        return self.cancel_active_task(task_id)

    def pause_active_task(self, task_id: Optional[str] = None) -> bool:
        """Pause the currently running task."""
        with self._lock:
            if not self._current_task_id:
                return False
            if task_id and task_id != self._current_task_id:
                return False
            self._pause_event.clear()
            tid = self._current_task_id

        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE tasks SET status = 'paused' WHERE id = %s;", (tid,))
            conn.commit()
        self.log("⏸️ Task paused by user.")
        return True

    def resume_task(self, task_id: Optional[str] = None) -> bool:
        """Resume a paused task."""
        with self._lock:
            if not self._current_task_id:
                return False
            if task_id and task_id != self._current_task_id:
                return False
            self._pause_event.set()
            tid = self._current_task_id

        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE tasks SET status = 'running' WHERE id = %s;", (tid,))
            conn.commit()
        self.log("▶️ Task resumed.")
        return True

    def clear_queue(self) -> int:
        """Cancel all queued tasks."""
        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE tasks
                    SET status = 'stopped',
                        finished_at = CURRENT_TIMESTAMP,
                        result_summary = 'Cleared from queue.'
                    WHERE status = 'queued';
                """)
                count = cur.rowcount
            conn.commit()
        return count

    def clear_task(self):
        """Reset active state if idle."""
        with self._lock:
            if not self._current_task_id:
                self._active_logs.clear()

    @property
    def _current_run_id(self) -> Optional[str]:
        return self._current_task_id

    def set_total_posts(self, count: int):
        with self._lock:
            tid = self._current_task_id
        if tid:
            with get_connection(self.db_url) as conn:
                with conn.cursor() as cur:
                    cur.execute("UPDATE tasks SET total_items = %s WHERE id = %s;", (count, tid))
                conn.commit()

    def update_progress(self, completed: int, total: Optional[int] = None):
        with self._lock:
            tid = self._current_task_id
        if tid:
            with get_connection(self.db_url) as conn:
                with conn.cursor() as cur:
                    if total is not None:
                        cur.execute("UPDATE tasks SET completed_items = %s, total_items = %s WHERE id = %s;", (completed, total, tid))
                    else:
                        cur.execute("UPDATE tasks SET completed_items = %s WHERE id = %s;", (completed, tid))
                conn.commit()

    def set_current_step(self, step: str):
        self.log(step)

    def update_step(self, step: str):
        self.log(step)

    def set_mode(self, mode: str) -> Dict[str, Any]:
        """In sequential mode, execution mode is fixed sequential (no-op)."""
        return {"mode": "sequential", "active_lanes": 1}

    def get_queue_summary(self, running_remaining: float = 0.0) -> List[Dict[str, Any]]:
        """Return list of queued items for drawer."""
        return self.get_state().get("queued_tasks", [])

    # -------------------------------------------------------------------------
    # Runner Helpers & Watchdog Hooks
    # -------------------------------------------------------------------------
    def log(self, message: str):
        """Append log line to active task logs."""
        ts = datetime.now().strftime("%H:%M:%S")
        line = f"[{ts}] {message}"
        with self._lock:
            self._active_logs.append(line)
            tid = self._current_task_id

        # Periodically persist log in DB if active
        if tid:
            try:
                with get_connection(self.db_url) as conn:
                    with conn.cursor() as cur:
                        cur.execute("""
                            UPDATE tasks
                            SET logs = array_append(COALESCE(logs, '{}'::text[]), %s)
                            WHERE id = %s;
                        """, (line, tid))
                    conn.commit()
            except Exception:
                pass

    def start_task(
        self,
        task_name: str,
        total_items: int = 1,
        short_name: Optional[str] = None,
        snippet: Optional[str] = None,
    ):
        with self._lock:
            tid = self._current_task_id
        if tid:
            with get_connection(self.db_url) as conn:
                with conn.cursor() as cur:
                    cur.execute("""
                        UPDATE tasks
                        SET task_name = %s,
                            short_name = COALESCE(%s, short_name),
                            total_items = %s
                        WHERE id = %s;
                    """, (task_name, short_name, total_items, tid))
                conn.commit()

    def finish_task(self, summary: str = "Completed", crawl_stats: Optional[Dict[str, Any]] = None, **kwargs):
        self.log(f"✓ {summary}")
        with self._lock:
            tid = self._current_task_id
        if tid:
            try:
                logs_list = list(self._active_logs)
                with get_connection(self.db_url) as conn:
                    with conn.cursor() as cur:
                        if crawl_stats:
                            cur.execute("""
                                UPDATE tasks
                                SET status = 'completed',
                                    finished_at = CURRENT_TIMESTAMP,
                                    duration_seconds = EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - started_at)),
                                    result_summary = %s,
                                    crawl_stats = %s::jsonb,
                                    logs = %s
                                WHERE id = %s;
                            """, (summary, json.dumps(crawl_stats), logs_list, tid))
                        else:
                            cur.execute("""
                                UPDATE tasks
                                SET status = 'completed',
                                    finished_at = CURRENT_TIMESTAMP,
                                    duration_seconds = EXTRACT(EPOCH FROM (CURRENT_TIMESTAMP - started_at)),
                                    result_summary = %s,
                                    logs = %s
                                WHERE id = %s;
                            """, (summary, logs_list, tid))
                    conn.commit()
            except Exception:
                pass

    def fail_task(self, error_message: str):
        self.log(f"❌ {error_message}")
        with self._lock:
            tid = self._current_task_id
        if tid:
            self._mark_task_status(tid, "error", error_message)

    def is_cancel_requested(self) -> bool:
        return self._cancel_event.is_set()

    def is_paused(self) -> bool:
        return not self._pause_event.is_set()

    def check_pause(self):
        """Block if paused until resumed or cancelled."""
        while not self._pause_event.is_set():
            if self._cancel_event.is_set():
                break
            time.sleep(0.5)

    def set_active_proc(self, proc):
        with self._lock:
            self._active_proc = proc

    def clear_active_proc(self):
        with self._lock:
            self._active_proc = None

    def set_active_context(self, context):
        with self._lock:
            self._active_context = context

    def clear_active_context(self):
        with self._lock:
            self._active_context = None

    # -------------------------------------------------------------------------
    # State & Recovery
    # -------------------------------------------------------------------------
    def get_state(self) -> Dict[str, Any]:
        """Return live queue state for dashboard and task drawer."""
        with self._lock:
            current_id = self._current_task_id
            logs = list(self._active_logs)

        current_task_info = None
        queued_tasks = []
        status = "idle"

        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                if current_id:
                    cur.execute("""
                        SELECT id, task_type, task_name, short_name, status,
                               total_items, completed_items, started_at
                        FROM tasks WHERE id = %s;
                    """, (current_id,))
                    row = cur.fetchone()
                    if row:
                        status = row[4]
                        current_task_info = {
                            "id": row[0],
                            "type": row[1],
                            "name": row[2],
                            "short_name": row[3],
                            "status": row[4],
                            "total_items": row[5] or 0,
                            "completed_items": row[6] or 0,
                            "started_at": row[7].isoformat() if row[7] else None,
                        }

                # Fetch queued tasks
                cur.execute("""
                    SELECT id, task_type, task_name, short_name, created_at, parameters
                    FROM tasks
                    WHERE status = 'queued'
                    ORDER BY created_at ASC;
                """)
                for r in cur.fetchall():
                    queued_tasks.append({
                        "id": r[0],
                        "type": r[1],
                        "task_name": r[2],
                        "short_name": r[3],
                        "created_at": r[4].isoformat() if r[4] else None,
                        "parameters": r[5] or {},
                    })

        return {
            "active_count": 1 if current_task_info else 0,
            "active_tasks": [current_task_info] if current_task_info else [],
            "completed_items": current_task_info["completed_items"] if current_task_info else 0,
            "crawl_stats": None,
            "current_step": "",
            "elapsed_seconds": 0.0,
            "error": None,
            "estimated_remaining_seconds": 0.0,
            "estimated_total_seconds": 0.0,
            "eta_confidence": "idle" if status == "idle" else ("paused" if status == "paused" else "active"),
            "eta_display": "" if status == "idle" else ("Paused" if status == "paused" else "Running..."),
            "eta_short": "" if status == "idle" else ("Paused" if status == "paused" else "Running..."),
            "finished_at": None,
            "has_paused_tasks": (status == "paused"),
            "is_paused": (status == "paused"),
            "log_id": current_id,
            "logs": logs,
            "max_concurrent": 1,
            "mode": "sequential",
            "paused_tasks": [current_task_info] if status == "paused" and current_task_info else [],
            "queue": queued_tasks,
            "queue_length": len(queued_tasks),
            "short_name": current_task_info["short_name"] if current_task_info else "",
            "snippet": "",
            "started_at": current_task_info["started_at"] if current_task_info else None,
            "status": status,
            "task_name": current_task_info["name"] if current_task_info else "",
            "total_items": current_task_info["total_items"] if current_task_info else 0,
        }

    def cleanup_at_startup(self) -> int:
        """Mark orphaned running tasks as stopped/interrupted at server boot."""
        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE tasks
                    SET status = 'stopped',
                        finished_at = CURRENT_TIMESTAMP,
                        result_summary = 'Interrupted by server restart'
                    WHERE status IN ('running', 'paused');
                """)
                count = cur.rowcount
            conn.commit()
        return count

    def get_recovery_status(self) -> Dict[str, Any]:
        """Detect interrupted tasks for the startup crash recovery dialog."""
        interrupted = []
        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id, task_type, task_name, short_name, parameters, created_at
                    FROM tasks
                    WHERE result_summary = 'Interrupted by server restart'
                      AND finished_at >= NOW() - INTERVAL '24 hours'
                    ORDER BY finished_at DESC;
                """)
                for r in cur.fetchall():
                    interrupted.append({
                        "id": r[0],
                        "task_type": r[1],
                        "task_name": r[2],
                        "short_name": r[3],
                        "parameters": r[4] or {},
                        "created_at": r[5].isoformat() if r[5] else None,
                    })

        return {
            "count": len(interrupted),
            "has_recoverable": len(interrupted) > 0,
            "interrupted_count": len(interrupted),
            "tasks": interrupted,
        }

    def resume_recoverable_tasks(self) -> int:
        """Re-enqueue interrupted tasks from recovery dialog."""
        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE tasks
                    SET status = 'queued',
                        started_at = NULL,
                        finished_at = NULL,
                        result_summary = 'Recovered and re-queued after restart',
                        created_at = CURRENT_TIMESTAMP
                    WHERE result_summary = 'Interrupted by server restart'
                      AND finished_at >= NOW() - INTERVAL '24 hours';
                """)
                count = cur.rowcount
            conn.commit()
        if count > 0:
            self._wake_event.set()
        return count

    def discard_recoverable_tasks(self) -> int:
        """Discard interrupted tasks without re-running."""
        with get_connection(self.db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    UPDATE tasks
                    SET result_summary = 'Interrupted (dismissed by user)'
                    WHERE result_summary = 'Interrupted by server restart'
                      AND finished_at >= NOW() - INTERVAL '24 hours';
                """)
                count = cur.rowcount
            conn.commit()
        return count


# Global queue instance
new_queue = TaskQueue()
