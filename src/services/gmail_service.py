"""Backward-compatibility shim for reach.outreach.gmail."""

from reach.outreach.gmail import (
    GMAIL_INBOX_URL,
    navigate_to_gmail,
    discard_open_compose_dialogs,
    populate_email_draft,
    send_email_directly,
)

__all__ = [
    "GMAIL_INBOX_URL",
    "navigate_to_gmail",
    "discard_open_compose_dialogs",
    "populate_email_draft",
    "send_email_directly",
]
