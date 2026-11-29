"""
Background Automation Task Runner

Manages background execution of Playwright automation workflows (LinkedIn Scraper,
ChatGPT Email Generator, Gmail Draft Composer) in strictly headed mode (headless=False)
while providing real-time status and logs to the FastAPI dashboard.
"""

from src.db import update_post_email
import os
import sys
import re
import json
import subprocess
import time
import random
import threading
from typing import List, Dict, Any, Optional
from playwright.sync_api import sync_playwright

from src.db import (
    get_post_by_id,
    get_posts_by_ids,
    save_chatgpt_response,
    mark_post_sent,
    update_post_status,
    get_recently_sent_recipients,
    SEND_COOLDOWN_DAYS,
    create_activity_log,
    update_activity_log_progress,
    finish_activity_log,
)
from .firefox_connector import launch_firefox_context
from .chatgpt_service import (
    navigate_to_conversation,
    send_jd_and_get_email,
    send_followup_and_get_email,
    extract_unsuitable_reason,
    is_unsuitable_response,
    is_experience_rejection,
    get_default_chatgpt_url,
    is_valid_email_draft,
)
from .gmail_service import (
    navigate_to_gmail,
    populate_email_draft,
    send_email_directly,
    discard_open_compose_dialogs,
)
from .health_service import check_firefox_session_cookies
from src.config import load_config, is_headless
from .timing_service import (
    compute_task_timing_estimate,
    estimate_queued_task,
    format_duration_short,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

_EMAIL_REGEX = re.compile(r"^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\.[a-zA-Z0-9-.]+$")


def is_valid_email(email: str) -> bool:
    """
    Validate that an email address has a standard structure and does not contain
    illegal patterns like trailing/leading periods before the @, multiple @ symbols, etc.
    """
    if not email or not isinstance(email, str):
        return False
    email = email.strip()
    if " " in email:
        return False
    parts = email.split("@")
    if len(parts) != 2:
        return False
    local, domain = parts
    if not local or not domain:
        return False
    # Reject trailing/leading dots in local or domain, e.g. yeri.@domain.com or .yeri@domain.com
    if local.startswith(".") or local.endswith("."):
        return False
    if ".." in local or ".." in domain:
        return False
    if domain.startswith(".") or domain.endswith("."):
        return False
    if "." not in domain:
        return False
    return bool(_EMAIL_REGEX.match(email))


_thread_local = threading.local()

def get_current_task_run_id() -> Optional[str]:
    return getattr(_thread_local, "current_run_id", None)

def get_current_task_lane() -> Optional[str]:
    return getattr(_thread_local, "current_lane", None)

def get_task_lane(item: Dict[str, Any]) -> str:
    metadata = item.get("metadata") or {}
    source = str(metadata.get("source") or "").lower()
    task_type = str(item.get("type") or "").lower()
    name = str(item.get("name") or "").lower()

    if "linkedin" in source or "linkedin" in name or "easy" in source or "easy_apply" in task_type:
        return "linkedin"
    elif "indeed" in source or "indeed" in name:
        return "indeed"
    elif "chatgpt" in task_type or "chatgpt" in name or "gmail" in task_type or "gmail" in name:
        return "ai_outreach"
    else:
        return "general"


class TaskManager:
    """Thread-safe multi-lane task manager with strict domain mutexes and strain governor."""
    def __init__(self):
        self._lock = threading.RLock()
        self._queue_lock = threading.RLock()
        self.queue: List[Dict[str, Any]] = []
        self.active_tasks: Dict[str, Dict[str, Any]] = {}
        self.max_concurrent: int = 1
        self.concurrency_mode: str = "sequential"
        self._lane_locks = {
            "linkedin": threading.Lock(),
            "indeed": threading.Lock(),
            "ai_outreach": threading.Lock(),
            "general": threading.Semaphore(2),
        }
        self._task_cancel_events: Dict[str, threading.Event] = {}
        self._task_pause_events: Dict[str, threading.Event] = {}
        self._task_procs: Dict[str, Any] = {}
        self._task_contexts: Dict[str, Any] = {}
        self._worker_thread: Optional[threading.Thread] = None
        self._cancel_requested = threading.Event()
        self._pause_event = threading.Event()
        self._pause_event.set()
        self._paused_tasks: Dict[str, Dict[str, Any]] = {}
        self._active_proc: Optional[Any] = None
        self._active_context: Optional[Any] = None
        self._current_task: Optional[Dict[str, Any]] = None
        self._current_run_id: Optional[str] = None
        self._current_task_type: Optional[str] = None
        self._current_task_params: Optional[Dict[str, Any]] = None
        self.state: Dict[str, Any] = {
            "status": "idle",
            "task_name": "",
            "short_name": "",
            "snippet": "",
            "current_step": "",
            "total_items": 0,
            "completed_items": 0,
            "logs": [],
            "error": None,
            "started_at": None,
            "finished_at": None,
            "crawl_stats": None,
        }

        # Try to load saved concurrency mode from DB settings
        try:
            from src.db.settings import get_setting
            saved_mode = get_setting("concurrency_mode")
            if saved_mode in ("sequential", "balanced", "turbo"):
                self.concurrency_mode = saved_mode
                self.max_concurrent = 1 if saved_mode == "sequential" else (3 if saved_mode == "turbo" else 2)
        except Exception:
            pass

        self.recoverable_tasks: List[Dict[str, Any]] = []

        # Stage recoverable tasks from persistent backup for interactive confirmation (NO auto-dispatch)
        self._load_recovery_staging()

    def _get_backup_filepath(self) -> str:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return os.path.join(root, "src", ".task_queue_backup.json")

    def _get_recovery_filepath(self) -> str:
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        return os.path.join(root, "src", ".task_queue_recovery.json")

    def _save_queue_backup(self):
        try:
            backup_file = self._get_backup_filepath()
            serializable_queue = []
            with self._queue_lock:
                for item in self.queue:
                    serializable_queue.append({
                        "id": item["id"],
                        "type": item["type"],
                        "name": item["name"],
                        "short_name": item.get("short_name", ""),
                        "snippet": item.get("snippet", ""),
                        "args": list(item.get("args", ())),
                        "kwargs": item.get("kwargs", {}),
                        "metadata": item.get("metadata", {}),
                        "enqueued_at": item.get("enqueued_at", time.time()),
                    })
            serializable_active = []
            with self._lock:
                for r_id, t_info in self.active_tasks.items():
                    raw = t_info.get("raw_item") or {}
                    serializable_active.append({
                        "id": r_id,
                        "type": raw.get("type") or t_info.get("type", "crawler"),
                        "name": raw.get("name") or t_info.get("task_name", "Task"),
                        "short_name": raw.get("short_name") or t_info.get("short_name", ""),
                        "snippet": raw.get("snippet") or t_info.get("snippet", ""),
                        "args": list(raw.get("args") or t_info.get("args") or []),
                        "kwargs": raw.get("kwargs") or t_info.get("kwargs") or {},
                        "metadata": raw.get("metadata") or t_info.get("metadata", {}),
                        "enqueued_at": raw.get("enqueued_at") or t_info.get("started_at", time.time()),
                        "interrupted": True,
                    })
            tmp_f = backup_file + ".tmp"
            with open(tmp_f, "w", encoding="utf-8") as f:
                json.dump({"queue": serializable_queue, "active": serializable_active}, f, indent=2)
            os.replace(tmp_f, backup_file)
        except Exception:
            pass

    def _load_recovery_staging(self):
        """
        Check for interrupted or preserved tasks from previous session in recovery file, backup file, or DB.
        Stages them in self.recoverable_tasks for interactive confirmation when user opens UI.
        DOES NOT auto-dispatch to keep startup clean, quiet, and low-memory.
        """
        recovery_file = self._get_recovery_filepath()
        backup_file = self._get_backup_filepath()
        tasks = []

        # 1. Dedicated recovery file
        if os.path.exists(recovery_file):
            try:
                with open(recovery_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                tasks = data.get("recovery_queue", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
            except Exception:
                tasks = []

        # 2. PostgreSQL settings backup if empty
        if not tasks:
            try:
                from src.db.settings import get_setting
                db_data_str = get_setting("task_queue_recovery")
                if db_data_str:
                    db_data = json.loads(db_data_str)
                    tasks = db_data.get("recovery_queue", []) if isinstance(db_data, dict) else (db_data if isinstance(db_data, list) else [])
            except Exception:
                pass

        # 3. Queue backup file if empty
        if not tasks and os.path.exists(backup_file):
            try:
                with open(backup_file, "r", encoding="utf-8") as f:
                    data = json.load(f)
                active_raw = data.get("active", []) if isinstance(data, dict) else []
                queued_raw = data.get("queue", []) if isinstance(data, dict) else (data if isinstance(data, list) else [])
                # Crucial: Active in-flight tasks were interrupted mid-run. Mark them and place at the head of the queue!
                for at in active_raw:
                    at["interrupted"] = True
                tasks = active_raw + queued_raw
            except Exception:
                tasks = []

        if not tasks:
            return

        # Mark any lingering dead "running" activity logs in PostgreSQL as stopped
        try:
            from src.db.activity_logs import cleanup_orphaned_running_logs
            cleanup_orphaned_running_logs(older_than_minutes=0)
        except Exception:
            pass

        with self._queue_lock:
            self.recoverable_tasks = []
            for t in tasks:
                t_type = t.get("type", "crawler")
                meta = t.get("metadata", {})
                is_interrupted = bool(t.get("interrupted"))
                item = {
                    "id": t.get("id") or f"task_rec_{int(time.time() * 1000)}_{random.randint(1000, 9999)}",
                    "type": t_type,
                    "name": t.get("name", "Task"),
                    "short_name": t.get("short_name", "Crawler"),
                    "snippet": t.get("snippet", ""),
                    "args": t.get("args", ()),
                    "kwargs": t.get("kwargs", {}),
                    "metadata": meta,
                    "enqueued_at": t.get("enqueued_at", time.time()),
                    "interrupted": is_interrupted,
                }
                self.recoverable_tasks.append(item)

            if self.recoverable_tasks:
                interrupted_c = sum(1 for t in self.recoverable_tasks if t.get("interrupted"))
                extra_msg = f" (including {interrupted_c} in-flight task(s) interrupted mid-run)" if interrupted_c > 0 else ""
                print(f"ℹ️ Preserved {len(self.recoverable_tasks)} task(s) from previous session{extra_msg}. Staged for interactive user confirmation.")

    def get_recovery_status(self) -> Dict[str, Any]:
        """Return whether recoverable tasks from previous session are waiting for user action."""
        with self._queue_lock:
            interrupted_c = sum(1 for t in self.recoverable_tasks if t.get("interrupted"))
            return {
                "has_recoverable": len(self.recoverable_tasks) > 0,
                "count": len(self.recoverable_tasks),
                "interrupted_count": interrupted_c,
                "tasks": [
                    {
                        "id": t["id"],
                        "name": t["name"],
                        "short_name": t.get("short_name", ""),
                        "snippet": t.get("snippet", ""),
                        "type": t.get("type", "crawler"),
                        "metadata": t.get("metadata", {}),
                        "enqueued_at": t.get("enqueued_at", time.time()),
                        "interrupted": bool(t.get("interrupted")),
                    }
                    for t in self.recoverable_tasks
                ]
            }

    def resume_recoverable_tasks(self) -> int:
        """Move staged recoverable tasks into the live execution queue and begin processing."""
        with self._queue_lock:
            if not self.recoverable_tasks:
                return 0
            count = len(self.recoverable_tasks)
            for t in self.recoverable_tasks:
                runner = self._resolve_runner_for_item(t)
                args = t.get("args") or ()
                if not args:
                    meta = t.get("metadata", {})
                    source = meta.get("source", "linkedin")
                    query = meta.get("query")
                    loc = meta.get("location")
                    time_filter = meta.get("time_filter", "24h")
                    cycles = meta.get("cycles") or 20
                    pacing = meta.get("pacing")
                    max_jobs = meta.get("max_jobs") or (cycles * 5)
                    if source in ("linkedin_jobs", "easy_apply"):
                        args = (query, loc, time_filter, cycles, pacing, max_jobs)
                    elif source in ("indeed", "indeed_jobs"):
                        args = (query, loc, time_filter, cycles, max_jobs)
                    elif source == "infopark":
                        args = ()
                    else:
                        args = (query, loc, time_filter, cycles)

                t["runner"] = runner
                t["args"] = args
                self.queue.append(t)

            self.recoverable_tasks = []
            self._save_queue_backup()

        # Clean recovery persistence files
        rec_f = self._get_recovery_filepath()
        if os.path.exists(rec_f):
            try:
                os.remove(rec_f)
            except Exception:
                pass
        try:
            from src.db.settings import set_setting
            set_setting("task_queue_recovery", "")
        except Exception:
            pass

        print(f"✓ Resumed {count} task(s) into live queue upon user confirmation.")
        threading.Thread(target=self._dispatch_next, daemon=True).start()
        return count

    def discard_recoverable_tasks(self) -> int:
        """Discard staged recoverable tasks and wipe persistent backup files without running anything."""
        with self._queue_lock:
            count = len(self.recoverable_tasks)
            self.recoverable_tasks = []

        rec_f = self._get_recovery_filepath()
        if os.path.exists(rec_f):
            try:
                os.remove(rec_f)
            except Exception:
                pass

        backup_file = self._get_backup_filepath()
        try:
            with open(backup_file, "w", encoding="utf-8") as f:
                json.dump({"queue": []}, f, indent=2)
        except Exception:
            pass

        try:
            from src.db.settings import set_setting
            set_setting("task_queue_recovery", "")
        except Exception:
            pass

        print(f"✓ Discarded {count} recoverable task(s) upon user request. Zero tasks launched.")
        return count

    def _check_memory_headroom(self) -> bool:
        """Ensure system has sufficient available RAM (>1000MB) before launching a parallel worker."""
        try:
            res = subprocess.run(["vm_stat"], capture_output=True, text=True, timeout=1)
            if res.returncode == 0:
                free = 0
                inactive = 0
                page_size = 4096
                for line in res.stdout.splitlines():
                    if "page size of" in line:
                        parts = line.split("page size of")
                        if len(parts) > 1:
                            page_size = int(parts[1].strip().split()[0])
                    elif "Pages free:" in line:
                        free = int(line.split(":")[1].strip().rstrip("."))
                    elif "Pages inactive:" in line:
                        inactive = int(line.split(":")[1].strip().rstrip("."))
                avail_mb = ((free + inactive) * page_size) / (1024 * 1024)
                return avail_mb > 1000.0
        except Exception:
            pass
        return True

    def _dispatch_next(self):
        """Evaluate queue and spawn parallel worker for available lanes within concurrency limits."""
        with self._queue_lock:
            if not self.queue:
                return

            with self._lock:
                active_count = len(self.active_tasks)
                if active_count >= self.max_concurrent:
                    return

            if active_count > 0 and not self._check_memory_headroom():
                print("⚠️ PC Memory pressure elevated. Deferring next parallel worker launch...")
                return

            selected_index = -1
            selected_item = None
            selected_lane = None

            for idx, item in enumerate(self.queue):
                lane = get_task_lane(item)
                lane_lock = self._lane_locks.get(lane)
                if lane_lock and lane_lock.acquire(blocking=False):
                    selected_index = idx
                    selected_item = item
                    selected_lane = lane
                    break

            if selected_item is None:
                return

            del self.queue[selected_index]
            self._save_queue_backup()

        worker = threading.Thread(
            target=self._execute_lane_worker,
            args=(selected_item, selected_lane),
            daemon=True,
            name=f"Worker-{selected_lane}-{selected_item['id']}"
        )
        worker.start()

        with self._lock:
            if len(self.active_tasks) < self.max_concurrent:
                threading.Thread(target=self._dispatch_next, daemon=True).start()

    def _execute_lane_worker(self, item: Dict[str, Any], lane: str):
        from src.db.activity_logs import create_activity_log
        lane_lock = self._lane_locks.get(lane)
        run_id = item["id"]
        _thread_local.current_run_id = run_id
        _thread_local.current_lane = lane

        cancel_evt = threading.Event()
        pause_evt = threading.Event()
        pause_evt.set()

        with self._lock:
            self._task_cancel_events[run_id] = cancel_evt
            self._task_pause_events[run_id] = pause_evt
            now = time.time()
            task_info = {
                "id": run_id,
                "lane": lane,
                "task_name": item["name"],
                "short_name": item.get("short_name") or item["name"],
                "snippet": item.get("snippet", ""),
                "type": item.get("type", "task"),
                "current_step": "Initializing...",
                "total_items": 1,
                "completed_items": 0,
                "status": "running",
                "started_at": now,
                "finished_at": None,
                "logs": [f"[{time.strftime('%H:%M:%S')}] Started {item['name']} (Lane: {lane.upper()})"],
                "error": None,
                "metadata": item.get("metadata", {}),
                "args": list(item.get("args") or ()),
                "kwargs": dict(item.get("kwargs") or {}),
                "raw_item": {
                    "id": item.get("id", run_id),
                    "type": item.get("type", "crawler"),
                    "name": item.get("name", "Task"),
                    "short_name": item.get("short_name", ""),
                    "snippet": item.get("snippet", ""),
                    "args": list(item.get("args") or ()),
                    "kwargs": item.get("kwargs") or {},
                    "metadata": item.get("metadata") or {},
                    "enqueued_at": item.get("enqueued_at", now),
                },
            }
            self.active_tasks[run_id] = task_info
            self._current_run_id = run_id
            self._current_task = item
            self._current_task_type = item.get("type") or "task"
            self._current_task_params = item.get("metadata") or {}
            self.state = dict(task_info)

        # Immediately persist active task state so mid-run interruption is fully recoverable
        self._save_queue_backup()

        create_activity_log(
            log_id=run_id,
            task_type=item.get("type") or "task",
            task_name=item.get("name", "Task"),
            short_name=item.get("short_name", ""),
            parameters=item.get("metadata") or {},
            total_items=1,
        )

        runner = item.get("runner")
        if not runner or not callable(runner):
            runner = self._resolve_runner_for_item(item)

        args = item.get("args", ())
        kwargs = item.get("kwargs", {})

        try:
            if runner and callable(runner):
                runner(*args, **kwargs)
            else:
                self.fail_task(f"Could not resolve executable runner for {item.get('name')}")
        except Exception as e:
            if not cancel_evt.is_set():
                self.fail_task(str(e))
        finally:
            with self._lock:
                self.active_tasks.pop(run_id, None)
                self._task_cancel_events.pop(run_id, None)
                self._task_pause_events.pop(run_id, None)
                self._task_procs.pop(run_id, None)
                self._task_contexts.pop(run_id, None)
                if not self.active_tasks:
                    self.state["status"] = "idle"
                else:
                    last_id = list(self.active_tasks.keys())[-1]
                    self.state = dict(self.active_tasks[last_id])

            # Persist updated queue and active state immediately upon task completion/finish
            self._save_queue_backup()

            if lane_lock:
                try:
                    lane_lock.release()
                except Exception:
                    pass

            time.sleep(2.0)
            self._dispatch_next()

    def _resolve_runner_for_item(self, item: Dict[str, Any]):
        t_type = (item.get("type") or "").strip().lower()
        metadata = item.get("metadata") or {}
        source = str(metadata.get("source") or "").lower()

        if t_type in ("crawler", "scraper", "easy_apply_scraper"):
            if source == "infopark":
                return globals().get("run_infopark_scraper")
            elif source in ("linkedin_jobs", "easy_apply"):
                return globals().get("run_linkedin_easy_apply_scraper")
            elif source in ("indeed", "indeed_jobs"):
                return globals().get("run_indeed_apply_scraper")
            else:
                return globals().get("run_linkedin_scraper")
        elif t_type in ("chatgpt", "chatgpt_batch"):
            return globals().get("run_chatgpt_batch")
        elif t_type in ("gmail", "gmail_batch"):
            return globals().get("run_send_batch_drafts")
        elif t_type == "easy_apply":
            return globals().get("run_single_easy_apply")
        elif t_type == "easy_apply_batch":
            return globals().get("run_batch_easy_apply")
        elif t_type == "indeed_apply":
            return globals().get("run_single_indeed_apply")
        elif t_type == "indeed_apply_batch":
            return globals().get("run_batch_indeed_apply")
        return None

    def set_active_proc(self, proc):
        with self._lock:
            self._active_proc = proc
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id:
                self._task_procs[run_id] = proc

    def clear_active_proc(self):
        with self._lock:
            self._active_proc = None
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id:
                self._task_procs.pop(run_id, None)

    def set_active_context(self, context):
        with self._lock:
            self._active_context = context
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id:
                self._task_contexts[run_id] = context

    def clear_active_context(self):
        with self._lock:
            self._active_context = None
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id:
                self._task_contexts.pop(run_id, None)

    def is_cancel_requested(self) -> bool:
        run_id = getattr(_thread_local, "current_run_id", None)
        if run_id and run_id in self._task_cancel_events:
            return self._task_cancel_events[run_id].is_set()
        return self._cancel_requested.is_set()

    def is_paused(self) -> bool:
        run_id = getattr(_thread_local, "current_run_id", None)
        if run_id and run_id in self._task_pause_events:
            return not self._task_pause_events[run_id].is_set()
        with self._lock:
            return self.state.get("status") == "paused" or not self._pause_event.is_set()

    def check_pause(self):
        run_id = getattr(_thread_local, "current_run_id", None)
        pause_evt = self._task_pause_events.get(run_id) if run_id else self._pause_event
        cancel_evt = self._task_cancel_events.get(run_id) if run_id else self._cancel_requested
        if pause_evt:
            while not pause_evt.is_set():
                if cancel_evt and cancel_evt.is_set():
                    break
                time.sleep(0.5)

    def pause_active_task(self, task_id: Optional[str] = None) -> bool:
        """Pause a specific running task or the active task without terminating it."""
        with self._lock:
            target_id = task_id or (list(self.active_tasks.keys())[-1] if self.active_tasks else self._current_run_id)
            if not target_id:
                return False

            pause_evt = self._task_pause_events.get(target_id)
            if pause_evt:
                pause_evt.clear()

            t_info = self.active_tasks.get(target_id) or self.state
            t_info["status"] = "paused"
            now = time.time()
            t_info["paused_at"] = now
            task_name = t_info.get("task_name") or "Task"
            entry = f"[{time.strftime('%H:%M:%S')}] ⏸️ Task paused by user: {task_name}"
            if "logs" in t_info:
                t_info["logs"].append(entry)
            print(entry)

            proc = self._task_procs.get(target_id) or self._active_proc
            if proc:
                try:
                    c_res = subprocess.run(["pgrep", "-P", str(proc.pid)], capture_output=True, text=True, timeout=2)
                    if c_res.returncode == 0 and c_res.stdout:
                        for cpid in c_res.stdout.strip().split():
                            if cpid.isdigit():
                                try:
                                    os.kill(int(cpid), signal.SIGSTOP)
                                except Exception:
                                    pass
                    os.kill(proc.pid, signal.SIGSTOP)
                except Exception as e:
                    print(f"Error pausing process {proc.pid}: {e}")

            self._paused_tasks[target_id] = {
                "id": target_id,
                "task_name": t_info.get("task_name", ""),
                "short_name": t_info.get("short_name", ""),
                "snippet": t_info.get("snippet", ""),
                "current_step": t_info.get("current_step", ""),
                "completed_items": t_info.get("completed_items", 0),
                "total_items": t_info.get("total_items", 1),
                "paused_at": now,
                "started_at": t_info.get("started_at"),
                "logs": list(t_info.get("logs", [])),
                "proc": proc,
                "context": self._task_contexts.get(target_id) or self._active_context,
            }
            return True

    def resume_task(self, task_id: Optional[str] = None) -> bool:
        """Resume a paused automation task."""
        with self._lock:
            target_info = None
            if task_id and task_id in self._paused_tasks:
                target_info = self._paused_tasks.pop(task_id)
            elif self._paused_tasks:
                k = list(self._paused_tasks.keys())[-1]
                target_info = self._paused_tasks.pop(k)

            tid = target_info.get("id") if target_info else task_id
            proc = target_info.get("proc") if target_info else (self._task_procs.get(tid) if tid else self._active_proc)
            if proc:
                try:
                    c_res = subprocess.run(["pgrep", "-P", str(proc.pid)], capture_output=True, text=True, timeout=2)
                    if c_res.returncode == 0 and c_res.stdout:
                        for cpid in c_res.stdout.strip().split():
                            if cpid.isdigit():
                                try:
                                    os.kill(int(cpid), signal.SIGCONT)
                                except Exception:
                                    pass
                    os.kill(proc.pid, signal.SIGCONT)
                except Exception as e:
                    print(f"Error resuming process {proc.pid}: {e}")

            if tid and tid in self._task_pause_events:
                self._task_pause_events[tid].set()

            if tid and tid in self.active_tasks:
                self.active_tasks[tid]["status"] = "running"
                self.active_tasks[tid]["paused_at"] = None
                task_name = self.active_tasks[tid].get("task_name") or "Task"
                entry = f"[{time.strftime('%H:%M:%S')}] ▶️ Task resumed by user: {task_name}"
                self.active_tasks[tid]["logs"].append(entry)
                print(entry)

            if self.state.get("status") == "paused":
                self.state["status"] = "running"
                self.state["paused_at"] = None

            self._pause_event.set()
            return True

    def cancel_paused_task(self, task_id: str) -> bool:
        with self._lock:
            ptask = self._paused_tasks.pop(task_id, None)
            if not ptask:
                return False

            proc = ptask.get("proc")
            if proc:
                try:
                    os.kill(proc.pid, signal.SIGCONT)
                    time.sleep(0.1)
                    proc.terminate()
                    time.sleep(0.2)
                    if proc.poll() is None:
                        proc.kill()
                except Exception:
                    pass

            ctx = ptask.get("context")
            if ctx:
                try:
                    ctx.close()
                except Exception:
                    pass

            if task_id in self.active_tasks:
                self.active_tasks[task_id]["status"] = "error"
                self.active_tasks[task_id]["error"] = "Task cancelled while paused."
            return True

    def get_paused_tasks_summary(self) -> List[Dict[str, Any]]:
        with self._lock:
            summary = []
            for tid, item in self._paused_tasks.items():
                summary.append({
                    "id": item["id"],
                    "task_name": item["task_name"],
                    "short_name": item.get("short_name") or item["task_name"],
                    "snippet": item.get("snippet", ""),
                    "current_step": item.get("current_step", ""),
                    "completed_items": item.get("completed_items", 0),
                    "total_items": item.get("total_items", 1),
                    "paused_at": item.get("paused_at"),
                    "started_at": item.get("started_at"),
                })
            return summary

    def cancel_active_task(self, task_id: Optional[str] = None) -> bool:
        """Cancel a specific running task or active tasks."""
        from src.db.activity_logs import finish_activity_log
        with self._lock:
            target_ids = [task_id] if task_id else list(self.active_tasks.keys())
            if not target_ids:
                if self.state.get("status") in ("running", "paused") and self._current_run_id:
                    target_ids = [self._current_run_id]

            if not target_ids:
                return False

            for tid in target_ids:
                evt = self._task_cancel_events.get(tid)
                if evt:
                    evt.set()
                pevt = self._task_pause_events.get(tid)
                if pevt:
                    pevt.set()

                proc = self._task_procs.get(tid) or self._active_proc
                if proc:
                    try:
                        try:
                            os.kill(proc.pid, signal.SIGCONT)
                        except Exception:
                            pass
                        proc.terminate()
                        time.sleep(0.2)
                        if proc.poll() is None:
                            proc.kill()
                    except Exception:
                        pass

                ctx = self._task_contexts.get(tid) or self._active_context
                if ctx:
                    try:
                        ctx.close()
                    except Exception:
                        pass

                t_info = self.active_tasks.get(tid) or self.state
                task_name = t_info.get("task_name") or "Task"
                t_info["status"] = "error"
                t_info["error"] = "Task stopped by user."
                t_info["current_step"] = "Stopped by user"
                t_info["finished_at"] = time.time()
                msg = f"[{time.strftime('%H:%M:%S')}] 🛑 {task_name} was stopped by user."
                if "logs" in t_info:
                    t_info["logs"].append(msg)
                print(msg)

                started = t_info.get("started_at")
                duration = max(0.0, time.time() - started) if started else 0.0
                finish_activity_log(
                    log_id=tid,
                    status="stopped",
                    result_summary="Stopped by user",
                    crawl_stats=t_info.get("crawl_stats"),
                    logs=list(t_info.get("logs", [])),
                    duration_seconds=duration,
                    completed_items=t_info.get("completed_items", 0),
                    total_items=t_info.get("total_items", 1),
                )

            self._cancel_requested.set()
            self._pause_event.set()
            return True

    def enqueue_task(
        self,
        task_type: str,
        task_name: str,
        runner_func,
        args: tuple = (),
        kwargs: dict = None,
        metadata: dict = None,
        short_name: str = "",
        snippet: str = "",
        task_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        tid = task_id or f"task_{int(time.time() * 1000)}_{random.randint(1000, 9999)}"
        item = {
            "id": tid,
            "type": task_type,
            "name": task_name,
            "short_name": short_name or task_name,
            "snippet": snippet or "",
            "runner": runner_func,
            "args": args or (),
            "kwargs": kwargs or {},
            "metadata": metadata or {},
            "enqueued_at": time.time(),
        }

        with self._queue_lock:
            self.queue.append(item)
            pos = len(self.queue)
            disp_desc = f"{item['short_name']} ({snippet})" if snippet else item["short_name"]
            self._save_queue_backup()

        self.log(f"Enqueued task #{pos}: {disp_desc}")
        self._dispatch_next()

        with self._lock:
            is_running_now = tid in self.active_tasks

        return {
            "queued": not is_running_now,
            "task_id": tid,
            "position": 0 if is_running_now else pos,
            "queue_length": len(self.queue),
            "task_name": task_name,
            "short_name": item["short_name"],
            "snippet": item["snippet"],
            "parallel": is_running_now,
        }

    def cancel_queued_task(self, task_id: str) -> bool:
        with self._queue_lock:
            for idx, item in enumerate(self.queue):
                if item["id"] == task_id:
                    del self.queue[idx]
                    self._save_queue_backup()
                    self.log(f"Cancelled queued task: {item.get('short_name') or item['name']}")
                    return True
        return False

    def clear_queue(self) -> int:
        with self._queue_lock:
            count = len(self.queue)
            self.queue.clear()
            self._save_queue_backup()
            if count > 0:
                self.log(f"Cleared {count} queued task(s)")
            return count

    def get_queue_summary(self, running_remaining: float = 0.0) -> List[Dict[str, Any]]:
        from .timing_service import estimate_queued_task, format_duration_short
        summary = []
        cumulative_offset = max(0.0, float(running_remaining))
        parallel_divisor = max(1, self.max_concurrent)
        with self._queue_lock:
            for item in self.queue:
                est = estimate_queued_task(item)
                item_duration = est.get("estimated_duration_seconds", 60.0)
                effective_duration = item_duration / parallel_divisor
                summary.append({
                    "id": item["id"],
                    "name": item["name"],
                    "short_name": item.get("short_name") or item["name"],
                    "snippet": item.get("snippet") or "",
                    "type": item["type"],
                    "lane": get_task_lane(item),
                    "metadata": item.get("metadata", {}),
                    "enqueued_at": item.get("enqueued_at"),
                    "estimated_duration_seconds": item_duration,
                    "eta_display": est.get("eta_display", ""),
                    "starts_in_seconds": round(cumulative_offset, 1),
                    "starts_in_display": f"Starts in {format_duration_short(cumulative_offset)}" if cumulative_offset > 5 else "Starts shortly",
                })
                cumulative_offset += effective_duration
        return summary

    def get_active_tasks_summary(self) -> List[Dict[str, Any]]:
        with self._lock:
            summary = []
            for tid, item in self.active_tasks.items():
                summary.append({
                    "id": item["id"],
                    "lane": item.get("lane", "general"),
                    "task_name": item["task_name"],
                    "short_name": item.get("short_name", item["task_name"]),
                    "snippet": item.get("snippet", ""),
                    "type": item.get("type", "task"),
                    "current_step": item.get("current_step", ""),
                    "completed_items": item.get("completed_items", 0),
                    "total_items": item.get("total_items", 1),
                    "status": item.get("status", "running"),
                    "started_at": item.get("started_at"),
                    "logs": list(item.get("logs", [])),
                })
            return summary

    def set_concurrency_mode(self, mode: str) -> Dict[str, Any]:
        mode = mode.lower().strip()
        if mode == "sequential":
            self.max_concurrent = 1
            self.concurrency_mode = "sequential"
        elif mode == "turbo":
            self.max_concurrent = 3
            self.concurrency_mode = "turbo"
        else:
            self.max_concurrent = 2
            self.concurrency_mode = "balanced"

        try:
            from src.db.settings import set_setting
            set_setting("concurrency_mode", self.concurrency_mode)
        except Exception:
            pass

        self.log(f"⚡ Concurrency set to {self.concurrency_mode.upper()} (max {self.max_concurrent} parallel tasks)")
        self._dispatch_next()
        return {
            "concurrency_mode": self.concurrency_mode,
            "max_concurrent": self.max_concurrent,
            "active_count": len(self.active_tasks),
        }

    def start_task(self, task_name: str, total_items: int = 1, short_name: str = "", snippet: str = ""):
        from src.db.activity_logs import create_activity_log, update_activity_log_progress
        with self._lock:
            run_id = getattr(_thread_local, "current_run_id", None) or self._current_run_id
            now = time.time()
            task_dict = {
                "status": "running",
                "task_name": task_name,
                "short_name": short_name or task_name,
                "snippet": snippet or "",
                "current_step": "Initializing...",
                "total_items": total_items,
                "completed_items": 0,
                "logs": [f"[{time.strftime('%H:%M:%S')}] Started {task_name}"],
                "error": None,
                "started_at": now,
                "finished_at": None,
                "crawl_stats": None,
            }
            if run_id and run_id in self.active_tasks:
                self.active_tasks[run_id].update(task_dict)
            self.state = dict(task_dict)

            if not run_id:
                run_id = f"task_{int(now * 1000)}_{random.randint(1000, 9999)}"
                self._current_run_id = run_id
                self._current_task_type = "task"
                self._current_task_params = {}
                create_activity_log(
                    log_id=run_id,
                    task_type="task",
                    task_name=task_name,
                    short_name=short_name or task_name,
                    parameters={},
                    total_items=total_items,
                )
            else:
                update_activity_log_progress(
                    run_id,
                    completed_items=0,
                    logs=self.state["logs"],
                )

    def log(self, message: str):
        with self._lock:
            msg_str = str(message).strip()
            if re.match(r"^\[\d{2}:\d{2}:\d{2}\]", msg_str):
                entry = msg_str
            else:
                entry = f"[{time.strftime('%H:%M:%S')}] {msg_str}"
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id and run_id in self.active_tasks:
                t_logs = self.active_tasks[run_id].setdefault("logs", [])
                t_logs.append(entry)
                if len(t_logs) > 150:
                    self.active_tasks[run_id]["logs"] = t_logs[-150:]
            self.state["logs"].append(entry)
            if len(self.state["logs"]) > 150:
                self.state["logs"] = self.state["logs"][-150:]
            print(entry)

    def set_current_step(self, step: str):
        with self._lock:
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id and run_id in self.active_tasks:
                self.active_tasks[run_id]["current_step"] = step
            self.state["current_step"] = step

    def set_total_posts(self, total: int):
        with self._lock:
            n = max(1, total)
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id and run_id in self.active_tasks:
                self.active_tasks[run_id]["total_items"] = n
            self.state["total_items"] = n

    def set_total_items(self, total: int):
        with self._lock:
            n = max(1, total)
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id and run_id in self.active_tasks:
                self.active_tasks[run_id]["total_items"] = n
            self.state["total_items"] = n

    def update_progress(self, completed: int, current_step: str = ""):
        with self._lock:
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id and run_id in self.active_tasks:
                self.active_tasks[run_id]["completed_items"] = completed
                if current_step:
                    self.active_tasks[run_id]["current_step"] = current_step
            self.state["completed_items"] = completed
            if current_step:
                self.state["current_step"] = current_step

    def update_step(self, step: str, completed_items: Optional[int] = None):
        with self._lock:
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id and run_id in self.active_tasks:
                self.active_tasks[run_id]["current_step"] = step
                if completed_items is not None:
                    self.active_tasks[run_id]["completed_items"] = completed_items
            self.state["current_step"] = step
            if completed_items is not None:
                self.state["completed_items"] = completed_items

    def finish_task(self, success_message: str = "Task completed successfully.", crawl_stats: Optional[Dict[str, Any]] = None):
        from src.db.activity_logs import finish_activity_log
        with self._lock:
            run_id = getattr(_thread_local, "current_run_id", None) or self._current_run_id
            t_info = self.active_tasks.get(run_id) if run_id else self.state
            if t_info:
                t_info["status"] = "completed"
                t_info["current_step"] = success_message
                t_info["finished_at"] = time.time()
                if crawl_stats:
                    t_info["crawl_stats"] = crawl_stats
                msg = f"[{time.strftime('%H:%M:%S')}] ✓ {success_message}"
                if "logs" in t_info:
                    t_info["logs"].append(msg)
            self.state["status"] = "completed"
            self.state["current_step"] = success_message
            self.state["finished_at"] = time.time()
            if crawl_stats:
                self.state["crawl_stats"] = crawl_stats
            self.state["logs"].append(f"[{time.strftime('%H:%M:%S')}] ✓ {success_message}")

            if run_id:
                started = t_info.get("started_at") if t_info else None
                duration = max(0.0, time.time() - started) if started else 0.0
                finish_activity_log(
                    log_id=run_id,
                    status="completed",
                    result_summary=success_message,
                    crawl_stats=crawl_stats or self.state.get("crawl_stats"),
                    logs=list(t_info.get("logs", [])) if t_info else list(self.state["logs"]),
                    duration_seconds=duration,
                    completed_items=t_info.get("completed_items", 0) if t_info else self.state.get("completed_items", 0),
                    total_items=t_info.get("total_items", 1) if t_info else self.state.get("total_items", 1),
                )

    def fail_task(self, error_message: str):
        from src.db.activity_logs import finish_activity_log
        with self._lock:
            run_id = getattr(_thread_local, "current_run_id", None) or self._current_run_id
            t_info = self.active_tasks.get(run_id) if run_id else self.state
            if t_info:
                t_info["status"] = "error"
                t_info["error"] = error_message
                t_info["current_step"] = f"Failed: {error_message}"
                t_info["finished_at"] = time.time()
                msg = f"[{time.strftime('%H:%M:%S')}] ✗ Error: {error_message}"
                if "logs" in t_info:
                    t_info["logs"].append(msg)
            self.state["status"] = "error"
            self.state["error"] = error_message
            self.state["current_step"] = f"Failed: {error_message}"
            self.state["finished_at"] = time.time()
            self.state["logs"].append(f"[{time.strftime('%H:%M:%S')}] ✗ Error: {error_message}")

            if run_id:
                started = t_info.get("started_at") if t_info else None
                duration = max(0.0, time.time() - started) if started else 0.0
                finish_activity_log(
                    log_id=run_id,
                    status="error",
                    result_summary=f"Failed: {error_message}",
                    crawl_stats=self.state.get("crawl_stats"),
                    logs=list(t_info.get("logs", [])) if t_info else list(self.state["logs"]),
                    duration_seconds=duration,
                    completed_items=t_info.get("completed_items", 0) if t_info else self.state.get("completed_items", 0),
                    total_items=t_info.get("total_items", 1) if t_info else self.state.get("total_items", 1),
                )

    def clear_task(self):
        with self._lock:
            run_id = getattr(_thread_local, "current_run_id", None)
            if run_id:
                self.active_tasks.pop(run_id, None)
            if not self.active_tasks:
                self.state["status"] = "idle"
                self.state["error"] = None
                self.state["task_name"] = ""
                self.state["short_name"] = ""
                self.state["snippet"] = ""
                self.state["current_step"] = ""
                self.state["crawl_stats"] = None

    def get_state(self) -> Dict[str, Any]:
        from .timing_service import compute_task_timing_estimate
        with self._lock:
            st = dict(self.state)
            st["log_id"] = self._current_run_id
            curr_type = self._current_task_type or "task"
            curr_params = self._current_task_params or {}

        if st.get("status") == "running":
            timing = compute_task_timing_estimate(
                task_type=curr_type,
                task_name=st.get("task_name", ""),
                total_items=st.get("total_items", 1),
                completed_items=st.get("completed_items", 0),
                started_at=st.get("started_at"),
                metadata=curr_params,
            )
            st["elapsed_seconds"] = timing["elapsed_seconds"]
            st["estimated_remaining_seconds"] = timing["estimated_remaining_seconds"]
            st["estimated_total_seconds"] = timing["estimated_total_seconds"]
            st["eta_display"] = timing["eta_display"]
            st["eta_short"] = timing["eta_short"]
            st["eta_confidence"] = timing["confidence"]
        elif st.get("status") == "paused":
            started = st.get("started_at")
            paused_at = st.get("paused_at") or time.time()
            st["elapsed_seconds"] = max(0.0, paused_at - started) if started else 0.0
            st["estimated_remaining_seconds"] = 0.0
            st["estimated_total_seconds"] = st["elapsed_seconds"]
            st["eta_display"] = "Paused"
            st["eta_short"] = "Paused"
            st["eta_confidence"] = "paused"
        else:
            st["elapsed_seconds"] = 0.0
            st["estimated_remaining_seconds"] = 0.0
            st["estimated_total_seconds"] = 0.0
            st["eta_display"] = ""
            st["eta_short"] = ""
            st["eta_confidence"] = "idle"

        st["active_tasks"] = self.get_active_tasks_summary()
        st["active_count"] = len(st["active_tasks"])
        st["concurrency_mode"] = self.concurrency_mode
        st["max_concurrent"] = self.max_concurrent
        st["is_paused"] = (st.get("status") == "paused")
        st["paused_tasks"] = self.get_paused_tasks_summary()
        st["has_paused_tasks"] = len(st["paused_tasks"]) > 0
        st["queue"] = self.get_queue_summary(running_remaining=st.get("estimated_remaining_seconds", 0.0))
        st["queue_length"] = len(st["queue"])
        return st

# Singleton task manager instance
task_manager = TaskManager()


def run_chatgpt_batch(post_ids: List[str], force: bool = False):
    """
    Generate cold outreach emails using ChatGPT in headed Firefox (headless=False).
    Runs post-by-post with conservative pacing.
    If force=True, instructs ChatGPT to pitch the profile regardless of tech stack differences.
    """
    task_manager.start_task("ChatGPT Email Generation", total_items=len(post_ids))
    config = load_config()
    hl = is_headless()

    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str}...")
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=hl,
                sync_cookies_domains=["chatgpt.com", "openai.com"],
            )
            task_manager.set_active_context(context)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                custom_gpt_url = config.get("chatgpt_url") or get_default_chatgpt_url()

                task_manager.log(f"Navigating to custom GPT conversation...")
                navigate_to_conversation(page, url=custom_gpt_url)

                success_count = 0
                rejected_count = 0
                failed_posts = []

                for idx, post_id in enumerate(post_ids, start=1):
                    task_manager.check_pause()
                    if task_manager.is_cancel_requested():
                        task_manager.log("🛑 ChatGPT generation stopped by user.")
                        return

                    post = get_post_by_id(post_id)
                    if not post:
                        task_manager.log(f"Post {post_id} not found in database, skipping.")
                        continue

                    author = post.get("author_name", "Unknown")
                    prev_status = post.get("status") or "DISCOVERED"
                    task_manager.update_progress(idx - 1, f"Processing {idx}/{len(post_ids)}: {author}")
                    task_manager.log(f"[{idx}/{len(post_ids)}] Submitting JD for {author}...")

                    update_post_status(post_id, "GENERATING_EMAIL")

                    try:
                        jd_text = (post.get("full_text") or "").strip()
                        subject, body = send_jd_and_get_email(page, jd_text)

                        # If ChatGPT classifies the JD as unsuitable, auto-cancel immediately (unless due to experience)
                        is_unsuitable = (subject == "UNSUITABLE_JD" or is_unsuitable_response(body))
                        if is_unsuitable:
                            reason = extract_unsuitable_reason(body, full_text=jd_text)
                            if is_experience_rejection(reason) or is_experience_rejection(body):
                                task_manager.log(f"  ℹ️ [Experience Override] Role mentions '{reason}', but experience-based cancellation is disabled.")
                                task_manager.log(f"  Prompting ChatGPT to generate outreach email anyway...")
                                followup_prompt = (
                                    "Write the tailored cold outreach application email for this role anyway. "
                                    "Focus on the candidate's relevant hands-on skills, frameworks, and project strengths "
                                    "regardless of the years of experience requirement. Never invent experience, but bridge "
                                    "skill requirements confidently."
                                )
                                retry_subject, retry_body = send_followup_and_get_email(page, followup_prompt)
                                is_valid, val_reason = is_valid_email_draft(retry_subject, retry_body)
                                if retry_subject != "UNSUITABLE_JD" and not is_unsuitable_response(retry_body) and is_valid:
                                    save_chatgpt_response(post_id, retry_subject, retry_body)
                                    success_count += 1
                                    task_manager.log(f"  ✓ Email generated (experience override): '{retry_subject[:60]}...'")
                                else:
                                    update_post_status(post_id, "DISCOVERED")
                                    reason_msg = val_reason if not is_valid else "experience override skipped"
                                    task_manager.log(f"  ℹ️ Kept in Discovered queue ({reason_msg}).")
                            else:
                                update_post_status(post_id, "REJECTED", rejection_reason=reason)
                                update_post_email(post_id, "UNSUITABLE_JD", body)
                                rejected_count += 1
                                task_manager.log(f"  🚫 [Auto-Cancelled] Unsuitable JD for {author}: {reason}")
                        else:
                            is_valid, val_reason = is_valid_email_draft(subject, body)
                            if is_valid:
                                save_chatgpt_response(post_id, subject, body)
                                success_count += 1
                                task_manager.log(f"  ✓ Email generated: '{subject[:60]}...'")
                            else:
                                update_post_status(post_id, "DISCOVERED")
                                task_manager.log(f"  ⚠️ Generated draft rejected ({val_reason}). Kept in Discovered for re-generation.")
                    except Exception as post_err:
                        fallback_status = "EMAIL_GENERATED" if prev_status == "EMAIL_GENERATED" else "DISCOVERED"
                        update_post_status(post_id, fallback_status)
                        if task_manager.is_cancel_requested():
                            task_manager.log(f"  🛑 Generation stopped for {author} upon user request.")
                            return
                        err_str = str(post_err)
                        task_manager.log(f"  ✗ Failed for post {author}: {err_str}")
                        failed_posts.append((author, err_str))

                        # If browser context or page was closed or crashed, abort immediately
                        if "closed" in err_str.lower() or "target crash" in err_str.lower() or "disconnected" in err_str.lower():
                            task_manager.fail_task(f"Browser closed or disconnected while generating for {author}: {err_str}")
                            return
                        continue

                    task_manager.update_progress(idx)

                    # Human pacing pause if more posts remain
                    if idx < len(post_ids):
                        pause = random.uniform(
                            config.get("pacing_min_seconds", 6),
                            config.get("pacing_max_seconds", 12)
                        )
                        task_manager.log(f"  Pacing pause: waiting {pause:.1f}s before next post...")
                        p_start = time.time()
                        while time.time() - p_start < pause:
                            task_manager.check_pause()
                            if task_manager.is_cancel_requested():
                                task_manager.log("🛑 Pacing pause interrupted by user cancellation.")
                                return
                            time.sleep(0.5)

                task_manager.log("Closing browser session...")
                context.close()

                if task_manager.is_cancel_requested():
                    return

                if len(failed_posts) > 0 and success_count == 0 and rejected_count == 0:
                    reasons = "; ".join([f"{a}: {m}" for a, m in failed_posts[:3]])
                    task_manager.fail_task(f"Generation stopped for all {len(failed_posts)} post(s): {reasons}")
                elif len(failed_posts) > 0:
                    reasons = "; ".join([f"{a}: {m}" for a, m in failed_posts[:2]])
                    task_manager.fail_task(f"Generated {success_count} email(s), but stopped on {len(failed_posts)} post(s): {reasons}")
                else:
                    task_manager.finish_task(
                        f"Processed {len(post_ids)} post(s): {success_count} draft(s) created, {rejected_count} unsuitable auto-rejected."
                    )
            finally:
                task_manager.clear_active_context()

    except Exception as e:
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(f"ChatGPT Generation Error: {str(e)}")


def run_open_gmail_draft(post_id: str):
    """
    Launch headed Firefox (headless=False), navigate to Gmail, populate the
    compose window with To, Subject, paragraph-formatted body, and resume attachment.
    Leaves the browser window open for user review.
    """
    task_manager.start_task("Gmail Draft Preparation", total_items=1)
    config = load_config()
    resume_path = config.get("resume_path", "")

    post = get_post_by_id(post_id)
    if not post:
        task_manager.fail_task(f"Post {post_id} not found in database.")
        return

    emails = post.get("contact_emails", [])
    if not emails:
        task_manager.fail_task(f"No contact email found for this post.")
        return

    recipient = emails[0].strip()
    subject = post.get("generated_subject") or "Application for Full Stack Developer"
    body = post.get("generated_body") or ""

    if not is_valid_email(recipient):
        task_manager.fail_task(f"Invalid email address format: '{recipient}'.")
        return

    if not body:
        task_manager.fail_task(f"No generated email body found. Generate email first.")
        return

    try:
        task_manager.log(f"Launching Firefox in headed mode (headless=False)...")
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=False,
                sync_cookies_domains=["google.com", "gmail.com"],
            )

            page = context.pages[0] if context.pages else context.new_page()

            task_manager.log(f"Navigating to Gmail...")
            navigate_to_gmail(page)

            task_manager.log(f"Populating draft for {recipient}...")
            attachment = resume_path if os.path.exists(resume_path) else None
            if attachment:
                task_manager.log(f"  Attaching resume: {os.path.basename(attachment)}")
            else:
                task_manager.log(f"  Note: No resume found at '{resume_path}'")

            discard_open_compose_dialogs(page)
            populate_email_draft(
                page=page,
                recipient=recipient,
                subject=subject,
                body=body,
                attachment_path=attachment,
            )

            task_manager.log("✓ Draft ready in Gmail!")
            task_manager.log("Firefox will stay open on screen for you to review or send.")
            task_manager.finish_task("Gmail draft ready on screen for human review.")

            # Keep context open so user can review and edit in Gmail
            # We poll until all pages in this context are closed by the user
            try:
                while len(context.pages) > 0 and not page.is_closed():
                    time.sleep(2)
            except Exception:
                pass

            task_manager.log("Gmail window closed by user.")

    except Exception as e:
        task_manager.fail_task(str(e))


def run_interactive_login(service: str):
    """
    Launch headed Firefox (headless=False) so the user can interactively log into
    LinkedIn, ChatGPT, Gmail, or all services simultaneously.
    Saves session cookies and state directly into ~/.playwright_firefox_profile.
    """
    service_map = {
        "linkedin": {
            "name": "LinkedIn",
            "urls": ["https://www.linkedin.com/login"],
            "domains": ["linkedin.com"],
            "cookie_key": "linkedin",
        },
        "chatgpt": {
            "name": "ChatGPT",
            "urls": ["https://chatgpt.com/"],
            "domains": ["chatgpt.com", "openai.com"],
            "cookie_key": "chatgpt",
        },
        "gmail": {
            "name": "Gmail",
            "urls": ["https://mail.google.com/"],
            "domains": ["google.com", "gmail.com"],
            "cookie_key": "gmail",
        },
        "all": {
            "name": "All Services (LinkedIn, ChatGPT, Gmail)",
            "urls": [
                "https://www.linkedin.com/login",
                "https://chatgpt.com/",
                "https://mail.google.com/",
            ],
            "domains": ["linkedin.com", "chatgpt.com", "openai.com", "google.com", "gmail.com"],
            "cookie_key": None,
        }
    }

    target = service_map.get((service or "").strip().lower())
    if not target:
        task_manager.fail_task(f"Unknown login service: '{service}'")
        return

    service_name = target["name"]
    task_manager.start_task(f"Login Session — {service_name}", total_items=1)
    task_manager.log(f"Launching Firefox in headed mode (headless=False) for {service_name}...")

    try:
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=False,
                sync_cookies_domains=target["domains"],
            )
            task_manager.set_active_context(context)

            urls = target["urls"]
            first_page = context.pages[0] if context.pages else context.new_page()
            task_manager.log(f"Navigating to {urls[0]}...")
            try:
                first_page.goto(urls[0], wait_until="domcontentloaded", timeout=45000)
            except Exception as e:
                task_manager.log(f"Navigation note ({urls[0]}): {e}")

            for url in urls[1:]:
                task_manager.log(f"Opening {url} in new tab...")
                try:
                    new_p = context.new_page()
                    new_p.goto(url, wait_until="domcontentloaded", timeout=45000)
                except Exception as e:
                    task_manager.log(f"Navigation note ({url}): {e}")

            task_manager.log("👉 Please complete login in the opened Firefox window.")
            task_manager.log("👉 When finished, simply close the Firefox browser window (or click Stop in Reach) to save.")

            while not task_manager.is_cancel_requested():
                try:
                    open_pages = [p for p in context.pages if not p.is_closed()]
                    if not open_pages:
                        break
                except Exception:
                    break
                time.sleep(1.0)

            try:
                context.close()
            except Exception:
                pass
            task_manager.clear_active_context()

            cookies = check_firefox_session_cookies()
            if target["cookie_key"]:
                is_authed = cookies.get(target["cookie_key"], False)
                if is_authed:
                    task_manager.log(f"✓ {service_name} authentication detected!")
                    task_manager.finish_task(f"{service_name} login successful.")
                else:
                    task_manager.log(f"⚠️ {service_name} cookies not yet detected. Refresh health if already logged in.")
                    task_manager.finish_task(f"{service_name} login session closed.")
            else:
                summary = [f"{k.capitalize()}: {'✓ Logged in' if v else '✗ Missing'}" for k, v in cookies.items()]
                task_manager.log(f"Session cookies: {', '.join(summary)}")
                task_manager.finish_task("Login session completed.")

    except Exception as e:
        task_manager.clear_active_context()
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(f"Login Session Error: {str(e)}")



