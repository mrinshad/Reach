"""
Reach API v2: Outreach & Dispatch Router (/api/v2/outreach).
Unified draft generation, cooldown preflight, direct outreach, and Gmail dispatch.
"""

import hashlib
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel
from psycopg2.extras import RealDictCursor

from reach.core.config import DEFAULT_DB_URL
from reach.core.db import STAGE_TO_STATUS, get_connection
from reach.core.queue import new_queue as task_manager
from reach.outreach.limits import (
    SEND_COOLDOWN_DAYS,
    check_send_cooldown,
    get_emails_sent_today,
)
import reach.outreach.runners  # noqa: F401 - ensures outreach runners are registered

router = APIRouter(prefix="/api/v2/outreach", tags=["Outreach v2"])

DEFAULT_OUTREACH_SUBJECT = "Full-Stack Software Engineer – Job Opportunities"
DEFAULT_OUTREACH_BODY = """Hi,

I'm Mohammed Rinshad, a Full-Stack Software Engineer with 3+ years of experience in web and enterprise application development.

Regards,
Mohammed Rinshad P"""


class OutreachGeneratePayload(BaseModel):
    ids: List[str]
    force: bool = False


class OutreachIdsPayload(BaseModel):
    ids: List[str]


class DirectOutreachV2Payload(BaseModel):
    recipient_email: str
    company_name: Optional[str] = None
    location: Optional[str] = None
    subject: Optional[str] = None
    body: Optional[str] = None
    mode: str = "send"


def _fetch_job_briefs(job_ids: List[str]) -> List[Dict[str, Any]]:
    if not job_ids:
        return []
    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT id, author_name, contact_emails, COALESCE(stage, 'new') AS stage "
                "FROM posts WHERE id = ANY(%s);",
                (list(job_ids),),
            )
            return [dict(r) for r in cur.fetchall()]


def _format_wait(seconds: int) -> str:
    days, rem = divmod(max(0, seconds), 86400)
    hours, rem = divmod(rem, 3600)
    mins = rem // 60
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if not parts and mins:
        parts.append(f"{mins} minute{'s' if mins != 1 else ''}")
    return " ".join(parts[:2]) or "less than a minute"


@router.post("/generate")
def generate_drafts(payload: OutreachGeneratePayload):
    """Enqueue single or batch ChatGPT draft generation."""
    clean_ids = [jid.strip() for jid in payload.ids if jid and jid.strip()]
    if not clean_ids:
        raise HTTPException(status_code=400, detail="No job IDs provided.")

    count = len(clean_ids)
    if count == 1:
        briefs = _fetch_job_briefs(clean_ids)
        author = (briefs[0].get("author_name") if briefs else None) or f"Job #{clean_ids[0][:8]}"
        task_name = f"Generate Email — {author}"
        short_name, snippet = "ChatGPT Email", author
    else:
        task_name = f"Batch Email Generation ({count} jobs)"
        short_name, snippet = "Batch Email Gen", f"{count} jobs"

    res = task_manager.enqueue_task(
        task_type="chatgpt",
        task_name=task_name,
        parameters={"post_ids": clean_ids, "force": payload.force},
        runner="run_chatgpt_batch",
        short_name=short_name,
        snippet=snippet,
        metadata={"count": count, "post_ids": clean_ids, "force": payload.force},
    )
    return {"success": True, "count": count, **res}


@router.post("/send")
def send_drafts(payload: OutreachIdsPayload):
    """Enqueue single or batch Gmail dispatch (`REACH_DRY_RUN=1` safe)."""
    clean_ids = [jid.strip() for jid in payload.ids if jid and jid.strip()]
    if not clean_ids:
        raise HTTPException(status_code=400, detail="No job IDs provided.")

    cd = check_send_cooldown(clean_ids)
    blocked = cd.get("blocked", [])
    allowed = cd.get("allowed", [])
    if blocked and not allowed:
        details = "; ".join(f"{b['recipient']} (wait {_format_wait(b['wait_seconds'])})" for b in blocked)
        raise HTTPException(
            status_code=409,
            detail=f"Recipient(s) already emailed within {SEND_COOLDOWN_DAYS} days: {details}",
        )

    if len(allowed) == 1:
        briefs = _fetch_job_briefs(allowed)
        author = (briefs[0].get("author_name") if briefs else None) or "Recruiter"
        res = task_manager.enqueue_task(
            task_type="gmail_send",
            task_name=f"Send Email — {author}",
            parameters={"post_id": allowed[0]},
            runner="run_send_single_draft",
            short_name="Send Email",
            snippet=author,
            metadata={"post_id": allowed[0], "author": author},
        )
    else:
        res = task_manager.enqueue_task(
            task_type="gmail_send_batch",
            task_name=f"Batch Email Sending ({len(allowed)} applications)",
            parameters={"post_ids": allowed},
            runner="run_send_batch_drafts",
            short_name="Batch Send",
            snippet=f"{len(allowed)} applications",
            metadata={"count": len(allowed), "post_ids": allowed, "skipped_cooldown": [b["post_id"] for b in blocked]},
        )
    return {"success": True, "skipped_cooldown": blocked, "allowed": allowed, **res}


