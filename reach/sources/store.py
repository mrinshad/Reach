"""
Source ingestion & multi-layer job opening deduplication persistence.
Lives in reach/sources/ so ingestion can enforce spam and dismissed-role rules cleanly.
"""

import hashlib
from typing import Any, Dict, Optional, Set, Tuple

from reach.core.db import DEFAULT_DB_URL, get_connection, set_stage
from reach.core.posts import compute_exact_opening_signature, normalize_job_title
from reach.core.text import canonicalize_url as canonicalize_job_url, extract_phone_numbers
from reach.screening.dismissed import (
    check_title_previously_dismissed,
    detect_post_source,
)
from reach.screening.spam import check_comment_bait, check_email_spam


def _route_for_category(category: Optional[str]) -> str:
    cat = (category or "").upper()
    mapping = {
        "EMAIL_OUTREACH": "email",
        "EASY_APPLY": "easy_apply",
        "INDEED_APPLY": "indeed",
        "DRAFT_PORTAL": "external",
    }
    return mapping.get(cat, "external")


def get_existing_post_identifiers(db_url: str = DEFAULT_DB_URL) -> Set[str]:
    """
    Retrieve all existing post identifiers (URLs, IDs, platform IDs, content signatures)
    into an in-memory set for rapid O(1) duplicate checks during scraping.
    """
    identifiers: Set[str] = set()
    sql = (
        "SELECT id, post_url, author_name, author_headline, location, "
        "substring(full_text, 1, 100) AS snippet, platform_job_id FROM posts;"
    )
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            for row in cur.fetchall():
                pid, url, author, headline, loc, snippet, plat_id = row[:7]
                if pid:
                    identifiers.add(str(pid))
                if plat_id:
                    identifiers.add(str(plat_id))
                    identifiers.add(f"easy_apply_{plat_id}")
                    identifiers.add(f"ind_{plat_id}")
                if url:
                    canonical_u, _, u_plat_id = canonicalize_job_url(url)
                    if canonical_u:
                        identifiers.add(canonical_u)
                        identifiers.add(canonical_u.rstrip("/"))
                    if u_plat_id:
                        identifiers.add(u_plat_id)
                    identifiers.add(url.split("?")[0].rstrip("/"))
                    identifiers.add(url.rstrip("/"))
                if author and snippet:
                    identifiers.add(f"{(author or '').strip().lower()}:{(snippet or '').strip()[:60]}")
                if author and headline:
                    identifiers.add(compute_exact_opening_signature(author, headline, loc, snippet))
    return identifiers


