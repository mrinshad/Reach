"""
FastAPI router for sequential FIFO task queue management and automation job triggers.
"""

import uuid
from datetime import datetime
from typing import Optional, List, Dict, Any
from fastapi import APIRouter, HTTPException, Query

from src.db import (
    get_connection,
    upsert_post,
    get_post_by_id,
    get_posts_by_ids,
    get_recently_sent_recipients,
    SEND_COOLDOWN_DAYS,
    get_activity_logs,
    get_activity_log_by_id,
    clear_activity_logs,
    delete_activity_log,
    delete_activity_logs_batch,
    reset_activity_log_for_retry,
    get_activity_log_counts,
)
from src.services.automation_tasks import (
    task_manager,
    run_chatgpt_batch,
    run_open_gmail_draft,
    run_send_single_draft,
    run_send_batch_drafts,
    run_infopark_scraper,
    run_linkedin_scraper,
    run_linkedin_easy_apply_scraper,
    run_single_easy_apply,
    run_batch_easy_apply,
    get_registered_scrapers,
    run_scraper_by_source,
    run_interactive_login,
)
from .models import (
    GenerateBatchPayload,
    SendBatchPayload,
    DirectOutreachPayload,
    ScrapePayload,
    EasyApplyBatchScrapePayload,
    EasyApplyBatchApplyPayload,
    LinkedInBatchScrapePayload,
    BatchScrapePayload,
    ReexecuteBatchPayload,
    DeleteBatchActivityLogsPayload,
    ConcurrencyModePayload,
    SaveQuestionAnswersPayload,
    DeleteQuestionsPayload,
    CreateQuestionPayload,
    DEFAULT_OPPORTUNITY_SUBJECT,
    DEFAULT_OPPORTUNITY_BODY,
)

router = APIRouter(prefix="/api", tags=["Tasks & Automation"])


def check_send_cooldown(post_ids):
    """
    Check which of the given posts target a recipient email that was already
    emailed within the cooldown window. Returns (blocked, allowed) lists where
    each blocked entry carries the remaining wait time.
    """
    posts = get_posts_by_ids(post_ids)
    primary_emails = []
    for post in posts:
        emails = post.get("contact_emails") or []
        if emails:
            primary_emails.append(emails[0])

    recent = get_recently_sent_recipients(primary_emails, cooldown_days=SEND_COOLDOWN_DAYS)

    blocked = []
    allowed = []
    for post in posts:
        emails = post.get("contact_emails") or []
        recipient = (emails[0].strip().lower() if emails else "")
        hit = recent.get(recipient) if recipient else None
        if hit:
            blocked.append({
                "post_id": post["id"],
                "author_name": post.get("author_name", "Recruiter"),
                "email": recipient,
                "last_sent_at": hit["last_sent_at"],
                "wait_seconds": hit["wait_seconds"],
            })
        else:
            allowed.append(post["id"])
    return blocked, allowed


def format_wait_time(wait_seconds: int) -> str:
    """Human-readable remaining cooldown, e.g. '2 days 5 hours' or '4 hours 12 minutes'."""
    days = wait_seconds // 86400
    hours = (wait_seconds % 86400) // 3600
    minutes = (wait_seconds % 3600) // 60
    parts = []
    if days:
        parts.append(f"{days} day{'s' if days != 1 else ''}")
    if hours:
        parts.append(f"{hours} hour{'s' if hours != 1 else ''}")
    if not parts and minutes:
        parts.append(f"{minutes} minute{'s' if minutes != 1 else ''}")
    if not parts:
        parts.append("less than a minute")
    return " ".join(parts[:2])


def build_crawler_labels(source: str, query: Optional[str] = None, location: Optional[str] = None, time_filter: Optional[str] = None):
    """Generate clean full_name, short_name, and descriptive snippet for crawler tasks."""
    s_lower = (source or "").lower()
    if s_lower in ("linkedin_jobs", "easy_apply"):
        src_title = "LinkedIn Easy Apply"
        short_name = "Easy Apply Crawler"
    elif s_lower in ("indeed_jobs", "indeed", "indeed_apply"):
        src_title = "Indeed Apply"
        short_name = "Indeed Apply Crawler"
    elif s_lower == "linkedin":
        src_title = "LinkedIn"
        short_name = "LinkedIn Scraper"
    else:
        src_title = (source or "Web").capitalize()
        short_name = f"{src_title} Scraper"

    snippet_parts = []
    if query and query.strip():
        clean_q = query.strip().strip("'\"")
        if len(clean_q) > 22:
            clean_q = clean_q[:20] + "..."
        snippet_parts.append(f'"{clean_q}"')
    if location and location.strip():
        clean_loc = location.strip().split(",")[0].strip()
        snippet_parts.append(clean_loc)
    if time_filter and time_filter.lower() not in ("24h", "today"):
        snippet_parts.append(f"[{time_filter}]")
    snippet = " • ".join(snippet_parts) if snippet_parts else "Default Search"
    full_name = f"{short_name} ({snippet})"
    return full_name, short_name, snippet


@router.post("/generate-email/{post_id}")
def api_generate_email(post_id: str, force: bool = False):
    """Enqueue ChatGPT generation for a single post with optional force override."""
    post = get_post_by_id(post_id)
    author = (post.get("author_name") if post else None) or f"Post #{post_id[:8]}"
    res = task_manager.enqueue_task(
        task_type="chatgpt",
        task_name=f"Generate Email — {author}",
        short_name="ChatGPT Email",
        snippet=author,
        runner_func=run_chatgpt_batch,
        args=([post_id], force),
        metadata={"post_id": post_id, "count": 1, "force": force, "author": author},
    )
    msg = f"Queued for email generation (Position #{res['position']})" if res["queued"] else f"ChatGPT email generation started for {author}."
    return {"success": True, "message": msg, **res}


@router.post("/generate-batch")
def api_generate_batch(payload: GenerateBatchPayload):
    """Enqueue ChatGPT generation for selected posts in headed Firefox."""
    if not payload.post_ids:
        raise HTTPException(status_code=400, detail="No post IDs provided.")

    count = len(payload.post_ids)
    res = task_manager.enqueue_task(
        task_type="chatgpt",
        task_name=f"Batch Email Generation ({count} posts)",
        short_name="Batch Email Gen",
        snippet=f"{count} posts",
        runner_func=run_chatgpt_batch,
        args=(payload.post_ids, payload.force),
        metadata={"count": count, "post_ids": payload.post_ids, "force": payload.force},
    )
    msg = f"Queued batch generation of {count} posts (Position #{res['position']})" if res["queued"] else f"Started email generation for {count} posts."
    return {"success": True, "message": msg, **res}


@router.post("/open-gmail/{post_id}")
def api_open_gmail(post_id: str):
    """Enqueue Gmail draft creation in headed Firefox with resume attached."""
    post = get_post_by_id(post_id)
    author = (post.get("author_name") if post else None) or f"Post #{post_id[:8]}"
    res = task_manager.enqueue_task(
        task_type="gmail_draft",
        task_name=f"Gmail Draft — {author}",
        short_name="Gmail Draft",
        snippet=author,
        runner_func=run_open_gmail_draft,
        args=(post_id,),
        metadata={"post_id": post_id, "author": author},
    )
    msg = f"Queued Gmail draft opening (Position #{res['position']})" if res["queued"] else "Opening Gmail compose in headed Firefox..."
    return {"success": True, "message": msg, **res}