def run_send_single_draft(post_id: str):
    """
    Directly send outreach email for a single post via Gmail without manual interaction,
    attaching the resume, clicking Send, and updating post status in PostgreSQL to SENT.
    """
    task_manager.start_task("Sending Outreach Email", total_items=1)
    config = load_config()
    resume_path = config.get("resume_path", "")

    post = get_post_by_id(post_id)
    if not post:
        task_manager.fail_task(f"Post {post_id} not found.")
        return

    emails = post.get("contact_emails", [])
    if not emails:
        task_manager.fail_task(f"No contact email found for {post.get('author_name')}.")
        return

    recipient = emails[0].strip()
    subject = post.get("generated_subject") or "Application for Full Stack Developer"
    body = post.get("generated_body") or ""
    author = post.get("author_name", "Recruiter")

    if not is_valid_email(recipient):
        task_manager.fail_task(f"Invalid email address format: '{recipient}' for {author}.")
        return

    if not body:
        task_manager.fail_task("Email draft is empty. Generate draft before sending.")
        return

    recent = get_recently_sent_recipients([recipient], cooldown_days=SEND_COOLDOWN_DAYS)
    if recipient.strip().lower() in recent:
        hit = recent[recipient.strip().lower()]
        wait = hit["wait_seconds"]
        hours = wait // 3600
        task_manager.fail_task(
            f"An email was already sent to {recipient} within the last "
            f"{SEND_COOLDOWN_DAYS} days. Please wait ~{hours}h before sending again."
        )
        return

    hl = is_headless()
    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str} for direct sending to {author} ({recipient})...")
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=hl,
                sync_cookies_domains=["google.com", "gmail.com"],
            )
            task_manager.set_active_context(context)
            try:
                page = context.pages[0] if context.pages else context.new_page()

                task_manager.log("Navigating to Gmail...")
                navigate_to_gmail(page)

                attachment = resume_path if os.path.exists(resume_path) else None
                task_manager.log(f"Composing email to {recipient}...")
                discard_open_compose_dialogs(page)
                populate_email_draft(
                    page=page,
                    recipient=recipient,
                    subject=subject,
                    body=body,
                    attachment_path=attachment,
                )

                task_manager.log("Clicking Send directly...")
                send_email_directly(page)

                # Update database
                mark_post_sent(post_id)
                task_manager.log(f"✓ Application to {author} ({recipient}) sent successfully!")
                task_manager.update_progress(1)
                time.sleep(1)

                context.close()
                task_manager.finish_task(f"Successfully sent application to {author} ({recipient})!")
            finally:
                task_manager.clear_active_context()
    except Exception as e:
        task_manager.fail_task(f"Send Error: {str(e)}")


