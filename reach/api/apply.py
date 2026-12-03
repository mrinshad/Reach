"""
Reach API v2: Apply & Question Bank Router (/api/v2/apply).
Handles LinkedIn Easy Apply, Indeed SmartApply, safeguard rate-limit status,
and Question Bank CRUD + DB-first AI answering.
"""

from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from reach.apply.question_bank import (
    create_or_update_question,
    delete_questions_batch,
    get_aggregated_question_bank,
    save_stored_answers,
)
from reach.apply.rate_limit import (
    get_rate_limit_safeguard_status,
    reset_rate_limit_safeguard,
)
import reach.apply.runners  # noqa: F401 - ensures apply runners are registered
from reach.core.config import DEFAULT_DB_URL
from reach.core.db import get_connection
from reach.core.queue import new_queue as task_manager

router = APIRouter(prefix="/api/v2/apply", tags=["Apply v2"])


class ApplyBatchV2Payload(BaseModel):
    ids: Optional[List[str]] = None
    all_screened: bool = False
    all_ready: bool = False
    pacing: str = "safe"


class CreateQuestionV2Payload(BaseModel):
    question: str
    category: Optional[str] = None
    answer: Optional[str] = None
    default_placeholder: Optional[str] = None
    options: Optional[List[str]] = None


class SaveQuestionAnswersV2Payload(BaseModel):
    answers: Dict[str, str]


class DeleteQuestionsV2Payload(BaseModel):
    keys: List[str]


class AnswerQuestionsV2Payload(BaseModel):
    limit: Optional[int] = None
    delay: float = 2.0
    headless: Optional[bool] = None
    feed_then_answer: bool = False


def _select_apply_target_ids(route_name: str, payload: ApplyBatchV2Payload) -> List[str]:
    """Resolve target job IDs strictly using `route` and `stage`."""
    if payload.all_ready:
        with get_connection(DEFAULT_DB_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM posts WHERE route = %s AND COALESCE(stage, 'new') = 'new' ORDER BY created_at DESC;",
                    (route_name,),
                )
                return [r[0] for r in cur.fetchall()]
    if payload.all_screened:
        with get_connection(DEFAULT_DB_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM posts WHERE route = %s AND stage = 'needs_answers' ORDER BY created_at DESC;",
                    (route_name,),
                )
                return [r[0] for r in cur.fetchall()]
    return [jid.strip() for jid in (payload.ids or []) if jid and jid.strip()]


@router.post("/easy-apply")
def trigger_easy_apply(payload: ApplyBatchV2Payload):
    """Unified single & batch LinkedIn Easy Apply execution (`REACH_DRY_RUN=1` safe)."""
    safeguard = get_rate_limit_safeguard_status()
    if safeguard.get("is_paused"):
        raise HTTPException(
            status_code=429,
            detail=safeguard.get("safeguard_reason") or "Easy Apply paused due to LinkedIn rate limit safeguard.",
        )

    target_ids = _select_apply_target_ids("easy_apply", payload)
    if not target_ids:
        raise HTTPException(status_code=400, detail="No Easy Apply jobs found for selection.")

    pacing = payload.pacing or "safe"
    count = len(target_ids)
    if count == 1 and not payload.all_ready and not payload.all_screened:
        res = task_manager.enqueue_task(
            task_type="easy_apply",
            task_name=f"Easy Apply — #{target_ids[0][:8]}",
            parameters={"post_id": target_ids[0]},
            runner="run_single_easy_apply",
            short_name="Easy Apply",
            snippet=target_ids[0][:12],
            metadata={"post_id": target_ids[0], "pacing": pacing},
        )
    else:
        label = "Rerun Screened" if payload.all_screened else ("All Ready Jobs" if payload.all_ready else "Selected")
        res = task_manager.enqueue_task(
            task_type="easy_apply_batch",
            task_name=f"Batch Easy Apply — {label} ({count} jobs)",
            parameters={"post_ids": target_ids, "pacing": pacing},
            runner="run_batch_easy_apply",
            short_name="Batch Easy Apply",
            snippet=f"{count} jobs",
            metadata={"count": count, "all_screened": payload.all_screened, "all_ready": payload.all_ready, "pacing": pacing, "post_ids": target_ids[:50]},
        )
    return {"success": True, "count": count, **res}