@router.post("/send-direct/{post_id}")
def api_send_direct(post_id: str):
    """Enqueue direct email sending in Gmail without manual interaction."""
    blocked, _ = check_send_cooldown([post_id])
    if blocked:
        b = blocked[0]
        wait = format_wait_time(b["wait_seconds"])
        raise HTTPException(
            status_code=409,
            detail=(
                f"An application email was already sent to {b['email']} "
                f"within the last {SEND_COOLDOWN_DAYS} days. "
                f"Please wait {wait} before sending again."
            ),
        )

    post = get_post_by_id(post_id)
    author = (post.get("author_name") if post else None) or "Recruiter"
    res = task_manager.enqueue_task(
        task_type="gmail_send",
        task_name=f"Send Email — {author}",
        short_name="Send Email",
        snippet=author,
        runner_func=run_send_single_draft,
        args=(post_id,),
        metadata={"post_id": post_id, "author": author},
    )
    msg = f"Queued email direct sending (Position #{res['position']})" if res["queued"] else f"Directly sending application email to {author} via Gmail..."
    return {"success": True, "message": msg, **res}


@router.post("/send-batch")
def api_send_batch(payload: SendBatchPayload):
    """Enqueue multi-draft batch email sending in Gmail directly."""
    if not payload.post_ids:
        raise HTTPException(status_code=400, detail="No post IDs provided for batch sending.")

    blocked, allowed = check_send_cooldown(payload.post_ids)
    if blocked and not allowed:
        details = "; ".join(
            f"{b['email']} (wait {format_wait_time(b['wait_seconds'])})" for b in blocked
        )
        raise HTTPException(
            status_code=409,
            detail=(
                f"All selected recipients were emailed within the last "
                f"{SEND_COOLDOWN_DAYS} days: {details}."
            ),
        )

    count = len(allowed)
    res = task_manager.enqueue_task(
        task_type="gmail_send_batch",
        task_name=f"Batch Email Sending ({count} applications)",
        short_name="Batch Send",
        snippet=f"{count} applications",
        runner_func=run_send_batch_drafts,
        args=(allowed,),
        metadata={"count": count, "post_ids": allowed, "skipped_cooldown": [b["post_id"] for b in blocked]},
    )
    msg = f"Queued batch sending for {count} applications (Position #{res['position']})" if res["queued"] else f"Started direct sending for {count} applications."
    if blocked:
        msg += f" Skipped {len(blocked)} recently-emailed recipient(s)."
    return {
        "success": True,
        "message": msg,
        "skipped_cooldown": blocked,
        **res,
    }


@router.post("/send-preflight")
def api_send_preflight(payload: SendBatchPayload):
    """
    Check which posts target recipients already emailed within the cooldown
    window. Lets the UI warn the user before queueing any browser automation.
    """
    if not payload.post_ids:
        return {"success": True, "cooldown_days": SEND_COOLDOWN_DAYS, "blocked": [], "allowed": []}
    blocked, allowed = check_send_cooldown(payload.post_ids)
    return {
        "success": True,
        "cooldown_days": SEND_COOLDOWN_DAYS,
        "blocked": blocked,
        "allowed": allowed,
    }


@router.post("/direct-outreach")
def api_direct_outreach(payload: DirectOutreachPayload):
    """
    Direct opportunity cold outreach.
    Persists a record in PostgreSQL and enqueues Gmail automated sending or draft review.
    """
    recipient = (payload.recipient_email or "").strip()
    if not recipient or "@" not in recipient:
        raise HTTPException(status_code=400, detail="A valid recipient email address is required.")

    company = (payload.company_name or "").strip()
    author_name = company if company else recipient
    subject = (payload.subject or "").strip() or DEFAULT_OPPORTUNITY_SUBJECT
    body = (payload.body or "").strip() or DEFAULT_OPPORTUNITY_BODY
    location = (payload.location or "").strip() or None
    mode = (payload.mode or "send").strip().lower()

    unique_token = uuid.uuid4().hex[:12]
    post_url = f"direct://{unique_token}"

    post_data = {
        "author_name": author_name,
        "author_headline": "Direct Opportunity Outreach",
        "author_profile": "",
        "posted_date_raw": datetime.now().strftime("%d-%m-%Y"),
        "full_text": f"Direct opportunity outreach to {author_name} ({recipient}).\n\nSubject: {subject}\n\n{body}",
        "contact_emails": [recipient],
        "external_links": [],
        "min_experience": 3.0,
        "max_experience": None,
        "raw_experience": "3+ years",
        "seniority_level": "Mid",
        "is_fresher": False,
        "category": "EMAIL_OUTREACH",
        "status": "EMAIL_GENERATED",
        "generated_subject": subject,
        "generated_body": body,
        "post_url": post_url,
        "location": location,
    }

    try:
        post_id, _ = upsert_post(post_data)

        if mode == "draft":
            res = task_manager.enqueue_task(
                task_type="gmail_draft",
                task_name=f"Direct Opportunity Draft ({recipient})",
                short_name="Direct Draft",
                snippet=recipient,
                runner_func=run_open_gmail_draft,
                args=(post_id,),
                metadata={"post_id": post_id, "recipient": recipient},
            )
            msg = f"Queued Gmail draft for {recipient} (Position #{res['position']})" if res["queued"] else f"Opening Gmail draft for {recipient} in headed Firefox..."
            return {"success": True, "post_id": post_id, "message": msg, **res}
        else:
            res = task_manager.enqueue_task(
                task_type="gmail_send",
                task_name=f"Direct Opportunity Send ({recipient})",
                short_name="Direct Send",
                snippet=recipient,
                runner_func=run_send_single_draft,
                args=(post_id,),
                metadata={"post_id": post_id, "recipient": recipient},
            )
            msg = f"Queued email sending to {recipient} (Position #{res['position']})" if res["queued"] else f"Sending opportunity email to {recipient} directly via Gmail..."
            return {"success": True, "post_id": post_id, "message": msg, **res}
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.post("/scrape/infopark")
def api_trigger_scrape_infopark():
    """Enqueue the Infopark jobs scraper."""
    res = task_manager.enqueue_task(
        task_type="crawler",
        task_name="Infopark Jobs Scraper",
        short_name="Infopark Scraper",
        snippet="Kochi Openings",
        runner_func=run_infopark_scraper,
        metadata={"source": "infopark"},
    )
    msg = f"Queued Infopark scraper (Position #{res['position']})" if res["queued"] else "Infopark jobs scraper started."
    return {"success": True, "message": msg, **res}


