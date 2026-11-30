"""
Unit tests for reach.outreach (ChatGPT writer, Gmail sender, limits/cooldown).
"""

import os
import pytest
from unittest.mock import MagicMock, patch

from reach.outreach.limits import (
    SEND_COOLDOWN_DAYS,
    MAX_DAILY_SEND_LIMIT,
    get_emails_sent_today,
    is_daily_limit_reached,
    get_pacing_delay,
    check_send_cooldown,
)
from reach.outreach.writer import (
    is_valid_email_draft,
    clean_email_body,
    parse_email_response,
    is_unsuitable_response,
    normalize_rejection_reason,
)
from reach.outreach.questions import (
    clean_chatgpt_answer,
    is_dont_know_response,
    is_unreasonable_response,
    is_chatgpt_error_response,
)
from reach.outreach.gmail import send_email_directly


def test_outreach_limits_defaults():
    assert SEND_COOLDOWN_DAYS == 30
    assert MAX_DAILY_SEND_LIMIT == 480
    delay = get_pacing_delay(min_sec=1.0, max_sec=2.0)
    assert 1.0 <= delay <= 2.0


def test_outreach_writer_email_validation():
    # Valid draft
    valid_body = (
        "Dear Hiring Manager,\n\n"
        "I am writing to express my strong interest in the Full Stack Developer role. "
        "With deep experience in TypeScript, React, and Python backend services, I have built "
        "scalable systems and high-performance APIs.\n\n"
        "Best regards,\nRinshad"
    )
    is_val, reason = is_valid_email_draft("Application for Full Stack Developer", valid_body)
    assert is_val is True
    assert reason == "Valid"

    # Reject empty subject
    is_val, reason = is_valid_email_draft("", valid_body)
    assert is_val is False

    # Reject UNSUITABLE_JD
    is_val, reason = is_valid_email_draft("UNSUITABLE_JD", "UNSUITABLE_JD - Seniority Mismatch")
    assert is_val is False

    # Reject prompt echo
    echo_body = (
        "Here is the tailored cold outreach application email for the candidate. "
        "Please let me know if you would like me to modify anything in this draft."
    )
    is_val, reason = is_valid_email_draft("Application", echo_body)
    assert is_val is False
    assert "prompt meta-instruction" in reason


def test_outreach_writer_parse_email_response():
    raw_response = (
        "Subject: Senior Full Stack Engineer Application\n\n"
        "Dear Recruiter,\n\n"
        "I am applying for the Senior Full Stack Engineer position at your company. "
        "Please find my resume attached for your consideration.\n\n"
        "Best regards,\n"
        "Rinshad\n"
        "+91 9876543210\n\n"
        "Send email\n"
        "Let me know if you would like me to adjust this."
    )
    subj, body = parse_email_response(raw_response)
    assert subj == "Senior Full Stack Engineer Application"
    assert "Dear Recruiter" in body
    assert "Rinshad" in body
    assert "+91 9876543210" in body
    # Canvas / commentary artifacts stripped
    assert "Send email" not in body
    assert "Let me know if you would like" not in body


def test_outreach_writer_unsuitable_response():
    assert is_unsuitable_response("UNSUITABLE_JD - Marketing Role") is True
    assert is_unsuitable_response("❌ Not suitable — Irrelevant tech stack") is True
    assert is_unsuitable_response("Recommendation: skip this one") is True
    assert is_unsuitable_response("Dear Hiring Manager, I am applying...") is False


def test_outreach_writer_taxonomy_normalization():
    norm = normalize_rejection_reason("UNSUITABLE_JD - Too high yoe required 10+ years")
    assert norm == "Experience Requirement Mismatch"

    norm_spam = normalize_rejection_reason("This is a scam post")
    assert norm_spam == "Potential Scam / Spam"


def test_outreach_question_answering_helpers():
    assert clean_chatgpt_answer("```\nYes\n```") == "Yes"
    assert clean_chatgpt_answer("Answer: 5 years.") == "5 years"
    assert is_dont_know_response("DONT_KNOW") is True
    assert is_dont_know_response("user_response_needed") is True
    assert is_dont_know_response("5 years") is False

    assert is_unreasonable_response("WTF - asking for passport scan") is True
    assert is_chatgpt_error_response("Something went wrong. Please try again.") is True


def test_gmail_send_directly_dry_run_safety():
    """In REACH_DRY_RUN=1 mode, send_email_directly MUST stop before Send and return True."""
    mock_page = MagicMock()
    mock_dialog = MagicMock()
    mock_page.locator.return_value.last = mock_dialog
    mock_dialog.count.return_value = 1
    mock_sub = MagicMock()
    mock_sub.count.return_value = 1
    mock_sub.input_value.return_value = "Test Subject"
    mock_dialog.locator.return_value.first = mock_sub

    with patch.dict(os.environ, {"REACH_DRY_RUN": "1"}):
        result = send_email_directly(mock_page)
        assert result is True
        # Verify send button was NOT clicked
        mock_dialog.locator.return_value.first.click.assert_not_called()
