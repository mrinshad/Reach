"""
Reach API v2: Jobs & Crawlers Router (/api/v2/jobs).
Reads and writes canonical `stage`, `source`, and `route` columns only.
"""

import hashlib
import os
import sys
import uuid
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel
from psycopg2.extras import RealDictCursor

from reach.core.config import DEFAULT_DB_URL
from reach.core.db import STAGE_TO_STATUS, get_connection, set_stage
from reach.core.queue import new_queue as task_manager
from reach.core.text import canonicalize_url, extract_emails, extract_phone_numbers
from reach.screening.dismissed import add_dismissed_role, detect_post_source
from reach.screening.experience import extract_experience
from reach.sources.registry import get_registered_scrapers
import reach.sources.runners  # noqa: F401 - ensures crawler runners are registered
from reach.track.analytics import (
    get_distinct_locations,
    get_distinct_rejection_reasons,
    get_rejection_reasons_with_counts,
)

router = APIRouter(prefix="/api/v2/jobs", tags=["Jobs v2"])

VALID_STAGES = set(STAGE_TO_STATUS.keys())
JOB_SELECT_COLUMNS = """
    id, post_url, author_name, author_headline, author_profile,
    posted_date_raw, full_text, contact_emails, contact_phones, external_links,
    min_experience, max_experience, raw_experience, seniority_level, is_fresher,
    source, route, COALESCE(stage, 'new') AS stage,
    generated_subject, generated_body, sent_at, rejection_reason,
    is_potential_spam, potential_spam_reason, location, platform_job_id,
    created_at, updated_at
"""


class JobUpdatePayload(BaseModel):
    subject: Optional[str] = None
    body: Optional[str] = None
    generated_subject: Optional[str] = None
    generated_body: Optional[str] = None
    contact_emails: Optional[List[str]] = None
    location: Optional[str] = None
    author_headline: Optional[str] = None
    author_name: Optional[str] = None


class ManualJobPayload(BaseModel):
    author_name: Optional[str] = None
    company: Optional[str] = None
    author_headline: Optional[str] = None
    title: Optional[str] = None
    full_text: Optional[str] = None
    content: Optional[str] = None
    description: Optional[str] = None
    email: Optional[str] = None
    contact_emails: Optional[List[str]] = None
    post_url: Optional[str] = None
    location: Optional[str] = None
    source: str = "manual"
    route: str = "email"


class JobsStagePayload(BaseModel):
    ids: List[str]
    stage: str
    route: Optional[str] = None
    reason: Optional[str] = None
    add_to_dismissed_roles: bool = False


class JobsIdsPayload(BaseModel):
    ids: List[str]


class JobsDismissPayload(BaseModel):
    ids: List[str]
    reason: Optional[str] = None
    add_to_dismissed_roles: bool = False
    blacklist_role: Optional[bool] = None


class JobsSpamPayload(BaseModel):
    ids: List[str]
    reason: Optional[str] = "Scam"


class CrawlItemPayload(BaseModel):
    query: Optional[str] = None
    search_query: Optional[str] = None
    location: Optional[str] = None
    time_filter: Optional[str] = None
    cycles: Optional[int] = None
    max_jobs: Optional[int] = None
    limit: Optional[int] = None
    pacing: Optional[str] = None


class CrawlPayload(BaseModel):
    source: str = "linkedin_posts"
    query: Optional[str] = None
    search_query: Optional[str] = None
    location: Optional[str] = None
    time_filter: Optional[str] = "24h"
    cycles: Optional[int] = None
    max_jobs: Optional[int] = None
    limit: Optional[int] = None
    pacing: Optional[str] = None
    items: Optional[List[CrawlItemPayload]] = None