@router.post("/scrape/linkedin")
def api_trigger_scrape_linkedin(payload: Optional[ScrapePayload] = None):
    """Enqueue the LinkedIn scraper in headed Firefox with optional location, query, and time_filter."""
    query = payload.search_query if payload else None
    loc = payload.location if payload else None
    time_filter = (payload.time_filter or "24h") if payload else "24h"
    cycles = payload.cycles if payload else None

    full_name, short_name, snippet = build_crawler_labels("linkedin", query=query, location=loc, time_filter=time_filter)
    res = task_manager.enqueue_task(
        task_type="crawler",
        task_name=full_name,
        short_name=short_name,
        snippet=snippet,
        runner_func=run_linkedin_scraper,
        args=(query, loc, time_filter, cycles),
        metadata={"source": "linkedin", "query": query, "location": loc, "time_filter": time_filter, "cycles": cycles},
    )
    msg = f"Queued {short_name} ({snippet}) (Position #{res['position']})" if res["queued"] else f"{short_name} started in headed Firefox."
    return {"success": True, "message": msg, **res}


@router.post("/scrape/linkedin/batch")
def api_trigger_scrape_linkedin_batch(payload: LinkedInBatchScrapePayload):
    """Enqueue multiple LinkedIn hiring post crawler tasks sequentially for a list of keywords."""
    keywords = [k.strip() for k in payload.keywords if k and k.strip()]
    if not keywords:
        raise HTTPException(status_code=400, detail="No valid keywords provided for bulk search.")

    queued = []
    loc = (payload.location or "").strip() or None
    time_filter = payload.time_filter or "24h"

    cycles = payload.cycles
    for kw in keywords:
        full_name, short_name, snippet = build_crawler_labels("linkedin", query=kw, location=loc, time_filter=time_filter)
        res = task_manager.enqueue_task(
            task_type="crawler",
            task_name=full_name,
            short_name=short_name,
            snippet=snippet,
            runner_func=run_linkedin_scraper,
            args=(kw, loc, time_filter, cycles),
            metadata={"source": "linkedin", "query": kw, "location": loc, "time_filter": time_filter, "cycles": cycles},
        )
        queued.append({"keyword": kw, **res})

    first_pos = queued[0]["position"] if queued else 1
    return {
        "success": True,
        "message": f"Queued {len(queued)} LinkedIn searches in FIFO queue (starting at Position #{first_pos}).",
        "count": len(queued),
        "tasks": queued,
    }


@router.post("/scrape/batch")
def api_trigger_scrape_batch(payload: BatchScrapePayload):
    """Enqueue multiple crawler tasks sequentially for a list of keywords based on source."""
    keywords = [k.strip() for k in payload.keywords if k and k.strip()]
    if not keywords:
        raise HTTPException(status_code=400, detail="No valid keywords provided for bulk search.")

    source = (payload.source or "linkedin").lower().strip()
    loc = (payload.location or "").strip() or None
    time_filter = payload.time_filter or "24h"
    queued = []

    if source in ("linkedin_jobs", "easy_apply"):
        from src.services.automation_tasks import run_linkedin_easy_apply_scraper
        runner = run_linkedin_easy_apply_scraper
        source_key = "linkedin_jobs"
        task_args_builder = lambda k: (k, loc, time_filter, payload.cycles, payload.pacing)
        task_meta_builder = lambda k: {"source": source_key, "query": k, "location": loc, "time_filter": time_filter, "cycles": payload.cycles, "pacing": payload.pacing}
    else:
        runner = run_linkedin_scraper
        source_key = "linkedin"
        task_args_builder = lambda k: (k, loc, time_filter, payload.cycles)
        task_meta_builder = lambda k: {"source": source_key, "query": k, "location": loc, "time_filter": time_filter, "cycles": payload.cycles}

    for kw in keywords:
        full_name, short_name, snippet = build_crawler_labels(source_key, query=kw, location=loc, time_filter=time_filter)
        res = task_manager.enqueue_task(
            task_type="crawler",
            task_name=full_name,
            short_name=short_name,
            snippet=snippet,
            runner_func=runner,
            args=task_args_builder(kw),
            metadata=task_meta_builder(kw),
        )
        queued.append({"keyword": kw, **res})

    first_pos = queued[0]["position"] if queued else 1
    return {
        "success": True,
        "message": f"Queued {len(queued)} {source_key} searches in FIFO queue (starting at Position #{first_pos}).",
        "count": len(queued),
        "tasks": queued,
    }


@router.post("/scrape/easy-apply")
def api_trigger_scrape_easy_apply(payload: Optional[ScrapePayload] = None):
    """Enqueue the LinkedIn Job Portal & Easy Apply crawler in persistent Firefox."""
    from src.services.automation_tasks import run_linkedin_easy_apply_scraper
    query = payload.search_query if payload else None
    loc = payload.location if payload else None
    time_filter = (payload.time_filter or "24h") if payload else "24h"
    cycles = payload.cycles if payload else None
    pacing = payload.pacing if payload else None
    max_jobs = (payload.max_jobs or payload.limit) if payload else None
    if cycles and cycles > 0 and (not max_jobs or max_jobs <= 25):
        max_jobs = max(max_jobs or 25, cycles * 5)

    full_name, short_name, snippet = build_crawler_labels("linkedin_jobs", query=query, location=loc, time_filter=time_filter)
    res = task_manager.enqueue_task(
        task_type="crawler",
        task_name=full_name,
        short_name=short_name,
        snippet=snippet,
        runner_func=run_linkedin_easy_apply_scraper,
        args=(query, loc, time_filter, cycles, pacing, max_jobs),
        metadata={"source": "linkedin_jobs", "query": query, "location": loc, "time_filter": time_filter, "cycles": cycles, "pacing": pacing, "max_jobs": max_jobs},
    )
    msg = f"Queued {short_name} ({snippet}) (Position #{res['position']})" if res["queued"] else f"{short_name} started."
    return {"success": True, "message": msg, **res}


@router.post("/scrape/easy-apply/batch")
def api_trigger_scrape_easy_apply_batch(payload: EasyApplyBatchScrapePayload):
    """Enqueue multiple LinkedIn Easy Apply crawler tasks sequentially for a list of keywords."""
    from src.services.automation_tasks import run_linkedin_easy_apply_scraper
    keywords = [k.strip() for k in payload.keywords if k and k.strip()]
    if not keywords:
        raise HTTPException(status_code=400, detail="No valid keywords provided for bulk search.")

    queued = []
    loc = payload.location or "India"
    time_filter = payload.time_filter or "24h"
    cycles = payload.cycles
    pacing = payload.pacing
    max_jobs = payload.max_jobs
    if cycles and cycles > 0 and (not max_jobs or max_jobs <= 25):
        max_jobs = max(max_jobs or 25, cycles * 5)

    for kw in keywords:
        full_name, short_name, snippet = build_crawler_labels("linkedin_jobs", query=kw, location=loc, time_filter=time_filter)
        res = task_manager.enqueue_task(
            task_type="crawler",
            task_name=full_name,
            short_name=short_name,
            snippet=snippet,
            runner_func=run_linkedin_easy_apply_scraper,
            args=(kw, loc, time_filter, cycles, pacing, max_jobs),
            metadata={"source": "linkedin_jobs", "query": kw, "location": loc, "time_filter": time_filter, "cycles": cycles, "pacing": pacing, "max_jobs": max_jobs},
        )
        queued.append({"keyword": kw, **res})

    first_pos = queued[0]["position"] if queued else 1
    return {
        "success": True,
        "message": f"Queued {len(queued)} Easy Apply searches in FIFO queue (starting at Position #{first_pos}).",
        "count": len(queued),
        "tasks": queued,
    }