def run_send_batch_drafts(post_ids: List[str]):
    """
    Directly send multiple outreach emails in a batch via a single Gmail browser session.
    Iterates through each post, composes, attaches resume, clicks Send directly,
    marks each sent in PostgreSQL, and applies human pacing delays between messages.
    """
    task_manager.start_task("Batch Outreach Sending", total_items=len(post_ids))
    config = load_config()
    resume_path = config.get("resume_path", "")
    attachment = resume_path if os.path.exists(resume_path) else None

    successful = 0
    failed = []

    # Final cooldown guard: skip any recipients emailed within the cooldown window.
    batch_posts = get_posts_by_ids(post_ids)
    posts_cache = {p["id"]: p for p in batch_posts}
    candidate_emails = []
    for post in batch_posts:
        post_emails = post.get("contact_emails", [])
        if post_emails:
            candidate_emails.append(post_emails[0])
    recent = get_recently_sent_recipients(candidate_emails, cooldown_days=SEND_COOLDOWN_DAYS)
    if recent:
        skipped = []
        remaining = []
        for pid in post_ids:
            post = posts_cache.get(pid)
            post_emails = (post or {}).get("contact_emails", [])
            recipient = post_emails[0].strip().lower() if post_emails else ""
            if recipient and recipient in recent:
                wait_h = recent[recipient]["wait_seconds"] // 3600
                skipped.append((post.get("author_name", pid), recipient, wait_h))
            else:
                remaining.append(pid)
        for author, recipient, wait_h in skipped:
            task_manager.log(
                f"  ⏭ Skipping {author} ({recipient}): already emailed within the last "
                f"{SEND_COOLDOWN_DAYS} days (~{wait_h}h remaining)."
            )
            failed.append((author, f"Already emailed recently (~{wait_h}h cooldown remaining)"))
        post_ids = remaining
        if not post_ids:
            task_manager.fail_task(
                f"All recipients were emailed within the last {SEND_COOLDOWN_DAYS} days. Nothing to send."
            )
            return

    hl = is_headless()
    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str} to send {len(post_ids)} applications...")
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=hl,
                sync_cookies_domains=["google.com", "gmail.com"],
            )
            task_manager.set_active_context(context)
            try:
                page = context.pages[0] if context.pages else context.new_page()

                task_manager.log("Navigating to Gmail...")
                navigate_to_gmail(page)

                for idx, post_id in enumerate(post_ids, 1):
                    if task_manager.is_cancel_requested():
                        task_manager.log("🛑 Batch sending stopped by user.")
                        return

                    post = get_post_by_id(post_id)
                    if not post:
                        failed.append((post_id, "Post not found"))
                        continue

                    emails = post.get("contact_emails", [])
                    if not emails:
                        failed.append((post.get("author_name", post_id), "No email found"))
                        continue

                    recipient = emails[0].strip()
                    author = post.get("author_name", "Recruiter")
                    subject = post.get("generated_subject") or "Application for Full Stack Developer"
                    body = post.get("generated_body") or ""

                    if not is_valid_email(recipient):
                        task_manager.log(f"  ✗ Skipping {author}: invalid email address format '{recipient}'.")
                        failed.append((author, f"Invalid email format: '{recipient}'"))
                        task_manager.update_progress(idx)
                        continue

                    if not body:
                        failed.append((author, "Empty email body"))
                        task_manager.update_progress(idx)
                        continue

                    # Validate email body content quality (prevent sending prompt directives or leaks)
                    is_valid_draft, draft_err = is_valid_email_draft(subject, body)
                    if not is_valid_draft:
                        task_manager.log(f"  🛑 Skipping {author}: draft content invalid ({draft_err}). Will not send.")
                        failed.append((author, f"Invalid draft ({draft_err})"))
                        task_manager.update_progress(idx)
                        continue

                    # Daily Gmail quota safeguard (Gmail 500 emails/day cap)
                    try:
                        with get_connection() as conn:
                            with conn.cursor() as cur:
                                cur.execute("SELECT count(*) FROM posts WHERE status = 'SENT' AND sent_at >= CURRENT_DATE;")
                                daily_sent_count = cur.fetchone()[0]
                        if daily_sent_count >= 490:
                            task_manager.log(f"🛑 Approaching Gmail daily limit ({daily_sent_count}/500 sent today). Halting further dispatches to protect account standing.")
                            break
                    except Exception:
                        pass

                    task_manager.log(f"[{idx}/{len(post_ids)}] Composing to {author} ({recipient})...")
                    task_manager.set_current_step(f"Sending {idx}/{len(post_ids)}: {author}")

                    try:
                        discard_open_compose_dialogs(page)
                        populate_email_draft(
                            page=page,
                            recipient=recipient,
                            subject=subject,
                            body=body,
                            attachment_path=attachment,
                        )
                        send_email_directly(page)
                        mark_post_sent(post_id)
                        successful += 1
                        task_manager.log(f"  ✓ Sent application {idx}/{len(post_ids)} to {author} ({recipient})")
                    except Exception as send_err:
                        if task_manager.is_cancel_requested():
                            task_manager.log(f"  🛑 Sending stopped for {author} upon user request.")
                            return
                        task_manager.log(f"  ✗ Failed to send to {author}: {send_err}")
                        failed.append((author, str(send_err)))
                        try:
                            discard_open_compose_dialogs(page)
                        except Exception:
                            pass

                    task_manager.update_progress(idx)

                    if idx < len(post_ids):
                        pause = random.uniform(
                            config.get("pacing_min_seconds", 4),
                            config.get("pacing_max_seconds", 8)
                        )
                        task_manager.log(f"  Waiting {pause:.1f}s before sending next email...")
                        p_start = time.time()
                        while time.time() - p_start < pause:
                            task_manager.check_pause()
                            if task_manager.is_cancel_requested():
                                task_manager.log("🛑 Pacing pause interrupted by user cancellation.")
                                return
                            time.sleep(0.5)

                task_manager.log("Closing browser session...")
                context.close()

                if task_manager.is_cancel_requested():
                    return

                if failed and successful == 0:
                    reasons = "; ".join([f"{a}: {m}" for a, m in failed[:3]])
                    task_manager.fail_task(f"Failed to send all {len(failed)} emails: {reasons}")
                elif failed:
                    task_manager.finish_task(f"Sent {successful} of {len(post_ids)} applications. ({len(failed)} failed)")
                else:
                    task_manager.finish_task(f"Successfully sent all {successful} applications via Gmail!")
            finally:
                task_manager.clear_active_context()

    except Exception as e:
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(f"Batch Send Error: {str(e)}")


