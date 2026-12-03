"""Backward-compatibility shim for reach.track.timing."""

from reach.track.timing import (
    DEFAULT_TASK_BASELINES,
    get_cached_benchmarks,
    resolve_task_benchmark_key,
    format_time_estimate,
    format_duration_short,
    compute_task_timing_estimate,
    estimate_queued_task,
)

__all__ = [
    "DEFAULT_TASK_BASELINES",
    "get_cached_benchmarks",
    "resolve_task_benchmark_key",
    "format_time_estimate",
    "format_duration_short",
    "compute_task_timing_estimate",
    "estimate_queued_task",
]
