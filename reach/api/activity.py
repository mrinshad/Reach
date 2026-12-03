"""
Reach API v2: Activity, Queue, Stats & Health Router (/api/v2/activity).
Stage-native KPIs, sequential queue control, crash recovery, run history & retries.
"""

from typing import Any, Dict, List, Literal, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from psycopg2.extras import RealDictCursor

from reach.apply.question_bank import get_unanswered_screening_questions_count
import reach.apply.runners  # noqa: F401
import reach.outreach.runners  # noqa: F401
import reach.sources.runners  # noqa: F401
import reach.track.health  # noqa: F401

router = APIRouter(prefix="/api/v2/activity", tags=["Activity v2"])


class QueueTaskTargetPayload(BaseModel):
    task_id: Optional[str] = None


class QueueCancelPayload(BaseModel):
    task_id: Optional[str] = None
    scope: Optional[Literal["active", "paused", "queued"]] = None


class QueueClearPayload(BaseModel):
    scope: Literal["active", "pending"] = "pending"


class LogsDeletePayload(BaseModel):
    ids: Optional[List[str]] = None
    clear_all: bool = False
    delete_all: bool = False


class LogsRetryPayload(BaseModel):
    ids: List[str]
    mode: Optional[str] = "inplace"


def _compute_stage_stats() -> Dict[str, Any]:
    """Compute dashboard and top-strip KPI counts strictly from `stage` and `route`."""
    sql = """
    SELECT
        COUNT(*) AS total_posts,
        COUNT(*) FILTER (WHERE COALESCE(stage, 'new') = 'new') AS stage_new,
        COUNT(*) FILTER (WHERE stage = 'drafted') AS stage_drafted,
        COUNT(*) FILTER (WHERE stage = 'needs_answers') AS stage_needs_answers,
        COUNT(*) FILTER (WHERE stage = 'sent') AS stage_sent,
        COUNT(*) FILTER (WHERE stage = 'applied') AS stage_applied,
        COUNT(*) FILTER (WHERE stage = 'external') AS stage_external,
        COUNT(*) FILTER (WHERE stage = 'dismissed') AS stage_dismissed,
        COUNT(*) FILTER (WHERE route = 'email' AND COALESCE(stage, 'new') = 'new') AS email_new,
        COUNT(*) FILTER (WHERE route = 'easy_apply' AND COALESCE(stage, 'new') = 'new') AS easy_apply_new,
        COUNT(*) FILTER (WHERE route = 'easy_apply' AND stage = 'needs_answers') AS easy_apply_needs_answers,
        COUNT(*) FILTER (WHERE route = 'easy_apply' AND stage = 'applied') AS easy_apply_applied,
        COUNT(*) FILTER (WHERE route = 'indeed_apply' AND COALESCE(stage, 'new') = 'new') AS indeed_new,
        COUNT(*) FILTER (WHERE route = 'indeed_apply' AND stage = 'needs_answers') AS indeed_needs_answers,
        COUNT(*) FILTER (WHERE route = 'indeed_apply' AND stage = 'applied') AS indeed_applied,
        COUNT(*) FILTER (WHERE route = 'indeed_apply' AND stage = 'external') AS indeed_external
    FROM posts;
    """
    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql)
            counts = dict(cur.fetchone() or {})

    q_state = task_manager.get_state()
    pending_questions = get_unanswered_screening_questions_count()
    dismissed_stats = get_dismissed_roles_stats()
    sent_today = get_emails_sent_today()
    queued_count = len(q_state.get("queue") or []) + (1 if q_state.get("status") == "running" else 0)

    return {
        "sent_today": sent_today,
        "daily_limit": MAX_DAILY_SEND_LIMIT,
        "drafts_ready": int(counts.get("stage_drafted") or 0),
        "needs_answers": pending_questions,
        "tasks_queued": queued_count,
        "total_posts": int(counts.get("total_posts") or 0),
        "dismissed_roles_total": int(dismissed_stats.get("total") or 0),
        "stage_counts": {
            "new": int(counts.get("stage_new") or 0),
            "drafted": int(counts.get("stage_drafted") or 0),
            "needs_answers": int(counts.get("stage_needs_answers") or 0),
            "sent": int(counts.get("stage_sent") or 0),
            "applied": int(counts.get("stage_applied") or 0),
            "external": int(counts.get("stage_external") or 0),
            "dismissed": int(counts.get("stage_dismissed") or 0),
        },
        "route_counts": {
            "email_new": int(counts.get("email_new") or 0),
            "easy_apply_new": int(counts.get("easy_apply_new") or 0),
            "easy_apply_needs_answers": int(counts.get("easy_apply_needs_answers") or 0),
            "easy_apply_applied": int(counts.get("easy_apply_applied") or 0),
            "indeed_new": int(counts.get("indeed_new") or 0),
            "indeed_needs_answers": int(counts.get("indeed_needs_answers") or 0),
            "indeed_applied": int(counts.get("indeed_applied") or 0),
            "indeed_external": int(counts.get("indeed_external") or 0),
        },
    }