import subprocess
import threading


def run_scraper_subprocess_with_timeout(
    task_name: str,
    script_path: str,
    inactivity_timeout_seconds: float = 90.0,
    finish_message: str = "Scraping finished successfully.",
    extra_env: Optional[Dict[str, str]] = None,
    cwd: Optional[str] = None,
):
    """
    Execute a scraping script in a subprocess monitored with an inactivity watchdog.
    If the scraper stops producing output / making progress for 90 seconds,
    the watchdog terminates the subprocess, closes the task cleanly, and
    preserves all jobs saved in the database up to that point.
    """
    task_manager.start_task(task_name, total_items=1)
    try:
        task_manager.log(f"Starting {task_name} (inactivity timeout: {int(inactivity_timeout_seconds)}s)...")

        env = os.environ.copy()
        if extra_env:
            env.update({k: str(v) for k, v in extra_env.items() if v is not None})

        proc = subprocess.Popen(
            [sys.executable, "-u", script_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            cwd=cwd or PROJECT_ROOT,
        )
        task_manager.set_active_proc(proc)

        last_activity = [time.time()]
        timed_out = [False]
        completed = threading.Event()

        def inactivity_watchdog():
            while not completed.is_set():
                time.sleep(1.0)
                if completed.is_set():
                    break
                if task_manager.is_paused():
                    last_activity[0] = time.time()
                    continue
                elapsed = time.time() - last_activity[0]
                if elapsed >= inactivity_timeout_seconds:
                    timed_out[0] = True
                    task_manager.log(
                        f"⏱️ [Inactivity Timeout] No scraping progress for {int(elapsed)}s "
                        f"(limit: {int(inactivity_timeout_seconds)}s)."
                    )
                    task_manager.log("Terminating scraper process and closing task cleanly...")
                    try:
                        proc.terminate()
                        time.sleep(1.5)
                        if proc.poll() is None:
                            proc.kill()
                    except Exception:
                        pass
                    break

        watchdog_thread = threading.Thread(target=inactivity_watchdog, daemon=True)
        watchdog_thread.start()

        parsed_stats = None
        for line in proc.stdout:
            task_manager.check_pause()
            if task_manager.is_cancel_requested():
                break
            last_activity[0] = time.time()
            cleaned = line.rstrip()
            if cleaned:
                if "__CRAWL_STATS__:" in cleaned:
                    try:
                        import json
                        raw_json = cleaned.split("__CRAWL_STATS__:", 1)[1].strip()
                        parsed_stats = json.loads(raw_json)
                    except Exception:
                        pass
                else:
                    task_manager.log(cleaned)

        completed.set()
        proc.wait()
        task_manager.clear_active_proc()

        if task_manager.is_cancel_requested():
            task_manager.log(f"🛑 {task_name} was stopped upon user request.")
            return

        if timed_out[0]:
            task_manager.finish_task(
                f"{task_name} closed after 90s inactivity timeout. Scraped posts saved.",
                crawl_stats=parsed_stats
            )
        elif proc.returncode == 0:
            if parsed_stats:
                if parsed_stats.get("applied", 0) > 0:
                    custom_msg = (
                        f"Finished: {parsed_stats.get('total_crawled', 0)} jobs found — "
                        f"{parsed_stats.get('applied', 0)} applied, "
                        f"{parsed_stats.get('requires_questionnaire', 0)} screening questions, "
                        f"{parsed_stats.get('ready_in_queue', 0)} ready in queue."
                    )
                elif "ready_in_queue" in parsed_stats:
                    custom_msg = f"Collection complete: {parsed_stats.get('ready_in_queue', 0)} jobs collected & ready to apply."
                else:
                    custom_msg = (
                        f"Crawling complete: {parsed_stats.get('total_crawled', 0)} crawled, "
                        f"{parsed_stats.get('newly_added', 0)} newly added, "
                        f"{parsed_stats.get('skipped_already_added', 0)} skipped (already in DB)."
                    )
                task_manager.finish_task(custom_msg, crawl_stats=parsed_stats)
            else:
                task_manager.finish_task(finish_message)
        else:
            task_manager.fail_task(f"{task_name} exited with code {proc.returncode}")
    except Exception as e:
        task_manager.clear_active_proc()
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(str(e))


def run_infopark_scraper():
    """
    Run the Infopark Jobs Scraper via subprocess with 90-second inactivity timeout.
    Scrapes today's opportunities from https://infopark.in/companies-job,
    extracting full JDs and direct recruiter emails.
    """
    script_path = os.path.join(PROJECT_ROOT, "scripts", "infopark_jobs_search.py")
    run_scraper_subprocess_with_timeout(
        task_name="Infopark Jobs Scraper",
        script_path=script_path,
        inactivity_timeout_seconds=90.0,
        finish_message="Infopark jobs scraping finished successfully."
    )


def run_linkedin_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
):
    """
    Run the LinkedIn Posts Scraper in headed Firefox (headless=False) via subprocess
    with 90-second inactivity timeout, with optional query, location, time_filter, and cycles parameters.
    """
    script_path = os.path.join(PROJECT_ROOT, "scripts", "linkedin_posts_search.py")
    task_label = "LinkedIn Posts Scraper"
    if location and location.strip():
        task_label = f"LinkedIn Posts Scraper ({location.strip()})"

    extra_env = {
        "HEADLESS": "true" if is_headless() else "false"
    }
    if query:
        extra_env["SCRAPER_QUERY"] = query.strip()
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=90.0,
        finish_message="LinkedIn scraping finished successfully.",
        extra_env=extra_env,
    )