def _normalize_source_id(src: str) -> str:
    s = (src or "linkedin_posts").strip().lower()
    aliases = {
        "linkedin": "linkedin_posts",
        "linkedin_posts": "linkedin_posts",
        "easy_apply": "linkedin_jobs",
        "linkedin_jobs": "linkedin_jobs",
        "indeed": "indeed",
        "indeed_apply": "indeed",
        "indeed_jobs": "indeed",
        "infopark": "infopark",
    }
    return aliases.get(s, s)


def _crawl_labels(source_id: str, query: Optional[str], location: Optional[str], time_filter: Optional[str]):
    label_map = {
        "linkedin_posts": "LinkedIn Posts",
        "linkedin_jobs": "Easy Apply Crawler",
        "indeed": "Indeed Apply Crawler",
        "infopark": "Infopark Scraper",
    }
    short_name = label_map.get(source_id, f"{source_id.title()} Scraper")
    parts = []
    if query and query.strip():
        q = query.strip().strip("'\"")
        parts.append(f'"{q[:20]}..."' if len(q) > 22 else f'"{q}"')
    if location and location.strip():
        parts.append(location.strip().split(",")[0].strip())
    if time_filter and time_filter.lower() not in ("24h", "today"):
        parts.append(f"[{time_filter}]")
    snippet = " • ".join(parts) if parts else "Default Search"
    return f"{short_name} ({snippet})", short_name, snippet


def _hydrate_job_metadata(row: Dict[str, Any]) -> Dict[str, Any]:
    """Ensure legacy rows missing canonical `source` or `route` still expose clean values."""
    if not row.get("source"):
        raw_src = (detect_post_source(row.get("id"), row.get("post_url")) or "").lower()
        pid = (row.get("id") or "").lower()
        if "infopark" in raw_src or pid.startswith("infopark_"):
            row["source"] = "infopark"
        elif "easy apply" in raw_src or pid.startswith("easy_apply_"):
            row["source"] = "linkedin_jobs"
        elif "indeed" in raw_src or pid.startswith("ind_"):
            row["source"] = "indeed"
        elif "linkedin" in raw_src:
            row["source"] = "linkedin_posts"
        else:
            row["source"] = "manual"
    if not row.get("route"):
        src = row["source"]
        if src == "linkedin_jobs":
            row["route"] = "easy_apply"
        elif src == "indeed" and not row.get("contact_emails"):
            row["route"] = "indeed_apply"
        elif row.get("contact_emails"):
            row["route"] = "email"
        else:
            row["route"] = "external"
    return row


def _get_job_stage_row(job_id: str) -> Optional[Dict[str, Any]]:
    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"SELECT {JOB_SELECT_COLUMNS} FROM posts WHERE id = %s;", (job_id,))
            row = cur.fetchone()
            return _hydrate_job_metadata(dict(row)) if row else None


def _blacklist_titles_for_ids(job_ids: List[str], reason: Optional[str]) -> None:
    if not job_ids:
        return
    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT id, author_headline, author_name, source, route, post_url FROM posts WHERE id = ANY(%s);",
                (list(job_ids),),
            )
            rows = cur.fetchall()
    for r in rows:
        headline = r.get("author_headline") or r.get("author_name")
        if headline and headline.strip():
            src = r.get("source") or detect_post_source(None, r.get("post_url"))
            try:
                add_dismissed_role(headline.strip(), source=src, reason=reason, force=True)
            except Exception:
                pass


