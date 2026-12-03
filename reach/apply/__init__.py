"""
Apply stage module for Reach (Easy Apply, Form Filler, Screening Modal, Rate Limit).
"""

from reach.apply.form_filler import (
    resolve_field_value,
    fill_text_field,
    fill_numeric_field,
    select_dropdown,
    select_radio,
    check_checkbox,
    upload_resume,
    fill_contact_info,
    safe_click_button,
    is_submission_confirmed,
)
from reach.apply.rate_limit import (
    check_linkedin_rate_limit,
    is_cooldown_active,
    get_rate_limit_safeguard_status,
    reset_rate_limit_safeguard,
    record_rate_limit_pause,
    compute_and_record_rate_limit_pause,
)
from reach.apply.screening_modal import (
    inspect_easy_apply_modal,
    detect_closed_job_reason,
    detect_already_applied,
    dismiss_easy_apply_modal,
    handle_screening_form_step,
)
from reach.apply.easy_apply import (
    COMMON_GEO_IDS,
    build_easy_apply_search_url,
    is_job_title_relevant,
    human_sleep,
    ensure_search_location,
    wait_for_job_cards_loaded,
    extract_all_search_job_cards,
    extract_job_card_metadata,
    run_easy_apply_crawler,
    upload_or_select_resume,
    execute_easy_apply,
    apply_to_single_easy_apply_post,
    apply_to_batch_easy_apply_posts,
)

__all__ = [
    # form_filler
    "resolve_field_value",
    "fill_text_field",
    "fill_numeric_field",
    "select_dropdown",
    "select_radio",
    "check_checkbox",
    "upload_resume",
    "fill_contact_info",
    "safe_click_button",
    "is_submission_confirmed",
    # rate_limit
    "check_linkedin_rate_limit",
    "is_cooldown_active",
    "get_rate_limit_safeguard_status",
    "reset_rate_limit_safeguard",
    "record_rate_limit_pause",
    "compute_and_record_rate_limit_pause",
    # screening_modal
    "inspect_easy_apply_modal",
    "detect_closed_job_reason",
    "detect_already_applied",
    "dismiss_easy_apply_modal",
    "handle_screening_form_step",
    # easy_apply
    "COMMON_GEO_IDS",
    "build_easy_apply_search_url",
    "is_job_title_relevant",
    "human_sleep",
    "ensure_search_location",
    "wait_for_job_cards_loaded",
    "extract_all_search_job_cards",
    "extract_job_card_metadata",
    "run_easy_apply_crawler",
    "upload_or_select_resume",
    "execute_easy_apply",
    "apply_to_single_easy_apply_post",
    "apply_to_batch_easy_apply_posts",
]