def run_linkedin_easy_apply_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    pacing: Optional[str] = None,
    max_jobs: Optional[int] = None,
):
    """
    Run the LinkedIn Job Portal & Easy Apply crawler in persistent Firefox context.
    Executes scripts/linkedin_job_search.py via run_scraper_subprocess_with_timeout
    with 180-second inactivity watchdog and real-time terminal streaming.
    """
    script_path = os.path.join(PROJECT_ROOT, "scripts", "linkedin_job_search.py")
    task_label = "LinkedIn Easy Apply Collector"
    if location and location.strip():
        task_label = f"LinkedIn Easy Apply Collector ({location.strip()})"

    if cycles and cycles > 0 and (not max_jobs or max_jobs <= 25):
        limit_val = max(max_jobs or 25, cycles * 5)
    else:
        from src.config import is_headless
    limit_val = max_jobs if (max_jobs and max_jobs > 0) else 50
    extra_env = {
        "SCRAPER_SOURCE": "dashboard",
        "SCRAPER_LIMIT": str(limit_val),
        "HEADLESS": "true" if is_headless() else "false",
        "SCRAPER_SEARCH_QUERY": query.strip() if (query and query.strip()) else "",
    }
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)
    if pacing:
        extra_env["SCRAPER_PACING"] = str(pacing)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=180.0,
        finish_message="LinkedIn Easy Apply crawling finished successfully.",
        extra_env=extra_env,
    )


