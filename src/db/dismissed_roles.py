"""Backward compatibility shim for dismissed roles.

Redirects directly to canonical implementation in reach.screening.dismissed.
"""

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


def init_dismissed_roles(db_url: str = None):
    """Compatibility wrapper calling seed_dismissed_roles_from_posts."""
    seed_dismissed_roles_from_posts(db_url)


__all__ = [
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
    "init_dismissed_roles",
]