from reach.core.config import DEFAULT_DB_URL
from reach.core.db import get_connection
from reach.core.queue import new_queue as task_manager
from reach.outreach.limits import MAX_DAILY_SEND_LIMIT, get_emails_sent_today
from reach.screening.dismissed import get_dismissed_roles_stats
from reach.track.activity import (
    clear_activity_logs,
    delete_activity_logs_batch,
    get_activity_log_by_id,
    get_activity_log_counts,
    get_activity_logs,
    reset_activity_log_for_retry,
)
from reach.track.analytics import get_analytics_summary
from reach.track.health import get_system_health


def _reconstruct_and_retry(run: Dict[str, Any]) -> Dict[str, Any]:
    """Re-enqueue a completed/failed/cancelled task run using stage-native checks."""
    t_type = (run.get("task_type") or "").strip().lower()
    t_name = run.get("task_name") or "Re-executed Task"
    s_name = run.get("short_name") or t_name
    params = run.get("parameters") or {}
    run_id = run.get("id")

    if t_type in ("crawler", "scraper", "easy_apply_scraper"):
        src = str(params.get("source") or "linkedin_posts").lower()
        q, loc, tf = params.get("query"), params.get("location"), params.get("time_filter") or "24h"
        if src == "infopark":
            runner_name, runner_params = "run_infopark_scraper", {}
        elif src in ("linkedin_jobs", "easy_apply"):
            runner_name, runner_params = "run_linkedin_easy_apply_scraper", {"query": q, "location": loc or "India", "time_filter": tf}
        elif src == "indeed":
            runner_name, runner_params = "run_indeed_apply_scraper", {"query": q, "location": loc or "India", "time_filter": tf}
        else:
            runner_name, runner_params = "run_linkedin_scraper", {"query": q, "location": loc, "time_filter": tf}
        res = task_manager.enqueue_task(
            task_type="crawler", task_name=t_name, parameters=runner_params, runner=runner_name,
            short_name=s_name, snippet=q or src,
            metadata={"source": src, "query": q, "location": loc, "time_filter": tf, "reexecuted_from": run_id},
            task_id=run_id,
        )
    elif t_type in ("chatgpt", "chatgpt_batch"):
        post_ids = params.get("post_ids") or ([params.get("post_id")] if params.get("post_id") else [])
        if not post_ids:
            raise ValueError(f"No post IDs found in task parameters for {run_id}")
        res = task_manager.enqueue_task(
            task_type="chatgpt", task_name=f"Re-run: {t_name}",
            parameters={"post_ids": post_ids, "force": True}, runner="run_chatgpt_batch",
            short_name=s_name, snippet=f"{len(post_ids)} posts",
            metadata={"count": len(post_ids), "post_ids": post_ids, "force": True, "reexecuted_from": run_id},
            task_id=run_id,
        )
    elif t_type in ("gmail_send", "gmail_send_batch"):
        post_ids = params.get("post_ids") or ([params.get("post_id")] if params.get("post_id") else [])
        if not post_ids:
            raise ValueError(f"No post IDs found in task parameters for {run_id}")
        with get_connection(DEFAULT_DB_URL) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT id FROM posts WHERE id = ANY(%s) AND COALESCE(stage, 'new') != 'sent';", (list(post_ids),))
                unsent = [r[0] for r in cur.fetchall()]
        targets = unsent or post_ids
        if len(targets) == 1:
            res = task_manager.enqueue_task(
                task_type="gmail_send", task_name=t_name,
                parameters={"post_id": targets[0]}, runner="run_send_single_draft",
                short_name=s_name, snippet=targets[0][:12],
                metadata={"post_id": targets[0], "reexecuted_from": run_id}, task_id=run_id,
            )
        else:
            res = task_manager.enqueue_task(
                task_type="gmail_send_batch", task_name=t_name,
                parameters={"post_ids": targets}, runner="run_send_batch_drafts",
                short_name=s_name, snippet=f"{len(targets)} applications",
                metadata={"count": len(targets), "post_ids": targets, "reexecuted_from": run_id}, task_id=run_id,
            )
    elif t_type == "gmail_draft":
        pid = params.get("post_id")
        if not pid:
            raise ValueError(f"No post_id found for {run_id}")
        res = task_manager.enqueue_task(
            task_type="gmail_draft", task_name=t_name,
            parameters={"post_id": pid}, runner="run_open_gmail_draft",
            short_name=s_name, snippet=pid[:12],
            metadata={"post_id": pid, "reexecuted_from": run_id}, task_id=run_id,
        )
    elif t_type == "easy_apply":
        pid = params.get("post_id")
        if not pid:
            raise ValueError(f"No post_id found for {run_id}")
        res = task_manager.enqueue_task(
            task_type="easy_apply", task_name=t_name,
            parameters={"post_id": pid}, runner="run_single_easy_apply",
            short_name=s_name, snippet=pid[:12],
            metadata={"post_id": pid, "reexecuted_from": run_id}, task_id=run_id,
        )
    elif t_type in ("indeed_apply", "indeed_apply_batch"):
        post_ids = params.get("post_ids") or ([params.get("post_id")] if params.get("post_id") else [])
        if not post_ids:
            raise ValueError(f"No post IDs found for {run_id}")
        if len(post_ids) == 1:
            runner_name, runner_params = "run_single_indeed_apply", {"post_id": post_ids[0]}
        else:
            runner_name, runner_params = "run_batch_indeed_apply", {"post_ids": post_ids, "pacing": params.get("pacing") or "safe"}
        res = task_manager.enqueue_task(
            task_type=t_type, task_name=t_name, parameters=runner_params, runner=runner_name,
            short_name=s_name, snippet=f"{len(post_ids)} jobs",
            metadata={"post_ids": post_ids, "reexecuted_from": run_id}, task_id=run_id,
        )
    elif t_type == "service_login":
        svc = params.get("service") or "linkedin"
        res = task_manager.enqueue_task(
            task_type="service_login", task_name=t_name,
            parameters={"service": svc}, runner="run_interactive_login",
            short_name=s_name, snippet="Browser Authentication",
            metadata={"service": svc, "reexecuted_from": run_id}, task_id=run_id,
        )
    else:
        raise ValueError(f"Unsupported task type '{t_type}' for retry.")

    if run_id and res:
        reset_activity_log_for_retry(run_id, queue_pos=res.get("position", 0))
    return res