def run_single_easy_apply(post_id: str):
    """Run Easy Apply submission for a single job post in Firefox."""
    from src.services.easy_apply_service import apply_to_single_easy_apply_post
    post = get_post_by_id(post_id)
    title = (post.get("author_headline") if post else None) or f"Job #{post_id[:8]}"
    company = (post.get("author_name") if post else None) or "Company"
    task_manager.start_task(f"Easy Apply — {title} @ {company}", total_items=1, short_name="Easy Apply", snippet=company)
    try:
        result = apply_to_single_easy_apply_post(post_id, task_manager=task_manager)
        status = (result or {}).get("status")
        detail = (result or {}).get("detail", "")
        if status == "APPLIED":
            task_manager.finish_task(f"Application successfully submitted for {title} @ {company}!")
        elif status == "NOT_FOUND":
            task_manager.finish_task(f"Position closed ({detail}). Marked as Closed / Not Found.")
        elif status == "REQUIRES_QUESTIONNAIRE":
            task_manager.finish_task(f"Custom questionnaire detected for {title}. Saved for screening.")
        elif status == "RATE_LIMITED":
            task_manager.fail_task(f"LinkedIn safeguard pause: {detail}")
        else:
            task_manager.finish_task(f"Easy Apply completed for {title}: {detail}")
    except Exception as e:
        task_manager.fail_task(str(e))