@router.get("")
def list_jobs(
    stage: Optional[str] = Query(None, description="new|drafted|needs_answers|sent|applied|external|dismissed|active|history|review_all|all"),
    source: Optional[str] = Query(None, description="linkedin_posts|linkedin_jobs|indeed|infopark|manual|direct|all"),
    route: Optional[str] = Query(None, description="email|easy_apply|indeed_apply|portal|all"),
    search: Optional[str] = Query(None),
    min_exp: Optional[float] = Query(None),
    max_exp: Optional[float] = Query(None),
    reason: Optional[str] = Query(None),
    date_filter: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None),
    to_date: Optional[str] = Query(None),
    location: Optional[str] = Query(None),
    experience_only: bool = Query(False),
    has_email: Optional[bool] = Query(None),
    order_by: Optional[str] = Query(None),
    limit: int = Query(25, ge=1, le=200),
    offset: int = Query(0, ge=0),
):
    """Query jobs using stage, source, and route filters."""
    where_clauses: List[str] = []
    params: List[Any] = []

    if stage and stage.lower() != "all":
        st = stage.lower().strip()
        if st == "active":
            where_clauses.append("COALESCE(stage, 'new') IN ('new', 'drafted', 'needs_answers')")
        elif st == "history":
            where_clauses.append("COALESCE(stage, 'new') IN ('sent', 'applied', 'external', 'dismissed')")
        elif st == "review_all":
            where_clauses.append(
                "(COALESCE(stage, 'new') IN ('drafted', 'new') "
                "OR (stage = 'sent' AND generated_body IS NOT NULL AND length(trim(generated_body)) > 0))"
            )
        elif "," in st:
            parts = [p.strip() for p in st.split(",") if p.strip() in VALID_STAGES]
            if not parts:
                raise HTTPException(status_code=400, detail=f"Invalid stage filter: {stage}")
            where_clauses.append("COALESCE(stage, 'new') = ANY(%s)")
            params.append(parts)
        else:
            if st not in VALID_STAGES:
                raise HTTPException(status_code=400, detail=f"Invalid stage '{stage}'. Valid: {sorted(VALID_STAGES)}")
            where_clauses.append("COALESCE(stage, 'new') = %s")
            params.append(st)

    if source and source.lower() != "all":
        where_clauses.append("source = %s")
        params.append(source.lower().strip())

    if route and route.lower() != "all":
        where_clauses.append("route = %s")
        params.append(route.lower().strip())

    if experience_only:
        where_clauses.append("(rejection_reason = 'Experience Requirement Mismatch' OR rejection_reason ILIKE %s)")
        params.append("%experience%")
    elif reason and reason.lower() != "all":
        where_clauses.append("rejection_reason ILIKE %s")
        params.append(f"%{reason}%")

    if location and location.lower() != "all":
        where_clauses.append("location ILIKE %s")
        params.append(f"%{location}%")

    if from_date and to_date:
        where_clauses.append("created_at >= %s::date AND created_at < (%s::date + interval '1 day')")
        params.extend([from_date, to_date])
    elif date_filter:
        df = date_filter.lower().strip()
        if df == "today":
            where_clauses.append("created_at >= CURRENT_DATE")
        elif df in ("7d", "week"):
            where_clauses.append("created_at >= NOW() - interval '7 days'")
        elif df in ("30d", "month"):
            where_clauses.append("created_at >= NOW() - interval '30 days'")

    if min_exp is not None and max_exp is not None:
        where_clauses.append(
            "((min_experience >= %s AND min_experience <= %s) "
            "OR (max_experience >= %s AND max_experience <= %s) "
            "OR (min_experience <= %s AND max_experience >= %s))"
        )
        params.extend([min_exp, max_exp, min_exp, max_exp, min_exp, max_exp])
    elif max_exp is not None:
        where_clauses.append("(is_fresher = TRUE OR (min_experience IS NOT NULL AND min_experience <= %s))")
        params.append(max_exp)

    if has_email is True:
        where_clauses.append("cardinality(contact_emails) > 0")
    elif has_email is False:
        where_clauses.append("cardinality(contact_emails) = 0")

    if search and search.strip():
        pat = f"%{search.strip()}%"
        where_clauses.append(
            "(author_name ILIKE %s OR author_headline ILIKE %s OR full_text ILIKE %s "
            "OR location ILIKE %s OR array_to_string(contact_emails, ',') ILIKE %s)"
        )
        params.extend([pat, pat, pat, pat, pat])

    where_sql = f"WHERE {' AND '.join(where_clauses)}" if where_clauses else ""
    sort_map = {
        "created_asc": "created_at ASC",
        "sent_desc": "sent_at DESC NULLS LAST, updated_at DESC",
        "updated_desc": "updated_at DESC",
    }
    order_clause = sort_map.get(order_by or "", "created_at DESC")

    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(f"SELECT count(*) AS cnt FROM posts {where_sql};", tuple(params))
            total = int(cur.fetchone()["cnt"])

            cur.execute(
                f"SELECT {JOB_SELECT_COLUMNS} FROM posts {where_sql} ORDER BY {order_clause} LIMIT %s OFFSET %s;",
                tuple(params + [limit, offset]),
            )
            items = [_hydrate_job_metadata(dict(r)) for r in cur.fetchall()]

    return {"items": items, "posts": items, "total": total, "limit": limit, "offset": offset}