@router.post("/indeed")
def trigger_indeed_apply(payload: ApplyBatchV2Payload):
    """Unified single & batch Indeed SmartApply execution (`REACH_DRY_RUN=1` safe)."""
    target_ids = _select_apply_target_ids("indeed_apply", payload)
    if not target_ids:
        raise HTTPException(status_code=400, detail="No Indeed Apply jobs found for selection.")

    pacing = payload.pacing or "safe"
    count = len(target_ids)
    if count == 1 and not payload.all_ready and not payload.all_screened:
        res = task_manager.enqueue_task(
            task_type="indeed_apply",
            task_name=f"Indeed Apply — #{target_ids[0][:8]}",
            parameters={"post_id": target_ids[0]},
            runner="run_single_indeed_apply",
            short_name="Indeed Apply",
            snippet=target_ids[0][:12],
            metadata={"post_id": target_ids[0], "pacing": pacing},
        )
    else:
        res = task_manager.enqueue_task(
            task_type="indeed_apply_batch",
            task_name=f"Batch Indeed Apply ({count} jobs)",
            parameters={"post_ids": target_ids, "pacing": pacing},
            runner="run_batch_indeed_apply",
            short_name="Batch Indeed Apply",
            snippet=f"{count} jobs",
            metadata={"count": count, "all_ready": payload.all_ready, "all_screened": payload.all_screened, "pacing": pacing, "post_ids": target_ids[:50]},
        )
    return {"success": True, "count": count, **res}


@router.get("/rate-limit")
def get_rate_limit():
    """Return current LinkedIn rate-limit safeguard pause status."""
    return get_rate_limit_safeguard_status()


@router.post("/rate-limit/resume")
def resume_rate_limit():
    """Clear LinkedIn rate-limit safeguard pause."""
    return reset_rate_limit_safeguard()


@router.get("/questions")
def list_questions(
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
):
    """List Question Bank entries from `screening_questions` table."""
    return get_aggregated_question_bank(
        category=category if isinstance(category, str) else None,
        search=search if isinstance(search, str) else None,
        status=status if isinstance(status, str) else None,
        sort_by=sort_by if isinstance(sort_by, str) else None,
        from_date=from_date if isinstance(from_date, str) and from_date.strip() else None,
        to_date=to_date if isinstance(to_date, str) and to_date.strip() else None,
    )


@router.post("/questions")
def create_question(payload: CreateQuestionV2Payload):
    """Create or update a screening question in `screening_questions`."""
    if not payload.question or not payload.question.strip():
        raise HTTPException(status_code=400, detail="question text cannot be empty.")
    res = create_or_update_question(
        question_text=payload.question,
        category=payload.category,
        answer=payload.answer,
        default_placeholder=payload.default_placeholder,
        options=payload.options,
    )
    return {"success": True, "question": res}


@router.post("/questions/answers")
def save_question_answers(payload: SaveQuestionAnswersV2Payload):
    """Persist approved Question Bank answers (`status='ANSWERED'`)."""
    res = save_stored_answers(payload.answers)
    return {"success": True, **res}


@router.post("/questions/delete")
def delete_questions(payload: DeleteQuestionsV2Payload):
    """Mark one or more Question Bank entries deleted (`status='DELETED'` tombstones)."""
    keys = [k.strip() for k in payload.keys if k and k.strip()]
    if not keys:
        raise HTTPException(status_code=400, detail="No question keys provided.")
    count = delete_questions_batch(keys)
    return {"success": True, "deleted_count": count}


@router.post("/questions/answer")
def answer_pending_questions_task(payload: Optional[AnswerQuestionsV2Payload] = None):
    """Enqueue DB-first AI question answering (optionally feeding approved answers first)."""
    cfg = payload or AnswerQuestionsV2Payload()
    label = "Feed & Answer Questions" if cfg.feed_then_answer else "AI Answer Questions"
    res = task_manager.enqueue_task(
        task_type="answer_questions",
        task_name=label,
        parameters={
            "limit": cfg.limit,
            "delay": cfg.delay,
            "headless": cfg.headless,
            "feed_then_answer": cfg.feed_then_answer,
        },
        runner="run_answer_pending_questions",
        short_name="Answer Questions",
        snippet=f"limit={cfg.limit}" if cfg.limit else "All pending",
        metadata={
            "limit": cfg.limit,
            "delay": cfg.delay,
            "headless": cfg.headless,
            "feed_then_answer": cfg.feed_then_answer,
        },
    )
    return {"success": True, **res}