@router.post("/easy-apply/batch")
def api_trigger_batch_easy_apply(payload: EasyApplyBatchApplyPayload):
    """
    Enqueue sequential batch Easy Apply submissions for either:
    1. A specified list of post IDs (selected from the UI).
    2. All posts currently in REQUIRES_QUESTIONNAIRE status (rerun screened applications).
    """
    from src.services.question_bank_service import get_rate_limit_safeguard_status
    safeguard = get_rate_limit_safeguard_status()
    if safeguard.get("is_paused"):
        raise HTTPException(
            status_code=429,
            detail=safeguard.get("safeguard_reason") or "Easy Apply is currently paused due to LinkedIn rate limit safeguard."
        )

    target_ids: List[str] = []

    if payload.all_ready:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id FROM posts
                    WHERE category = 'EASY_APPLY' AND status IN ('DISCOVERED', 'READY')
                    ORDER BY created_at DESC;
                """)
                target_ids = [r[0] for r in cur.fetchall()]
        if not target_ids:
            raise HTTPException(
                status_code=400,
                detail="No ready-to-apply jobs found in DISCOVERED/READY status."
            )
    elif payload.all_screened:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id FROM posts
                    WHERE category = 'EASY_APPLY' AND status = 'REQUIRES_QUESTIONNAIRE'
                    ORDER BY created_at DESC;
                """)
                target_ids = [r[0] for r in cur.fetchall()]
        if not target_ids:
            raise HTTPException(
                status_code=400,
                detail="No screened applications found in REQUIRES_QUESTIONNAIRE status."
            )
    elif payload.post_ids:
        target_ids = [p.strip() for p in payload.post_ids if p and p.strip()]
        if not target_ids:
            raise HTTPException(
                status_code=400,
                detail="No valid post IDs provided for batch Easy Apply."
            )
    else:
        raise HTTPException(
            status_code=400,
            detail="Must specify post_ids, all_ready=True, or all_screened=True for batch Easy Apply."
        )

    count = len(target_ids)
    pacing = payload.pacing or "safe"
    if payload.all_screened:
        task_name = f"Batch Easy Apply — Rerun Screened ({count} applications)"
        snippet = f"{count} screened jobs"
    elif payload.all_ready:
        task_name = f"Batch Easy Apply — All Ready Jobs ({count} applications)"
        snippet = f"{count} ready jobs"
    else:
        task_name = f"Batch Easy Apply ({count} applications)"
        snippet = f"{count} jobs"

    res = task_manager.enqueue_task(
        task_type="easy_apply_batch",
        task_name=task_name,
        short_name="Batch Easy Apply",
        snippet=snippet,
        runner_func=run_batch_easy_apply,
        args=(target_ids, pacing),
        metadata={
            "count": count,
            "all_screened": payload.all_screened,
            "all_ready": payload.all_ready,
            "pacing": pacing,
            "post_ids": target_ids[:50],
        },
    )
    msg = (
        f"Queued batch Easy Apply for {count} jobs (Position #{res['position']})"
        if res["queued"]
        else f"Batch Easy Apply started for {count} jobs."
    )
    return {
        "success": True,
        "message": msg,
        "count": count,
        "all_screened": payload.all_screened,
        "all_ready": payload.all_ready,
        **res,
    }


@router.post("/easy-apply/{post_id}")
def api_trigger_single_easy_apply(post_id: str):
    """Enqueue Easy Apply submission for a specific job post."""
    from src.services.question_bank_service import get_rate_limit_safeguard_status
    safeguard = get_rate_limit_safeguard_status()
    if safeguard.get("is_paused"):
        raise HTTPException(
            status_code=429,
            detail=safeguard.get("safeguard_reason") or "Easy Apply is currently paused due to LinkedIn rate limit safeguard."
        )

    from src.services.automation_tasks import run_single_easy_apply
    post = get_post_by_id(post_id)
    title = (post.get("author_headline") if post else None) or f"Job #{post_id[:8]}"
    company = (post.get("author_name") if post else None) or "Company"

    res = task_manager.enqueue_task(
        task_type="easy_apply",
        task_name=f"Easy Apply — {title} @ {company}",
        short_name="Easy Apply",
        snippet=f"{company}",
        runner_func=run_single_easy_apply,
        args=(post_id,),
        metadata={"post_id": post_id, "title": title, "company": company},
    )
    msg = f"Queued Easy Apply for {title} (Position #{res['position']})" if res["queued"] else f"Easy Apply started for {title}."
    return {"success": True, "message": msg, **res}


@router.post("/scrape/indeed-apply")
def api_trigger_scrape_indeed_apply(payload: Optional[ScrapePayload] = None):
    """Enqueue the Indeed Job Portal & Indeed Apply crawler in persistent Firefox."""
    from src.services.automation_tasks import run_indeed_apply_scraper
    query = payload.search_query if payload else None
    loc = payload.location if payload else None
    time_filter = (payload.time_filter or "24h") if payload else "24h"
    cycles = payload.cycles if payload else None
    pacing = payload.pacing if payload else None
    max_jobs = (payload.max_jobs or payload.limit) if payload else None
    if cycles and cycles > 0 and (not max_jobs or max_jobs <= 25):
        max_jobs = max(max_jobs or 25, cycles * 5)

    full_name, short_name, snippet = build_crawler_labels("indeed_jobs", query=query, location=loc, time_filter=time_filter)
    res = task_manager.enqueue_task(
        task_type="crawler",
        task_name=full_name,
        short_name=short_name,
        snippet=snippet,
        runner_func=run_indeed_apply_scraper,
        args=(query, loc, time_filter, cycles, pacing, max_jobs),
        metadata={"source": "indeed_jobs", "query": query, "location": loc, "time_filter": time_filter, "cycles": cycles, "pacing": pacing, "max_jobs": max_jobs},
    )
    msg = f"Queued {short_name} ({snippet}) (Position #{res['position']})" if res["queued"] else f"{short_name} started."
    return {"success": True, "message": msg, **res}


@router.post("/scrape/indeed-apply/batch")
def api_trigger_scrape_indeed_apply_batch(payload: EasyApplyBatchScrapePayload):
    """Enqueue multiple Indeed Apply crawler tasks sequentially for a list of keywords."""
    from src.services.automation_tasks import run_indeed_apply_scraper
    keywords = [k.strip() for k in payload.keywords if k and k.strip()]
    if not keywords:
        raise HTTPException(status_code=400, detail="No valid keywords provided for bulk search.")

    queued = []
    loc = payload.location or "India"
    time_filter = payload.time_filter or "24h"
    cycles = payload.cycles
    pacing = payload.pacing
    max_jobs = payload.max_jobs
    if cycles and cycles > 0 and (not max_jobs or max_jobs <= 25):
        max_jobs = max(max_jobs or 25, cycles * 5)

    for kw in keywords:
        full_name, short_name, snippet = build_crawler_labels("indeed_jobs", query=kw, location=loc, time_filter=time_filter)
        res = task_manager.enqueue_task(
            task_type="crawler",
            task_name=full_name,
            short_name=short_name,
            snippet=snippet,
            runner_func=run_indeed_apply_scraper,
            args=(kw, loc, time_filter, cycles, pacing, max_jobs),
            metadata={"source": "indeed_jobs", "query": kw, "location": loc, "time_filter": time_filter, "cycles": cycles, "pacing": pacing, "max_jobs": max_jobs},
        )
        queued.append({"keyword": kw, **res})

    first_pos = queued[0]["position"] if queued else 1
    return {
        "success": True,
        "message": f"Queued {len(queued)} Indeed Apply searches in FIFO queue (starting at Position #{first_pos}).",
        "count": len(queued),
        "tasks": queued,
    }