@router.post("/preflight")
def preflight_send(payload: OutreachIdsPayload):
    """Check recipient 30-day cooldown and daily quota before queueing Gmail."""
    clean_ids = [jid.strip() for jid in payload.ids if jid and jid.strip()]
    sent_today = get_emails_sent_today()
    if not clean_ids:
        return {"success": True, "cooldown_days": SEND_COOLDOWN_DAYS, "sent_today": sent_today, "blocked": [], "allowed": []}
    cd = check_send_cooldown(clean_ids)
    return {"success": True, "sent_today": sent_today, **cd}


@router.post("/{job_id}/open-gmail")
def open_gmail_compose(job_id: str):
    """Enqueue opening a populated Gmail compose dialog for one job."""
    briefs = _fetch_job_briefs([job_id])
    if not briefs:
        raise HTTPException(status_code=404, detail="Job not found")
    author = briefs[0].get("author_name") or f"Job #{job_id[:8]}"
    res = task_manager.enqueue_task(
        task_type="gmail_draft",
        task_name=f"Gmail Draft — {author}",
        parameters={"post_id": job_id},
        runner="run_open_gmail_draft",
        short_name="Gmail Draft",
        snippet=author,
        metadata={"post_id": job_id, "author": author},
    )
    return {"success": True, **res}


@router.post("/direct")
def create_direct_outreach(payload: DirectOutreachV2Payload):
    """Create a standalone direct cold-outreach entry and enqueue send or draft compose."""
    recipient = (payload.recipient_email or "").strip()
    if not recipient or "@" not in recipient:
        raise HTTPException(status_code=400, detail="A valid recipient_email is required.")

    company = (payload.company_name or "").strip()
    author_name = company or recipient
    subject = (payload.subject or "").strip() or DEFAULT_OUTREACH_SUBJECT
    body = (payload.body or "").strip() or DEFAULT_OUTREACH_BODY
    mode = (payload.mode or "send").strip().lower()
    post_url = f"direct://{uuid.uuid4().hex[:12]}"
    job_id = hashlib.sha256(post_url.encode()).hexdigest()[:32]
    full_text = f"Direct opportunity outreach to {author_name} ({recipient}).\n\nSubject: {subject}\n\n{body}"

    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO posts (
                    id, post_url, author_name, author_headline, posted_date_raw,
                    full_text, contact_emails, location,
                    source, route, stage, status, category,
                    generated_subject, generated_body, created_at, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s,
                    'direct', 'email', 'drafted', %s, 'EMAIL_OUTREACH',
                    %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                );
                """,
                (
                    job_id, post_url, author_name, "Direct Opportunity Outreach",
                    datetime.now().strftime("%d-%m-%Y"), full_text, [recipient],
                    payload.location, STAGE_TO_STATUS["drafted"], subject, body,
                ),
            )
        conn.commit()

    if mode == "draft":
        res = task_manager.enqueue_task(
            task_type="gmail_draft",
            task_name=f"Direct Opportunity Draft ({recipient})",
            parameters={"post_id": job_id},
            runner="run_open_gmail_draft",
            short_name="Direct Draft",
            snippet=recipient,
            metadata={"post_id": job_id, "recipient": recipient},
        )
    else:
        res = task_manager.enqueue_task(
            task_type="gmail_send",
            task_name=f"Direct Opportunity Send ({recipient})",
            parameters={"post_id": job_id},
            runner="run_send_single_draft",
            short_name="Direct Send",
            snippet=recipient,
            metadata={"post_id": job_id, "recipient": recipient},
        )
    return {"success": True, "id": job_id, "post_id": job_id, **res}