@router.get("/stats")
def get_stats_v2():
    """Return top-strip KPI counts and stage/route totals."""
    return _compute_stage_stats()


@router.get("/analytics")
def get_analytics_v2(days: Optional[int] = Query(30)):
    """Return historical analytics series for the Activity tab."""
    return get_analytics_summary(days=days)


@router.get("/health")
def get_health_v2():
    """Check DB connectivity and browser session cookies."""
    return get_system_health()


@router.get("/queue")
def get_queue_status():
    """Return current running task, queue items, pause state, and live logs."""
    return task_manager.get_state()


@router.post("/queue/pause")
def pause_queue(payload: Optional[QueueTaskTargetPayload] = None):
    """Pause the active sequential task."""
    tid = payload.task_id if payload else None
    ok = task_manager.pause_active_task(task_id=tid)
    return {"success": ok, "message": "Task paused." if ok else "No matching running task to pause."}


@router.post("/queue/resume")
def resume_queue(payload: Optional[QueueTaskTargetPayload] = None):
    """Resume a paused task."""
    tid = payload.task_id if payload else None
    ok = task_manager.resume_task(task_id=tid)
    return {"success": ok, "message": "Task resumed." if ok else "No paused task to resume."}


@router.post("/queue/cancel")
def cancel_queue_task(payload: Optional[QueueCancelPayload] = None):
    """Cancel active, paused, or queued task."""
    tid = payload.task_id if payload else None
    scope = payload.scope if payload else None
    if scope == "queued":
        if not tid or not task_manager.cancel_queued_task(tid):
            raise HTTPException(status_code=404, detail="Queued task not found.")
        return {"success": True, "message": f"Queued task {tid} cancelled."}
    if scope == "paused":
        if not tid or not task_manager.cancel_paused_task(tid):
            raise HTTPException(status_code=404, detail="Paused task not found.")
        return {"success": True, "message": f"Paused task {tid} cancelled."}

    if tid and task_manager.cancel_queued_task(tid):
        return {"success": True, "message": f"Queued task {tid} cancelled."}
    ok = task_manager.cancel_active_task(task_id=tid)
    return {"success": ok, "message": "Active task cancelled." if ok else "No matching active task."}


