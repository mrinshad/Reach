"""
Outreach module for Reach: ChatGPT email generation, Gmail compose & direct dispatch,
screening question answering, and 30-day recipient cooldown / daily send limits / pacing.
"""

from reach.outreach.limits import (
    SEND_COOLDOWN_DAYS,
    MAX_DAILY_SEND_LIMIT,
    DEFAULT_MIN_PACING,
    DEFAULT_MAX_PACING,
    get_recently_sent_recipients,
    check_send_cooldown,
    get_emails_sent_today,
    is_daily_limit_reached,
    get_pacing_delay,
    apply_pacing_pause,
)

from reach.outreach.gmail import (
    GMAIL_INBOX_URL,
    navigate_to_gmail,
    discard_open_compose_dialogs,
    populate_email_draft,
    send_email_directly,
)

from reach.outreach.chatgpt import (
    DEFAULT_CHATGPT_QUESTION_URL,
    PROMPT_BOX_SELECTOR,
    SEND_BTN_SELECTOR,
    ASSISTANT_MSG_SELECTOR,
    get_default_chatgpt_url,
    get_chatgpt_question_url,
    get_custom_gpt_base_url,
    dismiss_chatgpt_overlays,
    is_chatgpt_conversation_limit,
    rotate_to_new_chatgpt_conversation,
    navigate_to_conversation,
    _send_prompt_and_wait_response,
)

from reach.outreach.writer import (
    PROMPT_LEAK_PHRASES,
    EXPERIENCE_OVERRIDE_DIRECTIVE,
    is_valid_email_draft,
    is_unsuitable_response,
    clean_email_body,
    parse_email_response,
    is_direct_hiring_post,
    normalize_rejection_reason,
    extract_unsuitable_reason,
    send_jd_and_get_email,
    send_followup_and_get_email,
)

from reach.outreach.questions import (
    clean_chatgpt_answer,
    is_dont_know_response,
    is_unreasonable_response,
    is_chatgpt_error_response,
    is_user_response_needed,
    send_question_and_get_answer,
    ask_chatgpt_for_question_answer,
    ask_chatgpt_for_reason_for_applying,
)

__all__ = [
    # limits
    "SEND_COOLDOWN_DAYS",
    "MAX_DAILY_SEND_LIMIT",
    "DEFAULT_MIN_PACING",
    "DEFAULT_MAX_PACING",
    "get_recently_sent_recipients",
    "check_send_cooldown",
    "get_emails_sent_today",
    "is_daily_limit_reached",
    "get_pacing_delay",
    "apply_pacing_pause",
    # gmail
    "GMAIL_INBOX_URL",
    "navigate_to_gmail",
    "discard_open_compose_dialogs",
    "populate_email_draft",
    "send_email_directly",
    # chatgpt
    "DEFAULT_CHATGPT_QUESTION_URL",
    "PROMPT_BOX_SELECTOR",
    "SEND_BTN_SELECTOR",
    "ASSISTANT_MSG_SELECTOR",
    "get_default_chatgpt_url",
    "get_chatgpt_question_url",
    "get_custom_gpt_base_url",
    "dismiss_chatgpt_overlays",
    "is_chatgpt_conversation_limit",
    "rotate_to_new_chatgpt_conversation",
    "navigate_to_conversation",
    "_send_prompt_and_wait_response",
    # writer
    "PROMPT_LEAK_PHRASES",
    "EXPERIENCE_OVERRIDE_DIRECTIVE",
    "is_valid_email_draft",
    "is_unsuitable_response",
    "clean_email_body",
    "parse_email_response",
    "is_direct_hiring_post",
    "normalize_rejection_reason",
    "extract_unsuitable_reason",
    "send_jd_and_get_email",
    "send_followup_and_get_email",
    # questions
    "clean_chatgpt_answer",
    "is_dont_know_response",
    "is_unreasonable_response",
    "is_chatgpt_error_response",
    "is_user_response_needed",
    "send_question_and_get_answer",
    "ask_chatgpt_for_question_answer",
    "ask_chatgpt_for_reason_for_applying",
]