def upsert_post(
    post_data: Dict[str, Any],
    skip_if_exists: bool = True,
    db_url: str = DEFAULT_DB_URL,
) -> Tuple[str, bool]:
    """
    Insert or update a post in the database with multi-layer exact job opening
    deduplication, dismissed roles monitoring, and already-applied cancellation.
    Populates both legacy (`status`/`category`) and V2 (`source`/`route`/`stage`) columns.
    Returns (post_id, was_created).
    """
    raw_url = (post_data.get("post_url") or "").strip() or None
    canonical_url, platform, platform_job_id = canonicalize_job_url(raw_url)
    post_url = canonical_url or raw_url

    author_name = (post_data.get("author_name") or "Unknown").strip()
    author_headline = (post_data.get("author_headline") or "").strip()
    full_text = (post_data.get("full_text") or "").strip()
    location = (post_data.get("location") or "").strip() or None
    incoming_id = (post_data.get("id") or "").strip()

    if incoming_id and (
        incoming_id.startswith("easy_apply_")
        or incoming_id.startswith("ind_")
        or incoming_id.startswith("infopark_")
    ):
        record_id = incoming_id
    elif platform == "linkedin" and platform_job_id:
        record_id = f"easy_apply_{platform_job_id}"
    elif platform == "indeed" and platform_job_id:
        record_id = f"ind_{platform_job_id}"
    elif platform == "infopark" and platform_job_id:
        record_id = f"infopark_{platform_job_id}"
    elif post_url:
        record_id = hashlib.sha256(post_url.encode()).hexdigest()[:32]
    else:
        sig = f"{author_name}:{full_text[:100]}"
        record_id = hashlib.sha256(sig.encode()).hexdigest()[:32]

    snippet_80 = full_text[:80]

    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            dup_query = """
                SELECT id, status, rejection_reason, is_dismissed, platform_job_id
                FROM posts
                WHERE id = %s
                   OR id = %s
                   OR (post_url IS NOT NULL AND post_url IN (%s, %s))
                   OR (%s IS NOT NULL AND platform_job_id = %s)
                   OR (
                       LOWER(TRIM(author_name)) = LOWER(TRIM(%s))
                       AND LOWER(TRIM(COALESCE(author_headline, ''))) = LOWER(TRIM(%s))
                       AND LOWER(TRIM(COALESCE(location, ''))) = LOWER(TRIM(%s))
                       AND substring(full_text, 1, 80) = %s
                   )
                LIMIT 1;
            """
            cur.execute(
                dup_query,
                (
                    record_id,
                    incoming_id or record_id,
                    post_url,
                    raw_url or post_url,
                    platform_job_id,
                    platform_job_id or "",
                    author_name,
                    author_headline,
                    location or "",
                    snippet_80,
                ),
            )
            existing = cur.fetchone()
            is_already_applied = bool(post_data.get("is_already_applied", False))

            if existing:
                existing_id, existing_status, *_ = existing
                if existing_status in ("APPLIED", "SENT"):
                    return (existing_id, False)
                if is_already_applied:
                    set_stage(existing_id, status="REJECTED", rejection_reason="Already applied", db_url=db_url)
                    return (existing_id, False)
                if existing_status in ("REJECTED", "CANCELLED"):
                    return (existing_id, False)
                if skip_if_exists:
                    return (existing_id, False)

            emails = post_data.get("detected_emails", []) or []
            phones = post_data.get("contact_phones")
            if phones is None:
                phones = extract_phone_numbers(full_text)
            links = post_data.get("detected_links", []) or []

            exp = post_data.get("experience", {}) or {}
            min_exp = exp.get("min_years")
            max_exp = exp.get("max_years")
            raw_exp = exp.get("raw_text")
            seniority = exp.get("seniority_level", "Unspecified")
            is_fresher = exp.get("is_fresher", False)
            category = post_data.get("category", "EMAIL_OUTREACH")

            is_scam, is_potential_spam, scam_reason, potential_spam_reason = check_email_spam(emails, cur)
            is_bait, bait_reason = check_comment_bait(full_text)
            if is_bait and not is_scam:
                is_scam = True
                scam_reason = bait_reason

            is_dismissed = bool(post_data.get("is_dismissed", False))
            dismissed_reason = post_data.get("rejection_reason") if is_dismissed else None
            if not is_dismissed and author_headline and post_data.get("status") in (None, "DISCOVERED"):
                is_prev_dismissed, prev_reason = check_title_previously_dismissed(author_headline, db_url=db_url)
                if is_prev_dismissed:
                    is_dismissed = True
                    dismissed_reason = prev_reason

            if is_already_applied:
                initial_status = "REJECTED"
                initial_reason = "Already applied"
            elif is_scam:
                initial_status = "REJECTED"
                initial_reason = scam_reason
            elif is_dismissed:
                initial_status = "REJECTED"
                initial_reason = dismissed_reason
            elif post_data.get("status"):
                initial_status = "REJECTED" if post_data["status"] == "CANCELLED" else post_data["status"]
                initial_reason = post_data.get("rejection_reason")
            else:
                initial_status = "DISCOVERED"
                initial_reason = None

            if post_data.get("is_potential_spam") is not None:
                is_potential_spam = bool(post_data["is_potential_spam"])
            if post_data.get("potential_spam_reason") is not None:
                potential_spam_reason = post_data["potential_spam_reason"]

            stage_map = {
                "DISCOVERED": "new",
                "SELECTED": "new",
                "GENERATING_EMAIL": "new",
                "READY": "new",
                "EMAIL_GENERATED": "drafted",
                "SENT": "sent",
                "APPLIED": "applied",
                "REQUIRES_QUESTIONNAIRE": "needs_answers",
                "REJECTED": "dismissed",
                "NOT_FOUND": "dismissed",
            }
            initial_stage = stage_map.get(initial_status, "new")
            source_val = post_data.get("source") or detect_post_source(record_id, post_url, category)
            route_val = post_data.get("route") or _route_for_category(category)

            insert_sql = """
            INSERT INTO posts (
                id, post_url, author_name, author_headline, author_profile,
                posted_date_raw, full_text, contact_emails, contact_phones, external_links,
                min_experience, max_experience, raw_experience, seniority_level,
                is_fresher, category, status, source, route, stage,
                rejection_reason, is_potential_spam, potential_spam_reason,
                location, platform_job_id, is_dismissed, created_at, updated_at
            ) VALUES (
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s,
                %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s,
                %s, %s, %s,
                %s, %s, %s, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP
            )
            ON CONFLICT (post_url) DO UPDATE SET
                contact_phones = CASE WHEN cardinality(posts.contact_phones) = 0 THEN EXCLUDED.contact_phones ELSE posts.contact_phones END
            RETURNING id;
            """
            cur.execute(
                insert_sql,
                (
                    record_id,
                    post_url,
                    author_name,
                    author_headline,
                    post_data.get("author_profile", ""),
                    post_data.get("post_date", ""),
                    full_text,
                    emails,
                    phones,
                    links,
                    min_exp,
                    max_exp,
                    raw_exp,
                    seniority,
                    is_fresher,
                    category,
                    initial_status,
                    source_val,
                    route_val,
                    initial_stage,
                    initial_reason,
                    is_potential_spam,
                    potential_spam_reason,
                    location,
                    platform_job_id,
                    is_dismissed,
                ),
            )
            res = cur.fetchone()
            conn.commit()
            created_id = res[0] if res else record_id
            return (created_id, res is not None)
