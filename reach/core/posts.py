"""
Canonical core data access and status helpers for the `posts` table.
Reads/writes via reach.core.db so core modules never import stage packages.
"""

import re
from typing import Any, Dict, List, Optional
from psycopg2.extras import RealDictCursor

from reach.core.db import DEFAULT_DB_URL, get_connection, set_stage


def normalize_job_title(title: Optional[str]) -> str:
    """Normalize job title for consistent matching against dismissed roles."""
    if not title:
        return ""
    t = title.strip().lower()
    t = re.sub(
        r"\((verified job|hybrid|remote|on-site|onsite|wfh|full-time|part-time|contract|entry level|immediate joiner[s]?)\)",
        "",
        t,
        flags=re.I,
    )
    t = re.sub(r"[\(\)\[\]\{\}\-\–\—\•\|\:\,\/]", " ", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t


def compute_exact_opening_signature(
    author_name: str,
    author_headline: str,
    location: Optional[str] = None,
    full_text: Optional[str] = None,
) -> str:
    """
    Generate a normalized composite signature uniquely identifying an exact job opening.
    (Company + Normalized Title + Location + Text snippet).
    """
    c_author = (author_name or "").strip().lower()
    c_title = normalize_job_title(author_headline or "")
    c_loc = (location or "").strip().lower()
    c_snippet = re.sub(r"\s+", " ", (full_text or "").strip().lower())[:80]
    return f"{c_author}|{c_title}|{c_loc}|{c_snippet}"


def is_post_already_saved(
    post_url: Optional[str] = None,
    author_name: str = "",
    full_text: str = "",
    db_url: str = DEFAULT_DB_URL,
) -> bool:
    """Check whether a post already exists in the database by URL or content signature."""
    if post_url:
        clean_url = post_url.split("?")[0].rstrip("/")
        sql = "SELECT 1 FROM posts WHERE post_url ILIKE %s OR post_url = %s LIMIT 1;"
        with get_connection(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (f"%{clean_url}%", post_url))
                if cur.fetchone():
                    return True

    if author_name and full_text:
        sql = "SELECT 1 FROM posts WHERE author_name = %s AND substring(full_text, 1, 80) = %s LIMIT 1;"
        with get_connection(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, (author_name.strip(), full_text.strip()[:80]))
                if cur.fetchone():
                    return True

    return False


def get_post_by_id(post_id: str, db_url: str = DEFAULT_DB_URL) -> Optional[Dict[str, Any]]:
    """Retrieve a single post record by its ID."""
    sql = "SELECT * FROM posts WHERE id = %s;"
    with get_connection(db_url) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (post_id,))
            row = cur.fetchone()
            return dict(row) if row else None


def get_posts_by_ids(post_ids: List[str], db_url: str = DEFAULT_DB_URL) -> List[Dict[str, Any]]:
    """Retrieve multiple post records by their IDs in a single batch query."""
    if not post_ids:
        return []
    sql = "SELECT * FROM posts WHERE id = ANY(%s);"
    with get_connection(db_url) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (list(post_ids),))
            return [dict(row) for row in cur.fetchall()]


def update_post_status(
    post_id: str,
    new_status: str,
    rejection_reason: Optional[str] = None,
    is_potential_spam: Optional[bool] = None,
    potential_spam_reason: Optional[str] = None,
    db_url: str = DEFAULT_DB_URL,
):
    """Update post workflow stage/status cleanly via set_stage()."""
    set_stage(
        post_ids=post_id,
        status=new_status,
        rejection_reason=rejection_reason,
        is_potential_spam=is_potential_spam,
        potential_spam_reason=potential_spam_reason,
        db_url=db_url,
    )


def update_post_email(
    post_id: str,
    subject: str,
    body: str,
    db_url: str = DEFAULT_DB_URL,
):
    """Update the generated/edited email subject and body for a post."""
    sql = """
    UPDATE posts SET
        generated_subject = %s,
        generated_body = %s,
        updated_at = CURRENT_TIMESTAMP
    WHERE id = %s;
    """
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (subject, body, post_id))
        conn.commit()


def mark_post_sent(post_id: str, db_url: str = DEFAULT_DB_URL):
    """Mark a post outreach email as sent with timestamp."""
    set_stage(post_ids=post_id, status="SENT", db_url=db_url)


def move_post_to_review(post_id: str, db_url: str = DEFAULT_DB_URL) -> Optional[Dict[str, Any]]:
    """Move a discovered post directly to EMAIL_GENERATED / drafted stage for review."""
    sql = """
    UPDATE posts SET
        status = 'EMAIL_GENERATED',
        stage = 'drafted',
        generated_subject = COALESCE(NULLIF(generated_subject, ''), CONCAT('Application: Job Opportunity - ', author_name)),
        updated_at = CURRENT_TIMESTAMP
    WHERE id = %s
    RETURNING *;
    """
    with get_connection(db_url) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (post_id,))
            row = cur.fetchone()
        conn.commit()
    return dict(row) if row else None


def save_chatgpt_response(
    post_id: str,
    subject: str,
    body: str,
    db_url: str = DEFAULT_DB_URL,
):
    """Save the ChatGPT generated email draft to the post record."""
    sql = """
    UPDATE posts SET
        generated_subject = %s,
        generated_body = %s,
        status = 'EMAIL_GENERATED',
        stage = 'drafted',
        updated_at = CURRENT_TIMESTAMP
    WHERE id = %s;
    """
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (subject, body, post_id))
        conn.commit()


def get_pending_email_posts(
    limit: Optional[int] = None,
    db_url: str = DEFAULT_DB_URL,
) -> List[Dict[str, Any]]:
    """Retrieve posts with contact emails that haven't had an outreach email generated yet."""
    sql = """
    SELECT * FROM posts
    WHERE category = 'EMAIL_OUTREACH'
      AND (status = 'DISCOVERED' OR status = 'SELECTED')
      AND generated_body IS NULL
    ORDER BY created_at ASC
    """
    if limit is not None:
        sql += f" LIMIT {int(limit)}"
    sql += ";"

    with get_connection(db_url) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql)
            return [dict(row) for row in cur.fetchall()]


def cleanup_stuck_generating_posts(db_url: str = DEFAULT_DB_URL) -> int:
    """Recover posts stuck in GENERATING_EMAIL status back to their appropriate active state."""
    sql = """
    UPDATE posts SET
        status = CASE
            WHEN generated_body IS NOT NULL AND generated_body != '' AND (generated_subject IS NULL OR generated_subject != 'UNSUITABLE_JD') THEN 'EMAIL_GENERATED'
            ELSE 'DISCOVERED'
        END,
        stage = CASE
            WHEN generated_body IS NOT NULL AND generated_body != '' AND (generated_subject IS NULL OR generated_subject != 'UNSUITABLE_JD') THEN 'drafted'
            ELSE 'new'
        END,
        updated_at = CURRENT_TIMESTAMP
    WHERE status = 'GENERATING_EMAIL';
    """
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            count = cur.rowcount
        conn.commit()
    return count