def run_batch_easy_apply(post_ids: List[str], pacing: str = "safe"):
    """Run sequential batch Easy Apply submissions in Firefox using Question Bank answers."""
    from src.services.easy_apply_service import apply_to_batch_easy_apply_posts
    return apply_to_batch_easy_apply_posts(post_ids, pacing=pacing, task_manager=task_manager)


def run_indeed_apply_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    pacing: Optional[str] = None,
    max_jobs: Optional[int] = None,
):
    """
    Run Indeed Job Search & Indeed Apply crawler in persistent Firefox context.
    Executes scripts/indeed_job_search.py via run_scraper_subprocess_with_timeout
    with 180-second inactivity watchdog, in-stream JD recruiter email harvesting,
    and real-time terminal streaming.
    """
    script_path = os.path.join(PROJECT_ROOT, "scripts", "indeed_job_search.py")
    task_label = "Indeed Apply Collector"
    if location and location.strip():
        task_label = f"Indeed Apply Collector ({location.strip()})"

    from src.config import is_headless
    limit_val = max_jobs if (max_jobs and max_jobs > 0) else 50
    extra_env = {
        "SCRAPER_SOURCE": "dashboard",
        "SCRAPER_LIMIT": str(limit_val),
        "HEADLESS": "true" if is_headless() else "false",
        "SCRAPER_SEARCH_QUERY": query.strip() if (query and query.strip()) else "",
    }
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)
    if pacing:
        extra_env["SCRAPER_PACING"] = str(pacing)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=180.0,
        finish_message="Indeed Apply crawling and in-stream JD harvesting finished successfully.",
        extra_env=extra_env,
    )


