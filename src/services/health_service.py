"""Backward compatibility shim for health service.

Redirects directly to canonical implementation in reach.track.health.
"""

from reach.track.health import (
    check_firefox_session_cookies,
    check_database_health,
    get_system_health,
)

__all__ = [
    "check_firefox_session_cookies",
    "check_database_health",
    "get_system_health",
]