@router.post("/indeed-apply/batch")
def api_trigger_batch_indeed_apply(payload: EasyApplyBatchApplyPayload):
    """
    Enqueue sequential batch Indeed Apply submissions for selected jobs or all ready jobs.
    """
    from src.services.automation_tasks import run_batch_indeed_apply
    target_ids: List[str] = []

    if payload.all_ready:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id FROM posts
                    WHERE category = 'INDEED_APPLY' AND status IN ('DISCOVERED', 'READY')
                    ORDER BY created_at DESC;
                """)
                target_ids = [r[0] for r in cur.fetchall()]
        if not target_ids:
            raise HTTPException(
                status_code=400,
                detail="No ready-to-apply jobs found in DISCOVERED/READY status on Indeed."
            )
    elif payload.all_screened:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("""
                    SELECT id FROM posts
                    WHERE category = 'INDEED_APPLY' AND status = 'REQUIRES_QUESTIONNAIRE'
                    ORDER BY created_at DESC;
                """)
                target_ids = [r[0] for r in cur.fetchall()]
        if not target_ids:
            raise HTTPException(
                status_code=400,
                detail="No screened applications found in REQUIRES_QUESTIONNAIRE status on Indeed."
            )
    elif payload.post_ids:
        target_ids = [p.strip() for p in payload.post_ids if p and p.strip()]
        if not target_ids:
            raise HTTPException(
                status_code=400,
                detail="No valid post IDs provided for batch Indeed Apply."
            )
    else:
        raise HTTPException(
            status_code=400,
            detail="Must specify post_ids, all_ready=True, or all_screened=True for batch Indeed Apply."
        )

    count = len(target_ids)
    pacing = payload.pacing or "safe"
    if payload.all_screened:
        task_name = f"Batch Indeed Apply — Rerun Screened ({count} applications)"
        snippet = f"{count} screened jobs"
    elif payload.all_ready:
        task_name = f"Batch Indeed Apply — All Ready Jobs ({count} applications)"
        snippet = f"{count} ready jobs"
    else:
        task_name = f"Batch Indeed Apply ({count} applications)"
        snippet = f"{count} jobs"

    res = task_manager.enqueue_task(
        task_type="indeed_apply_batch",
        task_name=task_name,
        short_name="Batch Indeed Apply",
        snippet=snippet,
        runner_func=run_batch_indeed_apply,
        args=(target_ids, pacing),
        metadata={
            "count": count,
            "all_screened": payload.all_screened,
            "all_ready": payload.all_ready,
            "pacing": pacing,
            "post_ids": target_ids[:50],
        },
    )
    msg = (
        f"Queued batch Indeed Apply for {count} jobs (Position #{res['position']})"
        if res["queued"]
        else f"Batch Indeed Apply started for {count} jobs."
    )
    return {
        "success": True,
        "message": msg,
        "count": count,
        "all_screened": payload.all_screened,
        "all_ready": payload.all_ready,
        **res,
    }


@router.post("/indeed-apply/{post_id}")
def api_trigger_single_indeed_apply(post_id: str):
    """Enqueue Indeed Apply submission for a specific job post."""
    from src.services.automation_tasks import run_single_indeed_apply
    post = get_post_by_id(post_id)
    title = (post.get("author_headline") if post else None) or f"Job #{post_id[:8]}"
    company = (post.get("author_name") if post else None) or "Company"

    res = task_manager.enqueue_task(
        task_type="indeed_apply",
        task_name=f"Indeed Apply — {title} @ {company}",
        short_name="Indeed Apply",
        snippet=f"{company}",
        runner_func=run_single_indeed_apply,
        args=(post_id,),
        metadata={"post_id": post_id, "title": title, "company": company},
    )
    msg = f"Queued Indeed Apply for {title} (Position #{res['position']})" if res["queued"] else f"Indeed Apply started for {title}."
    return {"success": True, "message": msg, **res}


@router.get("/easy-apply/questions")
def api_get_easy_apply_questions(
    category: Optional[str] = Query(None),
    search: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    sort_by: Optional[str] = Query(None),
    from_date: Optional[str] = Query(None, description="Start date YYYY-MM-DD"),
    to_date: Optional[str] = Query(None, description="End date YYYY-MM-DD"),
):
    """Return aggregated, deduplicated screening questions and persistent answers from Question Bank with optional date range."""
    from src.services.question_bank_service import get_aggregated_question_bank
    cat = category if isinstance(category, str) else None
    s = search if isinstance(search, str) else None
    stat = status if isinstance(status, str) else None
    sb = sort_by if isinstance(sort_by, str) else None
    fd = from_date if isinstance(from_date, str) and from_date.strip() else None
    td = to_date if isinstance(to_date, str) and to_date.strip() else None
    return get_aggregated_question_bank(category=cat, search=s, status=stat, sort_by=sb, from_date=fd, to_date=td)


@router.post("/easy-apply/questions/create")
def api_create_easy_apply_question(payload: CreateQuestionPayload):
    """Manually add or update a screening question in the Question Bank."""
    from src.services.question_bank_service import create_or_update_question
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


@router.post("/easy-apply/questions/answers")
def api_save_easy_apply_answers(payload: SaveQuestionAnswersPayload):
    """Save and update answers to screening questions in persistent settings."""
    from src.services.question_bank_service import save_stored_answers
    if not isinstance(payload.answers, dict):
        raise HTTPException(status_code=400, detail="answers must be a key-value dictionary.")
    res = save_stored_answers(payload.answers)
    return {"success": True, **res}


@router.delete("/easy-apply/questions/{key}")
def api_delete_easy_apply_question(key: str):
    """Delete a single screening question from the Question Bank."""
    from src.services.question_bank_service import delete_question
    if not key or not key.strip():
        raise HTTPException(status_code=400, detail="Question key or ID must be provided.")
    deleted = delete_question(key)
    if not deleted:
        raise HTTPException(status_code=404, detail="Question not found or already deleted.")
    return {"success": True, "message": f"Question '{key}' deleted successfully."}


@router.post("/easy-apply/questions/delete-batch")
def api_delete_easy_apply_questions_batch(payload: DeleteQuestionsPayload):
    """Delete multiple screening questions from the Question Bank in batch."""
    from src.services.question_bank_service import delete_questions_batch
    if not payload.keys:
        raise HTTPException(status_code=400, detail="No question keys or IDs provided for batch deletion.")
    count = delete_questions_batch(payload.keys)
    return {"success": True, "deleted_count": count, "message": f"Successfully deleted {count} questions."}


@router.get("/easy-apply/rate-limit-status")
def api_get_easy_apply_rate_limit_status():
    """Return current LinkedIn rate limit / fast pace safeguard pause status."""
    from src.services.question_bank_service import get_rate_limit_safeguard_status
    return get_rate_limit_safeguard_status()


@router.post("/easy-apply/rate-limit-resume")
def api_resume_easy_apply_rate_limit():
    """Clear LinkedIn safeguard pause and allow resuming Easy Apply immediately."""
    from src.services.question_bank_service import reset_rate_limit_safeguard
    return reset_rate_limit_safeguard()


@router.get("/scrapers")
def api_get_scrapers():
    """Return list of registered website scrapers for the crawler source selector."""
    return get_registered_scrapers()


@router.post("/scrape")
def api_trigger_scrape(payload: Optional[ScrapePayload] = None, source: Optional[str] = None):
    """Enqueue scraper by source using the extensible scraper registry with optional query, location, cycles, and max_jobs."""
    src = "linkedin"
    query = None
    loc = None
    time_filter = "24h"
    cycles = None
    max_jobs = None
    if payload:
        if payload.source:
            src = payload.source
        query = payload.search_query
        loc = payload.location
        if payload.time_filter:
            time_filter = payload.time_filter
        cycles = payload.cycles
        max_jobs = payload.max_jobs or payload.limit
    elif source:
        src = source

    try:
        full_name, short_name, snippet = build_crawler_labels(src, query=query, location=loc, time_filter=time_filter)
        res = task_manager.enqueue_task(
            task_type="crawler",
            task_name=full_name,
            short_name=short_name,
            snippet=snippet,
            runner_func=run_scraper_by_source,
            args=(src, query, loc, time_filter, cycles, max_jobs),
            metadata={"source": src, "query": query, "location": loc, "time_filter": time_filter, "cycles": cycles, "max_jobs": max_jobs},
        )
        msg = f"Queued {short_name} ({snippet}) (Position #{res['position']})" if res["queued"] else f"Scraper for '{src}' started."
        return {"success": True, "message": msg, **res}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))


@router.get("/tasks/status")
def api_get_task_status():
    """Poll current active or recent automation task status and real-time logs."""
    return task_manager.get_state()


@router.get("/tasks/recovery-status")
def api_get_task_recovery_status():
    """Query whether preserved tasks from a previous session are staged for recovery."""
    return task_manager.get_recovery_status()


@router.post("/tasks/recovery/resume")
def api_resume_recovery_tasks():
    """Resume preserved tasks from previous session into the live queue."""
    count = task_manager.resume_recoverable_tasks()
    return {"success": True, "resumed_count": count, "message": f"Resumed {count} task(s) into active queue."}


@router.post("/tasks/recovery/discard")
def api_discard_recovery_tasks():
    """Discard preserved tasks from previous session without running anything."""
    count = task_manager.discard_recoverable_tasks()
    return {"success": True, "discarded_count": count, "message": f"Discarded {count} preserved task(s). Zero tasks launched."}



@router.post("/tasks/clear")
def api_clear_task():
    """Reset task state to idle."""
    task_manager.clear_task()
    return {"success": True, "message": "Task state cleared."}


@router.post("/tasks/pause")
def api_pause_active_task():
    """Pause the currently executing automation task."""
    paused = task_manager.pause_active_task()
    if not paused:
        return {"success": False, "message": "No automation task is currently running to pause."}
    return {"success": True, "message": "Ongoing task has been paused."}


@router.post("/tasks/resume")
def api_resume_task(task_id: Optional[str] = None):
    """Resume a paused automation task."""
    resumed = task_manager.resume_task(task_id=task_id)
    if not resumed:
        return {"success": False, "message": "No paused automation task found to resume."}
    return {"success": True, "message": "Task has been resumed."}


@router.post("/tasks/paused/cancel/{task_id}")
def api_cancel_paused_task(task_id: str):
    """Cancel and cleanup a paused automation task."""
    cancelled = task_manager.cancel_paused_task(task_id)
    if not cancelled:
        raise HTTPException(status_code=404, detail="Paused task not found or already terminated.")
    return {"success": True, "message": f"Paused task {task_id} cancelled."}


@router.post("/tasks/cancel")
def api_cancel_active_task(task_id: Optional[str] = None):
    """Cancel the currently executing automation task (or specific task if task_id provided)."""
    stopped = task_manager.cancel_active_task(task_id=task_id)
    if not stopped:
        return {"success": False, "message": "No automation task is currently running."}
    return {"success": True, "message": "Ongoing task has been stopped."}


@router.post("/tasks/active/cancel/{task_id}")
def api_cancel_specific_active_task(task_id: str):
    """Cancel a specific currently executing automation task by ID."""
    stopped = task_manager.cancel_active_task(task_id=task_id)
    if not stopped:
        return {"success": False, "message": f"Active task {task_id} not found or already stopped."}
    return {"success": True, "message": f"Task {task_id} has been stopped."}


@router.post("/tasks/active/pause/{task_id}")
def api_pause_specific_active_task(task_id: str):
    """Pause a specific currently executing automation task by ID."""
    paused = task_manager.pause_active_task(task_id=task_id)
    if not paused:
        return {"success": False, "message": f"Active task {task_id} not found or already paused."}
    return {"success": True, "message": f"Task {task_id} has been paused."}


@router.post("/tasks/concurrency")
@router.post("/settings/concurrency")
def api_set_concurrency_mode(payload: ConcurrencyModePayload):
    """Set global task concurrency mode: 'sequential' (1), 'balanced' (2), or 'turbo' (3)."""
    res = task_manager.set_concurrency_mode(payload.mode)
    return {"success": True, "message": f"Concurrency mode updated to {res['concurrency_mode']}.", **res}


@router.post("/tasks/queue/cancel/{task_id}")
def api_cancel_queued_task(task_id: str):
    """Cancel a queued automation task before it executes."""
    ok = task_manager.cancel_queued_task(task_id)
    if not ok:
        raise HTTPException(status_code=404, detail="Queued task not found or already running.")
    return {"success": True, "message": f"Task {task_id} removed from queue."}


@router.post("/tasks/queue/clear")
def api_clear_task_queue():
    """Clear all pending tasks in the execution queue."""
    cleared = task_manager.clear_queue()
    return {"success": True, "cleared": cleared, "message": f"Cleared {cleared} task(s) from the queue."}


@router.post("/tasks/login/{service}")
def api_launch_service_login(service: str):
    """
    Launch headed Firefox persistent context for interactive login to
    LinkedIn, ChatGPT, Gmail, or All services.
    """
    valid_services = {
        "linkedin": "LinkedIn",
        "chatgpt": "ChatGPT",
        "gmail": "Gmail",
        "all": "All Services (LinkedIn, ChatGPT, Gmail)",
    }
    svc_lower = (service or "").strip().lower()
    if svc_lower not in valid_services:
        raise HTTPException(
            status_code=400,
            detail=f"Invalid service '{service}'. Choose from: {list(valid_services.keys())}",
        )

    # Check if an automation task is currently executing to avoid browser profile locks
    current_state = task_manager.get_state()
    if current_state.get("status") == "running":
        current_name = current_state.get("task_name") or "Another automation task"
        raise HTTPException(
            status_code=409,
            detail=f"An automation task ('{current_name}') is currently running. Please wait for it to complete or stop it before launching an interactive login session.",
        )

    label = valid_services[svc_lower]
    res = task_manager.enqueue_task(
        task_type="service_login",
        task_name=f"Interactive Login — {label}",
        short_name=f"{svc_lower.capitalize()} Login",
        snippet="Browser Authentication",
        runner_func=run_interactive_login,
        args=(svc_lower,),
        metadata={"service": svc_lower, "service_name": label},
    )
    return {
        "success": True,
        "message": f"Opening headed Firefox for {label} login...",
        **res,
    }


# =====================================================================
# ACTIVITY RUN LOGS & AUTOMATION HISTORY ENDPOINTS
# =====================================================================

@router.get("/activity-logs")
def api_get_activity_logs(
    limit: int = Query(25, ge=1, le=100),
    offset: int = Query(0, ge=0),
    type: Optional[str] = Query(None, description="Filter by task type, e.g. scraper, easy_apply"),
    status: Optional[str] = Query(None, description="Filter by status, e.g. completed, error, stopped"),
    from_date: Optional[str] = Query(None, description="Start date filter YYYY-MM-DD"),
    to_date: Optional[str] = Query(None, description="End date filter YYYY-MM-DD"),
):
    """Retrieve paginated activity run logs for automated background operations with date filtering."""
    limit_val = getattr(limit, "default", limit)
    offset_val = getattr(offset, "default", offset)
    safe_limit = int(limit_val) if limit_val is not None else 25
    safe_offset = int(offset_val) if offset_val is not None else 0

    t_val = getattr(type, "default", type)
    s_val = getattr(status, "default", status)
    fd_val = getattr(from_date, "default", from_date)
    td_val = getattr(to_date, "default", to_date)

    safe_type = str(t_val).strip() if isinstance(t_val, str) and str(t_val).strip() else None
    safe_status = str(s_val).strip() if isinstance(s_val, str) and str(s_val).strip() else None
    safe_from_date = str(fd_val).strip() if isinstance(fd_val, str) and str(fd_val).strip() else None
    safe_to_date = str(td_val).strip() if isinstance(td_val, str) and str(td_val).strip() else None

    return get_activity_logs(
        limit=safe_limit,
        offset=safe_offset,
        task_type=safe_type,
        status=safe_status,
        from_date=safe_from_date,
        to_date=safe_to_date,
    )


@router.get("/activity-logs/counts")
def api_get_activity_log_counts():
    """Return aggregated status counts across all activity logs for UI filter badges."""
    return get_activity_log_counts()


@router.get("/activity-logs/{log_id}")
def api_get_activity_log_detail(log_id: str):
    """Retrieve full activity log record including all console terminal logs."""
    run = get_activity_log_by_id(log_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Activity log with ID '{log_id}' not found.")
    return run


@router.delete("/activity-logs")
def api_clear_activity_logs():
    """Clear all stored activity logs history."""
    count = clear_activity_logs()
    return {"success": True, "message": f"Cleared {count} activity log(s).", "count": count}


@router.delete("/activity-logs/{log_id}")
def api_delete_activity_log(log_id: str):
    """Delete a single activity run from history."""
    if task_manager.state.get("status") == "running" and task_manager._current_run_id == log_id:
        raise HTTPException(status_code=400, detail="Cannot delete an actively running automation task. Stop it first.")

    task_manager.cancel_queued_task(log_id)
    deleted = delete_activity_log(log_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Activity log with ID '{log_id}' not found.")
    return {"success": True, "message": "Activity log deleted successfully.", "id": log_id}


@router.post("/activity-logs/delete-batch")
def api_delete_activity_logs_batch(payload: DeleteBatchActivityLogsPayload):
    """Delete multiple activity runs from history."""
    log_ids = [lid.strip() for lid in payload.log_ids if lid and lid.strip()]
    if not log_ids:
        raise HTTPException(status_code=400, detail="No activity log IDs provided to delete.")

    if task_manager.state.get("status") == "running" and task_manager._current_run_id in log_ids:
        raise HTTPException(status_code=400, detail="Cannot delete an actively running automation task. Stop it first.")

    for lid in log_ids:
        task_manager.cancel_queued_task(lid)

    deleted_count = delete_activity_logs_batch(log_ids)
    return {
        "success": True,
        "message": f"Successfully deleted {deleted_count} activity run(s).",
        "deleted_count": deleted_count,
        "count": deleted_count,
    }


def reconstruct_and_enqueue_task(run: Dict[str, Any]) -> Dict[str, Any]:
    """Reconstruct task runner and enqueue into FIFO TaskManager from an activity_log record reusing existing ID."""
    t_type = (run.get("task_type") or "").strip().lower()
    t_name = run.get("task_name") or "Re-executed Task"
    s_name = run.get("short_name") or t_name
    params = run.get("parameters") or {}
    run_id = run.get("id")

    res = None

    # 1. Crawler / Scraper tasks
    if t_type in ("crawler", "scraper", "easy_apply_scraper"):
        source = str(params.get("source") or "").lower()
        if not source:
            if "easy" in t_name.lower():
                source = "linkedin_jobs"
            elif "infopark" in t_name.lower():
                source = "infopark"
            else:
                source = "linkedin"

        query = params.get("query")
        location = params.get("location")
        time_filter = params.get("time_filter") or "24h"

        full_name, short_name, snippet = build_crawler_labels(source, query=query, location=location, time_filter=time_filter)

        if source == "infopark":
            res = task_manager.enqueue_task(
                task_type="crawler",
                task_name=full_name,
                short_name=short_name,
                snippet=snippet,
                runner_func=run_infopark_scraper,
                metadata={"source": "infopark", "query": query, "location": location, "time_filter": time_filter, "reexecuted_from": run_id},
                task_id=run_id,
            )
        elif source in ("linkedin_jobs", "easy_apply"):
            res = task_manager.enqueue_task(
                task_type="crawler",
                task_name=full_name,
                short_name=short_name,
                snippet=snippet,
                runner_func=run_linkedin_easy_apply_scraper,
                args=(query, location, time_filter),
                metadata={"source": "linkedin_jobs", "query": query, "location": location, "time_filter": time_filter, "reexecuted_from": run_id},
                task_id=run_id,
            )
        else:
            res = task_manager.enqueue_task(
                task_type="crawler",
                task_name=full_name,
                short_name=short_name,
                snippet=snippet,
                runner_func=run_linkedin_scraper,
                args=(query, location, time_filter),
                metadata={"source": "linkedin", "query": query, "location": location, "time_filter": time_filter, "reexecuted_from": run_id},
                task_id=run_id,
            )

    # 2. ChatGPT draft generation
    elif t_type in ("chatgpt", "chatgpt_batch"):
        post_ids = params.get("post_ids") or ([params.get("post_id")] if params.get("post_id") else [])
        if not post_ids:
            raise ValueError(f"No post IDs found in task parameters for {run_id}")

        force = bool(params.get("force", False))
        valid_post_ids = []
        for pid in post_ids:
            p = get_post_by_id(pid)
            if p:
                if force or p.get("status") not in ("EMAIL_GENERATED", "APPROVED", "SENT"):
                    valid_post_ids.append(pid)

        target_ids = valid_post_ids if valid_post_ids else post_ids
        count = len(target_ids)
        snippet = f"{count} posts" if count > 1 else (params.get("author") or f"Post #{target_ids[0][:8]}")

        res = task_manager.enqueue_task(
            task_type="chatgpt",
            task_name=f"Re-run: {t_name}",
            short_name=s_name,
            snippet=snippet,
            runner_func=run_chatgpt_batch,
            args=(target_ids, True),
            metadata={"count": count, "post_ids": target_ids, "force": True, "reexecuted_from": run_id},
            task_id=run_id,
        )

    # 3. Gmail Send (Single or Batch)
    elif t_type in ("gmail_send", "gmail_send_batch"):
        post_ids = params.get("post_ids") or ([params.get("post_id")] if params.get("post_id") else [])
        if not post_ids:
            raise ValueError(f"No post IDs found in task parameters for {run_id}")

        unsent_ids = []
        for pid in post_ids:
            p = get_post_by_id(pid)
            if p and p.get("status") != "SENT":
                unsent_ids.append(pid)

        target_ids = unsent_ids if unsent_ids else post_ids
        count = len(target_ids)

        if count == 1:
            p = get_post_by_id(target_ids[0])
            author = (p.get("author_name") if p else None) or "Recruiter"
            res = task_manager.enqueue_task(
                task_type="gmail_send",
                task_name=f"Send Email — {author}",
                short_name="Send Email",
                snippet=author,
                runner_func=run_send_single_draft,
                args=(target_ids[0],),
                metadata={"post_id": target_ids[0], "author": author, "reexecuted_from": run_id},
                task_id=run_id,
            )
        else:
            res = task_manager.enqueue_task(
                task_type="gmail_send_batch",
                task_name=f"Batch Email Sending ({count} applications)",
                short_name="Batch Send",
                snippet=f"{count} applications",
                runner_func=run_send_batch_drafts,
                args=(target_ids,),
                metadata={"count": count, "post_ids": target_ids, "reexecuted_from": run_id},
                task_id=run_id,
            )

    # 4. Gmail draft opening
    elif t_type == "gmail_draft":
        post_id = params.get("post_id")
        if not post_id:
            raise ValueError(f"No post_id found in task parameters for {run_id}")
        p = get_post_by_id(post_id)
        author = (p.get("author_name") if p else None) or f"Post #{post_id[:8]}"
        res = task_manager.enqueue_task(
            task_type="gmail_draft",
            task_name=f"Gmail Draft — {author}",
            short_name="Gmail Draft",
            snippet=author,
            runner_func=run_open_gmail_draft,
            args=(post_id,),
            metadata={"post_id": post_id, "author": author, "reexecuted_from": run_id},
            task_id=run_id,
        )

    # 5. Easy Apply (single)
    elif t_type == "easy_apply":
        post_id = params.get("post_id")
        if not post_id:
            raise ValueError(f"No post_id found in task parameters for {run_id}")
        p = get_post_by_id(post_id)
        title = (p.get("author_headline") if p else None) or params.get("title") or f"Job #{post_id[:8]}"
        company = (p.get("author_name") if p else None) or params.get("company") or "Company"
        res = task_manager.enqueue_task(
            task_type="easy_apply",
            task_name=f"Easy Apply — {title} @ {company}",
            short_name="Easy Apply",
            snippet=company,
            runner_func=run_single_easy_apply,
            args=(post_id,),
            metadata={"post_id": post_id, "title": title, "company": company, "reexecuted_from": run_id},
            task_id=run_id,
        )

    # 6. Service login
    elif t_type == "service_login":
        svc = params.get("service") or "linkedin"
        label = params.get("service_name") or svc.capitalize()
        res = task_manager.enqueue_task(
            task_type="service_login",
            task_name=f"Interactive Login — {label}",
            short_name=f"{svc.capitalize()} Login",
            snippet="Browser Authentication",
            runner_func=run_interactive_login,
            args=(svc,),
            metadata={"service": svc, "service_name": label, "reexecuted_from": run_id},
            task_id=run_id,
        )

    else:
        raise ValueError(f"Unknown or unsupported task type '{t_type}' for re-execution.")

    if run_id and res:
        reset_activity_log_for_retry(run_id, queue_pos=res.get("position", 0))

    return res


@router.post("/tasks/reexecute/{log_id}")
def api_reexecute_task(log_id: str):
    """Reconstruct and re-enqueue a previous background automation task by its activity log ID."""
    run = get_activity_log_by_id(log_id)
    if not run:
        raise HTTPException(status_code=404, detail=f"Activity log with ID '{log_id}' not found.")
    try:
        res = reconstruct_and_enqueue_task(run)
        msg = f"Task re-queued at position #{res.get('position', 1)}" if res.get("queued") else "Task re-execution started."
        return {"success": True, "message": msg, "log_id": log_id, **res}
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Failed to re-execute task: {str(e)}")


@router.post("/tasks/reexecute-batch")
def api_reexecute_batch(payload: Optional[ReexecuteBatchPayload] = None):
    """Reconstruct and re-enqueue multiple uncompleted tasks into FIFO sequential queue."""
    raw_ids = payload.log_ids if payload else None

    # If payload is provided with empty list, nothing to re-execute
    if raw_ids is not None and len(raw_ids) == 0:
        return {"success": True, "reexecuted_count": 0, "message": "No tasks selected to re-execute.", "tasks": []}

    # If no IDs specified (None), fetch all uncompleted tasks
    if raw_ids is None:
        uncompleted_data = get_activity_logs(limit=100, offset=0, status="uncompleted")
        log_ids = [r["id"] for r in (uncompleted_data.get("runs") or [])]
    else:
        log_ids = raw_ids

    if not log_ids:
        return {"success": True, "reexecuted_count": 0, "message": "No uncompleted tasks to re-execute.", "tasks": []}

    queued = []
    failed = []

    for lid in log_ids:
        run = get_activity_log_by_id(lid)
        if not run:
            failed.append({"id": lid, "error": "Not found"})
            continue
        try:
            res = reconstruct_and_enqueue_task(run)
            queued.append({"id": lid, "name": run.get("task_name"), **res})
        except Exception as e:
            failed.append({"id": lid, "name": run.get("task_name"), "error": str(e)})

    first_pos = queued[0]["position"] if queued else 1
    return {
        "success": True,
        "reexecuted_count": len(queued),
        "failed_count": len(failed),
        "message": f"Queued {len(queued)} task(s) for re-execution in FIFO queue (starting at Position #{first_pos}).",
        "tasks": queued,
        "errors": failed,
    }

