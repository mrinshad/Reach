"""Backward compatibility shim for analytics.

Redirects directly to canonical implementation in reach.track.analytics.
"""

from reach.track.analytics import (
    get_rejection_reasons_with_counts,
    get_distinct_rejection_reasons,
    get_distinct_locations,
    get_stats,
    get_analytics_summary,
)

__all__ = [
    "get_rejection_reasons_with_counts",
    "get_distinct_rejection_reasons",
    "get_distinct_locations",
    "get_stats",
    "get_analytics_summary",
]
