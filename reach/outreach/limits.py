"""
Outreach limits, safeguards, and pacing.
Enforces 30-day recipient cooldown, daily email send cap (480/day),
and human randomized pacing between automation operations.
"""

import os
import random
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional
from psycopg2.extras import RealDictCursor

from reach.core.config import DEFAULT_DB_URL
from reach.core.db import get_connection

SEND_COOLDOWN_DAYS = 30
MAX_DAILY_SEND_LIMIT = 480
DEFAULT_MIN_PACING = 4.0
DEFAULT_MAX_PACING = 8.0


def get_recently_sent_recipients(
    emails: List[str],
    cooldown_days: int = SEND_COOLDOWN_DAYS,
    db_url: str = DEFAULT_DB_URL,
) -> Dict[str, Dict[str, Any]]:
    """
    Check which recipient emails have already received an outreach email
    within the cooldown window. Returns a mapping of email -> info with
    the last sent timestamp, post_id, author_name, and wait_seconds remaining.
    """
    cleaned = [e.strip().lower() for e in (emails or []) if e and e.strip()]
    if not cleaned:
        return {}

    sql = """
    SELECT lower(recipient) AS email,
           MAX(p.sent_at) AS last_sent_at,
           (ARRAY_AGG(p.id ORDER BY p.sent_at DESC))[1] AS post_id,
           (ARRAY_AGG(p.author_name ORDER BY p.sent_at DESC))[1] AS author_name
    FROM posts p, unnest(p.contact_emails) AS recipient
    WHERE (p.status = 'SENT' OR p.stage = 'sent')
      AND p.sent_at IS NOT NULL
      AND lower(recipient) = ANY(%s)
      AND p.sent_at >= NOW() - make_interval(days => %s)
    GROUP BY lower(recipient);
    """

    with get_connection(db_url) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (cleaned, cooldown_days))
            rows = cur.fetchall()

    now = datetime.now(timezone.utc)
    result: Dict[str, Dict[str, Any]] = {}
    for row in rows:
        last_sent = row["last_sent_at"]
        if last_sent is not None and last_sent.tzinfo is None:
            last_sent = last_sent.replace(tzinfo=timezone.utc)
        elapsed = (now - last_sent).total_seconds() if last_sent else 0
        wait_seconds = max(0, int(cooldown_days * 86400 - elapsed))
        result[row["email"]] = {
            "email": row["email"],
            "post_id": row["post_id"],
            "author_name": row["author_name"],
            "last_sent_at": last_sent.isoformat() if last_sent else None,
            "wait_seconds": wait_seconds,
        }
    return result


def check_send_cooldown(
    post_ids: List[str],
    cooldown_days: int = SEND_COOLDOWN_DAYS,
    db_url: str = DEFAULT_DB_URL,
) -> Dict[str, Any]:
    """
    Check a list of post IDs against recipient cooldown.
    Returns:
        {
            "cooldown_days": int,
            "allowed": List[str],
            "blocked": List[Dict[str, Any]]
        }
    """
    if not post_ids:
        return {"cooldown_days": cooldown_days, "allowed": [], "blocked": []}

    sql = """
    SELECT id, author_name, contact_emails
    FROM posts
    WHERE id = ANY(%s);
    """
    with get_connection(db_url) as conn:
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            cur.execute(sql, (post_ids,))
            posts = cur.fetchall()

    email_to_post = {}
    all_emails = []
    for p in posts:
        emails = p.get("contact_emails") or []
        for e in emails:
            e_clean = e.strip().lower()
            if e_clean:
                all_emails.append(e_clean)
                email_to_post[e_clean] = p

    recent = get_recently_sent_recipients(all_emails, cooldown_days=cooldown_days, db_url=db_url)

    allowed = []
    blocked = []
    blocked_post_ids = set()

    for p in posts:
        pid = p["id"]
        emails = p.get("contact_emails") or []
        post_blocked = False
        for e in emails:
            e_clean = e.strip().lower()
            if e_clean in recent:
                hit = recent[e_clean]
                blocked.append({
                    "post_id": pid,
                    "author_name": p.get("author_name"),
                    "recipient": e_clean,
                    "last_sent_at": hit["last_sent_at"],
                    "wait_seconds": hit["wait_seconds"],
                })
                blocked_post_ids.add(pid)
                post_blocked = True
                break
        if not post_blocked:
            allowed.append(pid)

    return {
        "cooldown_days": cooldown_days,
        "allowed": allowed,
        "blocked": blocked,
    }


def get_emails_sent_today(db_url: str = DEFAULT_DB_URL) -> int:
    """Return count of outreach emails successfully sent today."""
    try:
        sql = """
        SELECT count(*)
        FROM posts
        WHERE (status = 'SENT' OR stage = 'sent')
          AND sent_at >= CURRENT_DATE;
        """
        with get_connection(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute(sql)
                row = cur.fetchone()
                return int(row[0]) if row else 0
    except Exception:
        return 0


def is_daily_limit_reached(
    limit: int = MAX_DAILY_SEND_LIMIT,
    db_url: str = DEFAULT_DB_URL,
) -> bool:
    """Check if today's email sending has reached the daily limit."""
    return get_emails_sent_today(db_url=db_url) >= limit


def get_pacing_delay(
    min_sec: Optional[float] = None,
    max_sec: Optional[float] = None,
) -> float:
    """Generate a randomized human pacing delay between min_sec and max_sec."""
    lo = float(min_sec) if min_sec is not None else DEFAULT_MIN_PACING
    hi = float(max_sec) if max_sec is not None else DEFAULT_MAX_PACING
    if lo > hi:
        lo, hi = hi, lo
    return random.uniform(lo, hi)


def apply_pacing_pause(
    logger=print,
    min_sec: Optional[float] = None,
    max_sec: Optional[float] = None,
) -> float:
    """Execute a randomized sleep pause for natural pacing."""
    delay = get_pacing_delay(min_sec, max_sec)
    if logger:
        logger(f"  ⏳ Natural pacing pause: waiting {delay:.1f}s...")
    time.sleep(delay)
    return delay
