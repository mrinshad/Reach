"""Reach Screening Subsystem.

Combines all initial job filtering and screening intelligence:
- Experience extraction and seniority classification
- Job-seeker vs. recruiter post classification
- Email and comment-bait anti-spam / scam detection
- Dismissed roles registry and tech-role protection guards
"""

from reach.screening.experience import (
    extract_experience,
    extract_phone_numbers,
)
from reach.screening.job_seeker import (
    JOB_SEEKER_PATTERNS,
    is_job_seeker_post,
)
from reach.screening.spam import (
    PUBLIC_EMAIL_DOMAINS,
    COMMENT_BAIT_PATTERNS,
    check_comment_bait,
    check_email_spam,
    mark_post_spam,
    backfill_comment_bait_spam,
)
from reach.screening.dismissed import (
    NON_TECH_PATTERNS,
    TECH_RESTORE_PATTERNS,
    CIRCUMSTANTIAL_REJECTION_PATTERNS,
    PROTECTED_CORE_TITLES,
    normalize_job_title,
    is_strictly_non_tech,
    is_protected_tech_role,
    is_circumstantial_reason,
    detect_post_source,
    get_dismissed_roles,
    get_dismissed_roles_stats,
    add_dismissed_role,
    delete_dismissed_role,
    delete_dismissed_roles_batch,
    get_dismissed_role_titles,
    check_title_previously_dismissed,
    seed_dismissed_roles_from_posts,
    sync_dismissed_roles_from_posts,
)

__all__ = [
    # Experience
    "extract_experience",
    "extract_phone_numbers",
    # Job Seeker
    "JOB_SEEKER_PATTERNS",
    "is_job_seeker_post",
    # Spam
    "PUBLIC_EMAIL_DOMAINS",
    "COMMENT_BAIT_PATTERNS",
    "check_comment_bait",
    "check_email_spam",
    "mark_post_spam",
    "backfill_comment_bait_spam",
    # Dismissed Roles
    "NON_TECH_PATTERNS",
    "TECH_RESTORE_PATTERNS",
    "CIRCUMSTANTIAL_REJECTION_PATTERNS",
    "PROTECTED_CORE_TITLES",
    "normalize_job_title",
    "is_strictly_non_tech",
    "is_protected_tech_role",
    "is_circumstantial_reason",
    "detect_post_source",
    "get_dismissed_roles",
    "get_dismissed_roles_stats",
    "add_dismissed_role",
    "delete_dismissed_role",
    "delete_dismissed_roles_batch",
    "get_dismissed_role_titles",
    "check_title_previously_dismissed",
    "seed_dismissed_roles_from_posts",
    "sync_dismissed_roles_from_posts",
]