def run_single_indeed_apply(post_id: str):
    """Run Indeed Apply submission for a single job post in Firefox."""
    from src.services.indeed_apply_service import apply_to_single_indeed_post
    post = get_post_by_id(post_id)
    title = (post.get("author_headline") if post else None) or f"Job #{post_id[:8]}"
    company = (post.get("author_name") if post else None) or "Company"
    task_manager.start_task(f"Indeed Apply — {title} @ {company}", total_items=1, short_name="Indeed Apply", snippet=company)
    try:
        result = apply_to_single_indeed_post(post_id, task_manager=task_manager)
        status = (result or {}).get("status")
        detail = (result or {}).get("detail", "")
        if status == "APPLIED":
            task_manager.finish_task(f"Indeed application successfully submitted for {title} @ {company}!")
        elif status == "NOT_FOUND":
            task_manager.finish_task(f"Position closed or not eligible ({detail}).")
        elif status == "REQUIRES_QUESTIONNAIRE":
            task_manager.finish_task(f"Custom screening questions encountered for {title}. Saved to Question Bank.")
        else:
            task_manager.finish_task(f"Indeed Apply completed for {title}: {detail}")
    except Exception as e:
        task_manager.fail_task(str(e))


def run_batch_indeed_apply(post_ids: List[str], pacing: str = "safe"):
    """Run sequential batch Indeed Apply submissions in Firefox using Question Bank answers."""
    from src.services.indeed_apply_service import apply_to_batch_indeed_posts
    try:
        return apply_to_batch_indeed_posts(post_ids, pacing=pacing, task_manager=task_manager)
    except Exception as e:
        task_manager.fail_task(str(e))
        raise


SCRAPER_REGISTRY: Dict[str, Dict[str, Any]] = {
    "linkedin": {
        "id": "linkedin",
        "name": "LinkedIn Posts",
        "icon": "💼",
        "description": "Scrapes hiring posts via search query in headed Firefox",
        "runner": run_linkedin_scraper,
    },
    "linkedin_jobs": {
        "id": "linkedin_jobs",
        "name": "LinkedIn Easy Apply",
        "icon": "⚡",
        "description": "Scrapes linkedin.com/jobs with Easy Apply (f_AL=true) and submits applications",
        "runner": run_linkedin_easy_apply_scraper,
    },
    "indeed_jobs": {
        "id": "indeed_jobs",
        "name": "Indeed Apply",
        "icon": "🎯",
        "description": "Scrapes indeed.com with Easily apply filter, harvests JD recruiter emails & submits applications",
        "runner": run_indeed_apply_scraper,
    },
    "infopark": {
        "id": "infopark",
        "name": "Infopark Kochi",
        "icon": "🏢",
        "description": "Scrapes active IT company openings and recruiter emails from infopark.in",
        "runner": run_infopark_scraper,
    },
}


def get_registered_scrapers() -> List[Dict[str, str]]:
    """Return public metadata of all registered website scrapers."""
    return [
        {
            "id": s["id"],
            "name": s["name"],
            "icon": s["icon"],
            "description": s["description"],
        }
        for s in SCRAPER_REGISTRY.values()
    ]


def run_scraper_by_source(
    source_id: str,
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    max_jobs: Optional[int] = None,
):
    """Dispatch and run a scraper background task by source ID with optional query, location, cycles, and max jobs."""
    source_lower = (source_id or "linkedin").strip().lower()
    scraper = SCRAPER_REGISTRY.get(source_lower)
    if not scraper:
        valid_sources = list(SCRAPER_REGISTRY.keys())
        raise ValueError(f"Unknown scraper source '{source_id}'. Supported sources: {valid_sources}")
    
    if source_lower == "linkedin":
        run_linkedin_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles)
    elif source_lower in ("linkedin_jobs", "easy_apply"):
        run_linkedin_easy_apply_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles, max_jobs=max_jobs)
    elif source_lower in ("indeed_jobs", "indeed", "indeed_apply"):
        run_indeed_apply_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles, max_jobs=max_jobs)
    else:
        scraper["runner"]()

