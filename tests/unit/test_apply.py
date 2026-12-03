"""
Unit tests for reach.apply (Form filler, Screening Modal, Rate Limit, and Easy Apply dry-run).
"""

import os
from pathlib import Path
import pytest
from unittest.mock import MagicMock, patch
from playwright.sync_api import sync_playwright

from reach.apply.form_filler import (
    check_checkbox,
    check_checkbox_group,
    fill_numeric_field,
    fill_text_field,
    resolve_field_value,
    safe_click_button,
    select_dropdown,
    select_radio,
    is_submission_confirmed,
)
from reach.apply.rate_limit import (
    check_linkedin_rate_limit,
    is_cooldown_active,
    get_rate_limit_safeguard_status,
    reset_rate_limit_safeguard,
    record_rate_limit_pause,
)
from reach.apply.screening_modal import (
    inspect_easy_apply_modal,
    detect_closed_job_reason,
    detect_already_applied,
    dismiss_easy_apply_modal,
    handle_screening_form_step,
)
from reach.apply.easy_apply import execute_easy_apply

FIXTURES_HTML_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "html"


@pytest.fixture(scope="module")
def browser_page():
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page()
        yield page
        browser.close()


def test_form_filler_resolve_field_value():
    # Phone number
    assert resolve_field_value("Mobile phone number", "9895612423") == "9895612423"
    assert resolve_field_value("Contact number", "+91 98956 12423") == "9895612423"
    assert resolve_field_value("Phone", "", is_dummy_mode=True) == "9895612423"

    # Postal code
    assert resolve_field_value("Postal code", "676505") == "676505"
    assert resolve_field_value("Zip code", "", is_dummy_mode=True) == "676505"

    # Years of experience (clamped 0..30)
    assert resolve_field_value("How many years of Python experience?", "5 years") == "5"
    assert resolve_field_value("Years of experience with React", "no experience") == "0"
    assert resolve_field_value("Years of experience", "45") == "30"
    assert resolve_field_value("Years of experience", "", is_dummy_mode=True) == "2"

    # Notice period
    assert resolve_field_value("Notice period in days", "30 days") == "30"
    assert resolve_field_value("Notice period", "immediate") == "0"

    # URL
    assert resolve_field_value("LinkedIn profile URL", "https://linkedin.com/in/rinshad") == "https://linkedin.com/in/rinshad"
    assert resolve_field_value("GitHub URL", "", is_dummy_mode=True) == "https://github.com/mrinshad"


def test_form_filler_widget_helpers(browser_page):
    """Exercise shared DOM widget helpers (text, numeric, select, radio, checkbox)."""
    html = """
    <form>
      <input id="txt" type="text" />
      <input id="num" type="number" />
      <select id="sel">
        <option value="">Select</option>
        <option value="yes">Yes</option>
        <option value="no">No</option>
      </select>
      <fieldset id="rad">
        <legend>Work authorized?</legend>
        <input type="radio" id="r1" name="auth" value="Yes" /><label for="r1">Yes</label>
        <input type="radio" id="r2" name="auth" value="No" /><label for="r2">No</label>
      </fieldset>
      <fieldset id="cbg">
        <legend>Languages</legend>
        <input type="checkbox" id="c1" value="Python" /><label for="c1">Python</label>
        <input type="checkbox" id="c2" value="Go" /><label for="c2">Go</label>
      </fieldset>
      <input type="checkbox" id="tos" />
    </form>
    """
    browser_page.set_content(html)

    assert fill_text_field(browser_page.locator("#txt"), "Kochi", delay_ms=0) is True
    assert browser_page.locator("#txt").input_value() == "Kochi"

    assert fill_numeric_field(browser_page.locator("#num"), "45 years", max_val=10) is True
    assert browser_page.locator("#num").input_value() == "10"

    assert select_dropdown(browser_page.locator("#sel"), "Yes", ["Yes", "No"], prompt="Auth?") == "Yes"
    assert browser_page.locator("#sel").input_value() == "yes"

    assert select_radio(browser_page.locator("#rad"), "Yes", ["Yes", "No"], prompt="Work authorized?") == "Yes"
    assert browser_page.locator("#r1").is_checked() is True

    checked = check_checkbox_group(browser_page.locator("#cbg"), "Python", ["Python", "Go"], prompt="Languages")
    assert checked == ["Python"]
    assert browser_page.locator("#c1").is_checked() is True
    assert browser_page.locator("#c2").is_checked() is False

    assert check_checkbox(browser_page.locator("#tos"), check=True) is True
    assert browser_page.locator("#tos").is_checked() is True


def test_indeed_crawler_wrapper_forwards_keywords():
    """Verify run_indeed_apply_crawler forwards `keywords` (not `query`) to scrape_indeed_jobs."""
    from reach.apply.indeed_apply import run_indeed_apply_crawler

    with patch("reach.apply.indeed_apply.scrape_indeed_jobs", return_value={"discovered": 3}) as mock_scrape:
        res = run_indeed_apply_crawler(
            keywords="Python Engineer",
            location="Kochi",
            time_filter="7d",
            cycles=2,
            max_jobs=15,
            pacing="slow",
            auto_apply=True,
        )
    mock_scrape.assert_called_once_with(
        keywords="Python Engineer",
        location="Kochi",
        time_filter="7d",
        cycles=2,
        max_jobs=15,
        pacing="slow",
        auto_apply=True,
        task_manager=None,
    )
    assert res["success"] is True
    assert res["discovered"] == 3


