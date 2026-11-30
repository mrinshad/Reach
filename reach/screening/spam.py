"""Reach Screening: Anti-Spam & Scam Detection.

Provides detection for:
- Known scam/spam contact emails and suspicious non-mainstream domains
- Comment-bait posts asking users to comment to apply
- Marking and backfilling spam posts
"""

import re
from typing import List, Optional, Tuple

from reach.core.db import get_connection, set_stage

PUBLIC_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "hotmail.com", "outlook.com",
    "yahoo.com", "yahoo.co.in", "yahoo.co.uk", "yahoo.com.br",
    "live.com", "msn.com", "icloud.com", "me.com", "mac.com",
    "proton.me", "protonmail.com", "aol.com", "zoho.com",
    "mail.com", "yandex.com", "gmx.com", "rediffmail.com",
}

COMMENT_BAIT_PATTERNS = [
    # Comment below / down below / in comments
    r"comment\s+(down\s+)?below",
    r"(drop|leave|put|post)\s+(a\s+)?comment\s+(down\s+)?below",
    r"comment\s+in\s+(the\s+)?comments?",
    r"comment\s+(your\s+)?(email|resume|cv|details|contact|id|portfolio|profile)\s+(down\s+)?below",
    # Comment interested / yes / info / etc.
    r"comment\s+['\"]?(interested|yes|apply|ready|send|link|details|info|email|here|cfbr|fsd)['\"]?",
    r"comment\s+(if\s+|when\s+)?['\"]?interested['\"]?",
    r"please\s+comment\s+['\"]?interested['\"]?",
    r"interested\s*[,.]?\s*(please\s+)?comment\b",
    # Drop/share email or resume in comments
    r"(drop|share|leave|put|post)\s+(your\s+)?(email|resume|cv|contact|details|id)\s+(in\s+)?(the\s+)?comments?",
    # Type interested in comments
    r"type\s+['\"]?interested['\"]?",
    r"type\s+['\"]?(interested|yes|apply|info)['\"]?\s+(in\s+)?(the\s+)?comments?",
    r"write\s+['\"]?interested[\'\"]?\s+(in\s+)?(the\s+)?comments?",
    # Comment to / for apply / link / details
    r"comment\s+(to\s+|for\s+)(apply|get\s+link|receive|details|referral|the\s+link|link|info)",
    r"leave\s+(a\s+)?comment\s+(below|with|to|for)",
]


def check_comment_bait(text: Optional[str]) -> Tuple[bool, Optional[str]]:
    """
    Detect if the post text contains comment-to-apply bait ('comment below', 'comment interested', etc.).
    Returns: (is_bait, bait_reason)
    """
    if not text:
        return False, None
    lower_text = text.lower()
    for p in COMMENT_BAIT_PATTERNS:
        if re.search(p, lower_text):
            return True, "Scam: Comment bait ('comment below' / 'comment interested')"
    return False, None


def check_email_spam(emails: List[str], cur) -> Tuple[bool, bool, Optional[str], Optional[str]]:
    """
    Check contact emails against known scam/spam reports:
    1. For non-mainstream corporate/custom domains:
       If the domain was previously reported as scam/spam in the database (status = 'REJECTED'
       and rejection_reason contains 'scam' or 'spam', excluding legacy duplicate email logs),
       then auto-reject the incoming post with the matched reason.
    2. For any email (including mainstream domains like gmail.com, yahoo.com):
       If the exact email was previously reported as scam/spam, auto-reject with the matched reason.
    3. Potential scam check:
       If another post from that corporate domain was flagged as potential scam, flag as potential scam.

    Returns: (is_scam, is_potential_scam, scam_reason, potential_spam_reason)
    """
    if not emails:
        return False, False, None, None

    clean_emails = [e.strip().lower() for e in emails if e and "@" in e]
    if not clean_emails:
        return False, False, None, None

    for em in clean_emails:
        parts = em.split("@", 1)
        if len(parts) != 2:
            continue
        prefix, domain = parts[0].strip(), parts[1].strip()
        if not domain:
            continue

        # Check 1: Non-mainstream domain reported as scam/spam
        if domain not in PUBLIC_EMAIL_DOMAINS:
            cur.execute("""
                SELECT author_name, rejection_reason
                FROM posts, unnest(contact_emails) as other_em
                WHERE status = 'REJECTED'
                  AND (rejection_reason ILIKE '%%scam%%' OR rejection_reason ILIKE '%%spam%%')
                  AND rejection_reason NOT ILIKE '%%duplicate email%%'
                  AND split_part(lower(other_em), '@', 2) = %s
                LIMIT 1;
            """, (domain,))
            row = cur.fetchone()
            if row:
                orig_reason = row[1] or "Scam"
                return True, False, f"Scam: Domain '{domain}' reported as scam/spam ({orig_reason})", None

        # Check 2: Exact email reported as scam/spam (applies to ALL domains including gmail, yahoo, etc.)
        cur.execute("""
            SELECT author_name, rejection_reason
            FROM posts
            WHERE status = 'REJECTED'
              AND (rejection_reason ILIKE '%%scam%%' OR rejection_reason ILIKE '%%spam%%')
              AND rejection_reason NOT ILIKE '%%duplicate email%%'
              AND (%s = ANY(contact_emails) OR %s ILIKE ANY(contact_emails))
            LIMIT 1;
        """, (em, em))
        row = cur.fetchone()
        if row:
            orig_reason = row[1] or "Scam"
            return True, False, f"Scam: Email '{em}' reported as scam/spam ({orig_reason})", None

        # Check 3: Check if domain was previously marked as potential scam
        if domain not in PUBLIC_EMAIL_DOMAINS:
            cur.execute("""
                SELECT author_name, potential_spam_reason
                FROM posts, unnest(contact_emails) as other_em
                WHERE is_potential_spam = TRUE
                  AND split_part(lower(other_em), '@', 2) = %s
                LIMIT 1;
            """, (domain,))
            row = cur.fetchone()
            if row:
                prior_reason = row[1] or "Suspicious domain activity"
                return False, True, None, f"Potential Scam: Domain '{domain}' flagged ({prior_reason})"

    return False, False, None, None


def mark_post_spam(post_id: str, reason: str = "Spam / Scam", db_url: Optional[str] = None) -> bool:
    """Mark a post as rejected due to spam/scam using set_stage."""
    set_stage([post_id], status="REJECTED", rejection_reason=reason, db_url=db_url)
    return True


def backfill_comment_bait_spam(db_url: Optional[str] = None) -> int:
    """
    Find existing DISCOVERED posts whose full_text matches comment bait patterns
    and update them to status = 'REJECTED' with rejection_reason = "Scam: Comment bait ('comment below' / 'comment interested')".
    Returns the count of updated posts.
    """
    count = 0
    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, full_text FROM posts WHERE status = 'DISCOVERED';")
            rows = cur.fetchall()
            ids_to_update = []
            for post_id, full_text in rows:
                is_bait, _ = check_comment_bait(full_text)
                if is_bait:
                    ids_to_update.append(post_id)
            if ids_to_update:
                set_stage(
                    ids_to_update,
                    status="REJECTED",
                    rejection_reason="Scam: Comment bait ('comment below' / 'comment interested')",
                    db_url=db_url,
                )
                count = len(ids_to_update)
            conn.commit()
    return count


__all__ = [
    "PUBLIC_EMAIL_DOMAINS",
    "COMMENT_BAIT_PATTERNS",
    "check_comment_bait",
    "check_email_spam",
    "mark_post_spam",
    "backfill_comment_bait_spam",
]