@router.post("/queue/clear")
def clear_queue(payload: Optional[QueueClearPayload] = None):
    """Clear active/finished state (`scope='active'`) or pending queued items (`scope='pending'`)."""
    scope = payload.scope if payload else "pending"
    if scope == "active":
        task_manager.clear_task()
        return {"success": True, "scope": "active", "cleared": 0, "message": "Active task state cleared."}
    cleared = task_manager.clear_queue()
    return {"success": True, "scope": "pending", "cleared": cleared, "message": f"Cleared {cleared} pending queued task(s)."}


@router.get("/recovery")
def get_recovery_status_v2():
    """Check whether interrupted/queued tasks exist from a prior server session."""
    return task_manager.get_recovery_status()


@router.post("/recovery/resume")
def resume_recovery_v2():
    """Resume recovered tasks from previous session."""
    count = task_manager.resume_recoverable_tasks()
    return {"success": True, "resumed_count": count}


@router.post("/recovery/discard")
def discard_recovery_v2():
    """Discard recovered tasks from previous session."""
    count = task_manager.discard_recoverable_tasks()
    return {"success": True, "discarded_count": count}


@router.get("/logs/counts")
def get_log_counts_v2():
    """Return task run counts by type and status."""
    return get_activity_log_counts()


@router.get("/logs")
def list_logs_v2(
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    status: Optional[str] = Query(None),
    task_type: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
):
    """List task run logs from `tasks` table."""
    return get_activity_logs(
        limit=limit,
        offset=offset,
        status=status,
        task_type=task_type,
        from_date=from_date,
        to_date=to_date,
    )


@router.get("/logs/{log_id}")
def get_log_detail_v2(log_id: str):
    """Fetch a single task run log record."""
    run = get_activity_log_by_id(log_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Activity log '{log_id}' not found.")
    return run


@router.post("/logs/delete")
def delete_logs_v2(payload: LogsDeletePayload):
    """Delete selected run logs or clear all logs (`clear_all=True` / `delete_all=True`)."""
    if payload.clear_all or payload.delete_all:
        count = clear_activity_logs()
        return {"success": True, "deleted_count": count, "clear_all": True}

    ids = [lid.strip() for lid in (payload.ids or []) if lid and lid.strip()]
    if not ids:
        raise HTTPException(status_code=400, detail="Provide `ids` or set `clear_all=True`.")
    if task_manager.get_state().get("status") == "running" and task_manager._current_task_id in ids:
        raise HTTPException(status_code=400, detail="Cannot delete a currently running task.")
    for lid in ids:
        task_manager.cancel_queued_task(lid)
    deleted = delete_activity_logs_batch(ids)
    return {"success": True, "deleted_count": deleted, "clear_all": False}


@router.post("/logs/retry")
def retry_logs_v2(payload: LogsRetryPayload):
    """Re-enqueue one or more past task runs."""
    ids = [lid.strip() for lid in payload.ids if lid and lid.strip()]
    if not ids:
        raise HTTPException(status_code=400, detail="No log IDs provided to retry.")

    queued = []
    errors = []
    for lid in ids:
        run = get_activity_log_by_id(lid)
        if not run:
            errors.append({"id": lid, "error": "Not found"})
            continue
        try:
            res = _reconstruct_and_retry(run)
            queued.append(res)
        except Exception as exc:
            errors.append({"id": lid, "error": str(exc)})

    if not queued and errors:
        raise HTTPException(status_code=400, detail=errors[0]["error"])
    return {"success": True, "queued_count": len(queued), "errors": errors, "tasks": queued}