def test_rate_limit_status_and_detection(browser_page):
    from reach.core.config import get_setting, set_setting
    orig_until = get_setting("easy_apply_paused_until", "0")
    orig_reason = get_setting("easy_apply_safeguard_reason", "")
    orig_type = get_setting("easy_apply_limit_type", "fast_pace")
    try:
        # Fast pace warning detection
        html_fast = "<div role='dialog'><h2>Applying at a fast pace</h2><p>We briefly paused easy apply.</p></div>"
        browser_page.set_content(html_fast)
        msg = check_linkedin_rate_limit(browser_page)
        assert msg is not None
        assert "fast pace" in msg.lower()

        # Daily limit warning detection
        html_daily = "<div role='dialog'><h2>You reached today's easy apply limit</h2></div>"
        browser_page.set_content(html_daily)
        msg = check_linkedin_rate_limit(browser_page)
        assert msg is not None
        assert "limit" in msg.lower()

        # Clean status reset
        reset_rate_limit_safeguard()
        status = get_rate_limit_safeguard_status()
        assert status["is_paused"] is False
        assert is_cooldown_active() is False
    finally:
        set_setting("easy_apply_paused_until", str(orig_until))
        set_setting("easy_apply_safeguard_reason", str(orig_reason))
        set_setting("easy_apply_limit_type", str(orig_type))


def test_screening_modal_inspection_on_fixture(browser_page):
    html = (FIXTURES_HTML_DIR / "linkedin_easy_apply_step1.html").read_text(encoding="utf-8")
    browser_page.set_content(html)

    info = inspect_easy_apply_modal(browser_page)
    assert info["has_modal"] is True
    # Basic contact fields are found
    assert any("phone" in q.lower() or "mobile" in q.lower() for q in info["questions"])


def test_screening_modal_handle_step_and_questions_landing(browser_page):
    """Verify known questions auto-fill and new unanswered questions land in screening_questions."""
    from reach.core.db import get_connection
    html = (FIXTURES_HTML_DIR / "linkedin_easy_apply_step2.html").read_text(encoding="utf-8")
    browser_page.set_content(html)

    with patch("reach.apply.screening_modal.ask_chatgpt_for_question_answer", return_value=(None, "DONT_KNOW")):
        result = handle_screening_form_step(
            browser_page, job_label="Test Engineer Job", fill_dummies_to_advance=True
        )
    assert result["can_proceed"] is True
    assert len(result["answered"]) >= 2

    # Verify a brand-new unanswered question lands in screening_questions table
    unique_q = "Do you hold an active Reach Stage4 Test Certification XYZ999?"
    html_new = f"""
    <div role="dialog">
      <label for="q_new_test">{unique_q}</label>
      <input id="q_new_test" type="text" />
    </div>
    """
    browser_page.set_content(html_new)
    try:
        with patch("reach.apply.screening_modal.ask_chatgpt_for_question_answer", return_value=(None, "DONT_KNOW")):
            res2 = handle_screening_form_step(browser_page, job_label="Test Engineer Job", fill_dummies_to_advance=True)
        assert unique_q in res2["unanswered"]
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT status FROM screening_questions WHERE question_text = %s;", (unique_q,))
                row = cur.fetchone()
                assert row is not None
                assert row[0] == "PENDING"
    finally:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM screening_questions WHERE question_text = %s;", (unique_q,))
            conn.commit()


def test_easy_apply_dry_run_safety():
    """Verify REACH_DRY_RUN stops before Submit."""
    mock_page = MagicMock()
    mock_apply_btn = MagicMock()
    mock_apply_btn.count.return_value = 1
    mock_apply_btn.is_visible.return_value = True

    mock_submit_btn = MagicMock()
    mock_submit_btn.count.return_value = 1
    mock_submit_btn.is_visible.return_value = True

    # Setup page locators
    def mock_locator(sel):
        loc = MagicMock()
        if "Submit" in sel:
            loc.first = mock_submit_btn
            loc.count.return_value = 1
            loc.is_visible.return_value = True
        elif "Easy Apply" in sel:
            loc.first = mock_apply_btn
            loc.count.return_value = 1
            loc.is_visible.return_value = True
        else:
            loc.count.return_value = 0
            loc.is_visible.return_value = False
            loc.all.return_value = []
        return loc

    mock_page.locator.side_effect = mock_locator
    mock_page.wait_for_selector.return_value = True

    with patch.dict(os.environ, {"REACH_DRY_RUN": "1"}):
        with patch("reach.apply.easy_apply.check_linkedin_rate_limit", return_value=None):
            with patch("reach.apply.easy_apply.detect_already_applied", return_value=None):
                with patch("reach.apply.easy_apply.detect_closed_job_reason", return_value=None):
                    with patch("reach.apply.easy_apply.safe_click_button", return_value=True):
                        with patch("reach.apply.easy_apply.handle_screening_form_step", return_value={"answered": [], "unanswered": []}):
                            status, detail = execute_easy_apply(
                                mock_page, "https://www.linkedin.com/jobs/view/12345678/", None
                            )
                            assert status == "APPLIED"
                            assert "Dry run" in detail
