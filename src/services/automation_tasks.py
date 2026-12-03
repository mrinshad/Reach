"""Backward-compatibility shim delegating to reach.core.queue and stage runners."""

from reach.core.queue import new_queue as task_manager, TaskQueue as TaskManager
from reach.outreach.runners import (
    run_chatgpt_batch,
    run_open_gmail_draft,
    run_send_single_draft,
    run_send_batch_drafts,
)
from reach.sources.runners import (
    SCRAPER_REGISTRY,
    get_registered_scrapers,
    run_scraper_by_source,
    run_scraper_subprocess_with_timeout,
    run_infopark_scraper,
    run_linkedin_scraper,
    run_linkedin_easy_apply_scraper,
    run_indeed_apply_scraper,
)
from reach.apply.runners import (
    run_single_easy_apply,
    run_batch_easy_apply,
    run_single_indeed_apply,
    run_batch_indeed_apply,
)
from reach.track.health import run_interactive_login

__all__ = [
    "task_manager",
    "TaskManager",
    "SCRAPER_REGISTRY",
    "get_registered_scrapers",
    "run_scraper_by_source",
    "run_scraper_subprocess_with_timeout",
    "run_infopark_scraper",
    "run_linkedin_scraper",
    "run_linkedin_easy_apply_scraper",
    "run_indeed_apply_scraper",
    "run_chatgpt_batch",
    "run_open_gmail_draft",
    "run_send_single_draft",
    "run_send_batch_drafts",
    "run_single_easy_apply",
    "run_batch_easy_apply",
    "run_single_indeed_apply",
    "run_batch_indeed_apply",
    "run_interactive_login",
]
