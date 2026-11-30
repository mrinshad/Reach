"""Backward compatibility shim for activity logs.

Redirects directly to canonical implementation in reach.track.activity.
"""

from reach.track.activity import (
    create_activity_log,
    update_activity_log_progress,
    finish_activity_log,
    get_activity_logs,
    get_activity_log_by_id,
    clear_activity_logs,
    delete_activity_log,
    delete_activity_logs_batch,
    reset_activity_log_for_retry,
    cleanup_orphaned_running_logs,
    get_activity_log_counts,
    get_task_timing_benchmarks,
    backfill_historical_task_counts,
)

__all__ = [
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
]
