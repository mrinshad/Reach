"""Backward-compatibility shim for reach.apply."""

from reach.sources.linkedin_jobs import (
    COMMON_GEO_IDS,
    build_easy_apply_search_url,
    ensure_search_location,
    wait_for_job_cards_loaded,
    extract_all_search_job_cards,
    extract_job_card_metadata,
)
from reach.apply.screening_modal import (
    inspect_easy_apply_modal,
    detect_closed_job_reason,
    detect_already_applied,
    dismiss_easy_apply_modal,
    handle_screening_form_step,
)
from reach.apply.rate_limit import (
    check_linkedin_rate_limit,
    is_cooldown_active,
)
from reach.apply.form_filler import (
    fill_contact_info,
    resolve_field_value,
    safe_click_button,
)
from reach.apply.easy_apply import (
    is_job_title_relevant,
    human_sleep,
    upload_or_select_resume,
    execute_easy_apply,
    run_easy_apply_crawler,
    apply_to_single_easy_apply_post,
    apply_to_batch_easy_apply_posts,
)

__all__ = [
    "COMMON_GEO_IDS",
    "build_easy_apply_search_url",
    "is_job_title_relevant",
    "human_sleep",
    "ensure_search_location",
    "wait_for_job_cards_loaded",
    "extract_all_search_job_cards",
    "extract_job_card_metadata",
    "inspect_easy_apply_modal",
    "check_linkedin_rate_limit",
    "detect_closed_job_reason",
    "detect_already_applied",
    "dismiss_easy_apply_modal",
    "fill_contact_info",
    "upload_or_select_resume",
    "resolve_field_value",
    "handle_screening_form_step",
    "safe_click_button",
    "execute_easy_apply",
    "run_easy_apply_crawler",
    "apply_to_single_easy_apply_post",
    "is_cooldown_active",
    "apply_to_batch_easy_apply_posts",
]
