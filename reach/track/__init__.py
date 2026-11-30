"""Reach Track Subsystem.

Consolidates all tracking, activity, and health indicators:
- Analytics & KPI calculations
- Automation task execution history (backed by tasks table)
- System dependency health probes
"""

from reach.track.activity import (
    backfill_historical_task_counts,
    cleanup_orphaned_running_logs,
    clear_activity_logs,
    create_activity_log,
    delete_activity_log,
    delete_activity_logs_batch,
    finish_activity_log,
    get_activity_log_by_id,
    get_activity_log_counts,
    get_activity_logs,
    get_task_timing_benchmarks,
    reset_activity_log_for_retry,
    update_activity_log_progress,
)
from reach.track.analytics import (
    get_analytics_summary,
    get_distinct_locations,
    get_distinct_rejection_reasons,
    get_rejection_reasons_with_counts,
    get_stats,
)
from reach.track.health import (
    check_database_health,
    check_firefox_session_cookies,
    get_system_health,
)

__all__ = [
    # Analytics
    "get_stats",
    "get_analytics_summary",
    "get_rejection_reasons_with_counts",
    "get_distinct_rejection_reasons",
    "get_distinct_locations",
    # Activity
    "create_activity_log",
    "update_activity_log_progress",
    "finish_activity_log",
    "get_activity_logs",
    "get_activity_log_by_id",
    "clear_activity_logs",
    "delete_activity_log",
    "delete_activity_logs_batch",
    "reset_activity_log_for_retry",
    "cleanup_orphaned_running_logs",
    "get_activity_log_counts",
    "get_task_timing_benchmarks",
    "backfill_historical_task_counts",
    # Health
    "check_firefox_session_cookies",
    "check_database_health",
    "get_system_health",
]
