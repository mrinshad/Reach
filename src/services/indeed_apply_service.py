"""Backward-compatibility shim for reach.apply.indeed_apply & reach.sources.indeed."""

from reach.apply.indeed_apply import (
    harvest_jd_text_and_emails,
    detect_indeed_closed_or_404,
    detect_indeed_apply_button,
    execute_indeed_apply,
    run_indeed_apply_crawler,
    apply_to_single_indeed_post,
    apply_to_batch_indeed_posts,
)
from reach.apply.easy_apply import human_sleep
from reach.sources.indeed import (
    INDEED_BASE_URL,
    INDEED_IN_BASE_URL,
    build_indeed_search_url,
    is_job_title_relevant,
    detect_cloudflare_challenge,
    handle_cloudflare_or_captcha_pause,
    wait_for_indeed_job_cards_loaded,
    extract_indeed_job_card_metadata,
)

__all__ = [
    "INDEED_BASE_URL",
    "INDEED_IN_BASE_URL",
    "build_indeed_search_url",
    "is_job_title_relevant",
    "human_sleep",
    "detect_cloudflare_challenge",
    "handle_cloudflare_or_captcha_pause",
    "wait_for_indeed_job_cards_loaded",
    "extract_indeed_job_card_metadata",
    "harvest_jd_text_and_emails",
    "detect_indeed_closed_or_404",
    "detect_indeed_apply_button",
    "execute_indeed_apply",
    "run_indeed_apply_crawler",
    "apply_to_single_indeed_post",
    "apply_to_batch_indeed_posts",
]