@router.get("/locations")
def list_locations():
    """Return distinct job locations for UI filter dropdowns."""
    return {"locations": get_distinct_locations()}


@router.get("/reasons")
def list_reasons():
    """Return distinct dismissal/rejection reasons and counts."""
    return {
        "reasons": get_distinct_rejection_reasons(),
        "counts": get_rejection_reasons_with_counts(),
    }


@router.get("/scrapers")
def list_scrapers():
    """Return registered crawler sources."""
    return get_registered_scrapers()


@router.post("/manual")
def create_manual_job(payload: ManualJobPayload):
    """Ingest a manual job description with automatic screening & stage persistence."""
    full_text = (payload.full_text or payload.content or payload.description or "").strip()
    if not full_text:
        raise HTTPException(status_code=400, detail="Job description text is required.")

    author_name = (payload.author_name or payload.company or "Manual Entry").strip()
    author_headline = (payload.author_headline or payload.title or "Software Engineer").strip()
    emails = list(payload.contact_emails or [])
    if payload.email and payload.email.strip() and payload.email.strip() not in emails:
        emails.append(payload.email.strip())
    for em in extract_emails(full_text):
        if em not in emails:
            emails.append(em)

    phones = extract_phone_numbers(full_text)
    exp = extract_experience(full_text)
    raw_url = (payload.post_url or "").strip()
    if raw_url:
        canon, platform, plat_job_id = canonicalize_url(raw_url)
        post_url = canon or raw_url
    else:
        platform, plat_job_id = "manual", None
        post_url = f"manual://{uuid.uuid4().hex[:12]}"

    job_id = hashlib.sha256(post_url.encode()).hexdigest()[:32]
    src = (payload.source or "manual").strip().lower()
    route = (payload.route or ("email" if emails else "portal")).strip().lower()
    initial_stage = "new"

    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO posts (
                    id, post_url, author_name, author_headline, full_text,
                    contact_emails, contact_phones, min_experience, max_experience,
                    raw_experience, seniority_level, is_fresher, location,
                    platform_job_id, source, route, stage, status, category,
                    created_at, updated_at
                ) VALUES (
                    %s, %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s,
                    %s, %s, %s, %s, %s, %s,
                    CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
                )
                ON CONFLICT (post_url) DO UPDATE SET
                    full_text = EXCLUDED.full_text,
                    updated_at = CURRENT_TIMESTAMP
                RETURNING id;
                """,
                (
                    job_id, post_url, author_name, author_headline, full_text,
                    emails, phones, exp.get("min_years"), exp.get("max_years"),
                    exp.get("raw_text"), exp.get("seniority_level", "Unspecified"),
                    bool(exp.get("is_fresher", False)), payload.location,
                    plat_job_id, src, route, initial_stage, STAGE_TO_STATUS[initial_stage],
                    "EMAIL_OUTREACH" if route == "email" else "DRAFT_PORTAL",
                ),
            )
            saved_id = cur.fetchone()[0]
        conn.commit()

    return {"success": True, "id": saved_id, "job": _get_job_stage_row(saved_id)}


@router.post("/stage")
def update_jobs_stage(payload: JobsStagePayload):
    """Unified single & batch stage transition endpoint."""
    if not payload.ids:
        raise HTTPException(status_code=400, detail="No job IDs provided.")
    st = (payload.stage or "").strip().lower()
    if st not in VALID_STAGES:
        raise HTTPException(status_code=400, detail=f"Invalid stage '{payload.stage}'. Allowed: {sorted(VALID_STAGES)}")

    reason = payload.reason
    if reason is None and st in ("new", "applied"):
        reason = ""
    extra = {"route": payload.route} if payload.route else None
    count = set_stage(
        post_ids=payload.ids,
        stage=st,
        rejection_reason=reason,
        extra_updates=extra,
        db_url=DEFAULT_DB_URL,
    )
    if payload.add_to_dismissed_roles and st == "dismissed":
        _blacklist_titles_for_ids(payload.ids, reason)
    return {"success": True, "count": count, "stage": st}


@router.post("/revert")
def revert_jobs(payload: JobsIdsPayload):
    """Restore jobs back to their previous active stage (`drafted` if draft exists, else `new`/discovered)."""
    if not payload.ids:
        raise HTTPException(status_code=400, detail="No job IDs provided.")
    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(
                "SELECT id, route, generated_body FROM posts WHERE id = ANY(%s);",
                (list(payload.ids),),
            )
            rows = cur.fetchall()
    draft_ids = [
        r["id"] for r in rows
        if (r.get("generated_body") or "").strip() and (r.get("route") or "email") == "email"
    ]
    new_ids = [r["id"] for r in rows if r["id"] not in set(draft_ids)]

    clear_fields = {"sent_at": None, "approved_at": None}
    updated = 0
    if draft_ids:
        updated += set_stage(
            draft_ids, stage="drafted", rejection_reason=None,
            is_potential_spam=False, potential_spam_reason=None,
            extra_updates=clear_fields, db_url=DEFAULT_DB_URL,
        )
    if new_ids:
        updated += set_stage(
            new_ids, stage="new", rejection_reason=None,
            is_potential_spam=False, potential_spam_reason=None,
            extra_updates=clear_fields, db_url=DEFAULT_DB_URL,
        )
    return {"success": True, "count": updated, "reverted_to_drafted": len(draft_ids), "reverted_to_new": len(new_ids)}


@router.post("/dismiss")
def dismiss_jobs(payload: JobsDismissPayload):
    """Unified single & batch dismiss endpoint with optional role blacklisting."""
    if not payload.ids:
        raise HTTPException(status_code=400, detail="No job IDs provided.")
    count = set_stage(
        post_ids=payload.ids,
        stage="dismissed",
        rejection_reason=payload.reason,
        db_url=DEFAULT_DB_URL,
    )
    should_blacklist = bool(payload.add_to_dismissed_roles or payload.blacklist_role)
    if should_blacklist:
        _blacklist_titles_for_ids(payload.ids, payload.reason)
    return {"success": True, "count": count, "blacklisted": should_blacklist}


@router.post("/spam")
def mark_jobs_spam(payload: JobsSpamPayload):
    """Unified single & batch spam marking (`stage='dismissed'`, scam flags set)."""
    if not payload.ids:
        raise HTTPException(status_code=400, detail="No job IDs provided.")
    reason = (payload.reason or "Scam").strip()
    is_potential = "potential" in reason.lower()
    count = set_stage(
        post_ids=payload.ids,
        stage="dismissed",
        rejection_reason=reason,
        is_potential_spam=is_potential,
        potential_spam_reason=reason if is_potential else None,
        db_url=DEFAULT_DB_URL,
    )
    return {"success": True, "count": count, "reason": reason}


@router.post("/crawl")
def trigger_crawl(payload: CrawlPayload):
    """Unified single & batch crawler dispatch across all registered sources."""
    src = _normalize_source_id(payload.source)
    items = payload.items or [
        CrawlItemPayload(
            query=payload.query or payload.search_query,
            location=payload.location,
            time_filter=payload.time_filter,
            cycles=payload.cycles,
            max_jobs=payload.max_jobs or payload.limit,
            pacing=payload.pacing,
        )
    ]

    queued_tasks = []
    for item in items:
        q = item.query or item.search_query or payload.query or payload.search_query
        loc = item.location if item.location is not None else payload.location
        tf = item.time_filter or payload.time_filter or "24h"
        cyc = item.cycles if item.cycles is not None else payload.cycles
        mj = item.max_jobs or item.limit or payload.max_jobs or payload.limit
        pac = item.pacing or payload.pacing
        full_name, short_name, snippet = _crawl_labels(src, q, loc, tf)

        if src == "infopark":
            runner_name, task_params = "run_infopark_scraper", {}
        elif src == "linkedin_posts":
            runner_name, task_params = "run_linkedin_scraper", {
                "query": q, "location": loc, "time_filter": tf, "cycles": cyc,
            }
        elif src == "linkedin_jobs":
            runner_name, task_params = "run_linkedin_easy_apply_scraper", {
                "query": q, "location": loc or "India", "time_filter": tf,
                "cycles": cyc, "pacing": pac, "max_jobs": mj,
            }
        elif src == "indeed":
            runner_name, task_params = "run_indeed_apply_scraper", {
                "query": q, "location": loc or "India", "time_filter": tf,
                "cycles": cyc, "pacing": pac, "max_jobs": mj,
            }
        else:
            runner_name, task_params = "run_scraper_by_source", {
                "source_id": src, "query": q, "location": loc,
                "time_filter": tf, "cycles": cyc, "max_jobs": mj,
            }

        res = task_manager.enqueue_task(
            task_type="crawler",
            task_name=full_name,
            parameters=task_params,
            runner=runner_name,
            short_name=short_name,
            snippet=snippet,
            metadata={
                "source": src,
                "query": q,
                "location": loc,
                "time_filter": tf,
                "cycles": cyc,
                "max_jobs": mj,
                "pacing": pac,
            },
        )
        queued_tasks.append(res)

    return {"success": True, "source": src, "count": len(queued_tasks), "tasks": queued_tasks, **queued_tasks[0]}


@router.get("/{job_id}")
def get_job(job_id: str):
    """Fetch a single job by ID."""
    row = _get_job_stage_row(job_id)
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")
    return row


@router.put("/{job_id}")
def update_job(job_id: str, payload: JobUpdatePayload):
    """Update draft email content or editable job fields."""
    row = _get_job_stage_row(job_id)
    if not row:
        raise HTTPException(status_code=404, detail="Job not found")

    updates: Dict[str, Any] = {}
    subj = payload.generated_subject if payload.generated_subject is not None else payload.subject
    body = payload.generated_body if payload.generated_body is not None else payload.body
    if subj is not None:
        updates["generated_subject"] = subj
    if body is not None:
        updates["generated_body"] = body
    if payload.contact_emails is not None:
        updates["contact_emails"] = payload.contact_emails
    if payload.location is not None:
        updates["location"] = payload.location
    if payload.author_headline is not None:
        updates["author_headline"] = payload.author_headline
    if payload.author_name is not None:
        updates["author_name"] = payload.author_name

    if updates:
        cols = [f"{k} = %s" for k in updates] + ["updated_at = CURRENT_TIMESTAMP"]
        vals = list(updates.values()) + [job_id]
        with get_connection(DEFAULT_DB_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(f"UPDATE posts SET {', '.join(cols)} WHERE id = %s;", tuple(vals))
            conn.commit()
    return {"success": True, "job": _get_job_stage_row(job_id)}
