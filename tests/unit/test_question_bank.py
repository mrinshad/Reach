"""
Unit tests for reach.apply.question_bank (Step 4.6).
Verifies DB-first pending question answering leaves existing answers untouched.
"""

from unittest.mock import MagicMock, patch
import pytest

from reach.apply.question_bank import (
    answer_pending_questions,
    fetch_pending_questions,
    match_option_to_answer,
    upsert_screening_question,
)
from reach.core.db import get_connection


def test_match_option_to_answer_variants():
    assert match_option_to_answer("Yes", ["Yes", "No"]) == "Yes"
    assert match_option_to_answer("3", ["0-1 years", "2-4 years", "5+ years"], "Years of experience") == "2-4 years"
    assert match_option_to_answer("Immediate", ["Yes", "No"], "Notice period") == "Yes"
    assert match_option_to_answer("no experience", ["No experience", "1-2 years"], "Years") == "No experience"


def test_answer_pending_questions_preserves_existing_answers():
    """
    Create 5 pending questions + 2 already answered questions (plus snapshot existing answered count),
    run answer_pending_questions, and verify all existing answers remain untouched.
    """
    prefix = "__test_step46_q_"
    pending_prompts = [
        f"{prefix}pending_1 Have you built FastAPI services?",
        f"{prefix}pending_2 Do you work with TypeScript?",
        f"{prefix}pending_3 Willing to relocate to Kochi?",
        f"{prefix}pending_4 Share your passport scan?",
        f"{prefix}pending_5 Notice period less than 30 days?",
    ]
    answered_prompts = [
        (f"{prefix}answered_1 What is your phone number?", "9895612423"),
        (f"{prefix}answered_2 What is your primary stack?", "React and Python"),
    ]

    created_ids = []
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT id, answer FROM screening_questions WHERE status = 'ANSWERED' ORDER BY id;")
            existing_answered_snapshot = cur.fetchall()

    try:
        for p in pending_prompts:
            res = upsert_screening_question(p, sample_job="Unit Test Job", status="PENDING")
            created_ids.append(res["id"])
        for p, a in answered_prompts:
            res = upsert_screening_question(p, answer=a, sample_job="Unit Test Job", status="ANSWERED")
            created_ids.append(res["id"])

        def fake_send_question(page, question_text, options=None, logger=print):
            if "pending_4" in question_text:
                return None, "WTF"
            if "pending_3" in question_text:
                return None, "DONT_KNOW"
            return "Yes", "OK"

        mock_ctx = MagicMock()
        mock_page = MagicMock()
        mock_page.is_closed.return_value = False
        mock_ctx.pages = [mock_page]

        with patch("reach.apply.question_bank.sync_playwright") as mock_pw:
            mock_pw.return_value.__enter__.return_value = MagicMock()
            with patch("reach.apply.question_bank.launch_browser_context", return_value=mock_ctx):
                with patch("reach.apply.question_bank.navigate_to_conversation"):
                    with patch("reach.apply.question_bank.dismiss_chatgpt_overlays"):
                        with patch("reach.apply.question_bank.send_question_and_get_answer", side_effect=fake_send_question) as mock_send:
                            summary = answer_pending_questions(
                                question_ids=created_ids,
                                headless=True,
                                delay=0.0,
                            )

        # Ensure only the 5 pending questions were queried, never the 2 already-answered ones
        assert mock_send.call_count == 5
        assert summary["total"] == 5
        assert summary["answered"] == 3
        assert summary["dont_know"] == 1
        assert summary["unreasonable"] == 1

        # Verify DB states
        with get_connection() as conn:
            with conn.cursor() as cur:
                for p, expected_ans in answered_prompts:
                    cur.execute("SELECT status, answer FROM screening_questions WHERE question_text = %s;", (p,))
                    row = cur.fetchone()
                    assert row == ("ANSWERED", expected_ans)

                cur.execute("SELECT status, answer FROM screening_questions WHERE question_text = %s;", (pending_prompts[0],))
                assert cur.fetchone() == ("AI_SUGGESTED", "Yes")

                cur.execute("SELECT status FROM screening_questions WHERE question_text = %s;", (pending_prompts[2],))
                assert cur.fetchone() == ("PENDING",)

                cur.execute("SELECT status FROM screening_questions WHERE question_text = %s;", (pending_prompts[3],))
                assert cur.fetchone() == ("UNREASONABLE",)

                # Verify all pre-existing ANSWERED rows outside this test are untouched
                cur.execute(
                    "SELECT id, answer FROM screening_questions WHERE status = 'ANSWERED' AND question_text NOT LIKE %s ORDER BY id;",
                    (f"{prefix}%",),
                )
                assert cur.fetchall() == existing_answered_snapshot
    finally:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM screening_questions WHERE question_text LIKE %s;", (f"{prefix}%",))
            conn.commit()
