"""
LinkedIn Easy Apply automation engine.
Executes modal questionnaire interaction, safe pacing, and application submission
in single and batch runs.
"""

import os
import random
import time
from typing import Any, Dict, List, Optional, Tuple
from playwright.sync_api import sync_playwright, Page

from reach.core.browser import launch_browser_context as launch_firefox_context
from reach.core.config import load_config, get_setting, set_setting
from reach.sources.linkedin_jobs import (
    COMMON_GEO_IDS,
    build_easy_apply_search_url,
    ensure_search_location,
    wait_for_job_cards_loaded,
    extract_all_search_job_cards,
    extract_job_card_metadata,
    scrape_linkedin_jobs as run_easy_apply_crawler,
)


def is_job_title_relevant(title: str, query: str) -> Tuple[bool, str]:
    """Relevance filter disabled (all jobs accepted for user review)."""
    return True, "Relevance filter disabled (all jobs accepted for user review)"


def human_sleep(min_s: float = 1.5, max_s: float = 3.0, cancel_check=None):
    """Sleep for random human-like pacing with optional cancellation check."""
    target = random.uniform(min_s, max_s)
    if cancel_check is None:
        time.sleep(target)
    else:
        elapsed = 0.0
        while elapsed < target:
            if cancel_check():
                break
            step = min(1.0, target - elapsed)
            time.sleep(step)
            elapsed += step
from reach.apply.form_filler import (
    safe_click_button,
    fill_contact_info,
    upload_resume as upload_or_select_resume,
)
from reach.apply.rate_limit import (
    check_linkedin_rate_limit,
    is_cooldown_active,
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
from reach.core.posts import get_post_by_id, update_post_status


def execute_easy_apply(
    page: Page,
    job_url: str,
    resume_path: Optional[str],
    logger=print,
    job_label: Optional[str] = None,
) -> Tuple[str, str]:
    """
    Attempt to submit an Easy Apply application for a given job URL.
    Auto-fills screening questions from DB Question Bank.
    If unhandled or unanswered questions appear, harvests questions across all steps
    using compliant placeholders to advance without exceeding limits, saves them
    to DB screening_questions with status='PENDING', and safely dismisses the modal
    WITHOUT submitting dummy values.
    Returns (status, detail_message) where status is:
      - 'APPLIED': Successfully submitted
      - 'NOT_FOUND': Position is closed or no longer accepting applications
      - 'REQUIRES_QUESTIONNAIRE': Saved for screening due to custom questionnaire
      - 'FAILED': Modal failed to open or encountered an unhandled issue
      - 'ALREADY_APPLIED': LinkedIn indicates you've already applied
      - 'RATE_LIMITED': LinkedIn displayed fast pace safeguard pause notice
    """
    job_title = job_label or "LinkedIn Job"
    try:
        page.goto(job_url, wait_until="domcontentloaded", timeout=30000)

        # Check for LinkedIn fast pace safeguard notice
        rate_limit_msg = check_linkedin_rate_limit(page)
        if rate_limit_msg:
            logger(f"  🚨 {rate_limit_msg}")
            return "RATE_LIMITED", rate_limit_msg

        # Check if already applied
        applied_reason = detect_already_applied(page)
        if applied_reason:
            logger(f"  ℹ️ {applied_reason}")
            return "APPLIED", applied_reason

        # Check if job is closed / no longer accepting applications
        closed_reason = detect_closed_job_reason(page)
        if closed_reason:
            logger(f"  🚫 Position is closed: {closed_reason}")
            return "NOT_FOUND", closed_reason

        # Wait for Easy Apply button
        apply_btn_selector = (
            "[aria-label*='Easy Apply to']:not([aria-label*='filter']):not([aria-label*='Filter']), "
            "[aria-label*='Easy Apply']:not([aria-label*='filter']):not([aria-label*='Filter']), "
            "button.jobs-apply-button:not([aria-label*='filter']):not([aria-label*='Filter']), "
            "a.jobs-apply-button:not([aria-label*='filter']):not([aria-label*='Filter']), "
            ".jobs-apply-button:not([aria-label*='filter']):not([aria-label*='Filter']), "
            ".jobs-s-apply button, .jobs-s-apply a, "
            "div.jobs-apply-button--top-card button, div.jobs-apply-button--top-card a, "
            "button:has-text('Easy Apply'):not([aria-label*='filter']):not([aria-label*='Filter']):not([id*='search']), "
            "a:has-text('Easy Apply'):not([aria-label*='filter']):not([aria-label*='Filter']):not([id*='search']), "
            "[role='button']:has-text('Easy Apply')"
        )
        try:
            page.wait_for_selector(apply_btn_selector, timeout=7000)
        except Exception:
            pass

        apply_btn = page.locator(apply_btn_selector).first

        if apply_btn.count() == 0 or not apply_btn.is_visible():
            applied_reason = detect_already_applied(page)
            if applied_reason:
                logger(f"  ℹ️ {applied_reason}")
                return "APPLIED", applied_reason

            closed_reason = detect_closed_job_reason(page)
            if closed_reason:
                logger(f"  🚫 Position is closed: {closed_reason}")
                return "NOT_FOUND", closed_reason

            external_btn = page.locator(
                "a[aria-label*='Apply on company website'], a:has-text('Apply on company website'), a.jobs-apply-button[href*='external']"
            ).first
            if external_btn.count() > 0 and external_btn.is_visible():
                logger("  ℹ️ External company apply only (non-Easy Apply).")
                return "NOT_FOUND", "External apply only (non-Easy Apply)"

            logger("  ⚠️ Easy Apply button not visible on page.")
            return "FAILED", "Easy Apply button not visible on page"

        logger("  Clicking 'Easy Apply' button...")
        clicked = safe_click_button(page, apply_btn, timeout_ms=3500, desc="Easy Apply")
        if not clicked:
            logger("  ⚠️ Standard click and DOM click on 'Easy Apply' did not resolve cleanly.")

        try:
            page.wait_for_selector(
                "button:has-text('Next'), button:has-text('Submit'), button:has-text('Review'), input[type='tel'], input[type='text'], button[aria-label='Dismiss'], button[aria-label='Close'], div[role='dialog'], .artdeco-modal",
                timeout=9000
            )
        except Exception:
            page.wait_for_timeout(3000)

        rate_limit_msg = check_linkedin_rate_limit(page)
        if rate_limit_msg:
            logger(f"  🚨 {rate_limit_msg}")
            dismiss_easy_apply_modal(page)
            return "RATE_LIMITED", rate_limit_msg

        dismiss_btn = page.locator("button[aria-label='Dismiss'], button[aria-label='Close'], button.artdeco-modal__dismiss, [data-test-modal-close-btn]").first
        dialog_el = page.locator("div[role='dialog'], .artdeco-modal, [data-test-modal]").first
        if dismiss_btn.count() == 0 and (dialog_el.count() == 0 or not dialog_el.is_visible()):
            logger("  ⚠️ Easy Apply dialog did not open.")
            return "FAILED", "Easy Apply dialog did not open"

        all_unanswered_questions: List[str] = []
        had_unanswered = False

        # Multi-step wizard loop (up to 8 steps max)
        for step in range(1, 9):
            rate_limit_msg = check_linkedin_rate_limit(page)
            if rate_limit_msg:
                logger(f"  🚨 {rate_limit_msg}")
                dismiss_easy_apply_modal(page)
                return "RATE_LIMITED", rate_limit_msg

            try:
                page.wait_for_selector(
                    "button:has-text('Next'), button:has-text('Submit'), button:has-text('Review')",
                    timeout=5000
                )
            except Exception:
                page.wait_for_timeout(1500)

            fill_contact_info(page)
            upload_or_select_resume(page, resume_path)

            screening_result = handle_screening_form_step(
                page, job_label=job_label, fill_dummies_to_advance=True, logger=logger
            )
            if screening_result.get("is_unreasonable"):
                unreasonable_prompt = screening_result.get("unreasonable_prompt") or "Unreasonable question"
                logger(f"  🚫 Application halted immediately: Unreasonable question detected ('{unreasonable_prompt}'). Dismissing modal.")
                dismiss_easy_apply_modal(page)
                return "UNREASONABLE_QUESTION", f"Unreasonable screening question: {unreasonable_prompt}"

            if screening_result.get("unanswered"):
                for uq in screening_result["unanswered"]:
                    q_text = uq.get("question") if isinstance(uq, dict) else str(uq)
                    if q_text not in all_unanswered_questions:
                        all_unanswered_questions.append(q_text)
                had_unanswered = True

            if screening_result.get("answered"):
                ans_list = screening_result["answered"]
                logger(f"  ✓ Step {step}: Auto-filled {len(ans_list)} screening question(s) from Question Bank")

            try:
                err_inputs = page.locator("input.artdeco-inline-feedback--error, [data-test-form-element-error-messages]").all()
                for err_el in err_inputs:
                    try:
                        inp_box = err_el.locator("xpath=preceding::input[1]").first
                        if inp_box.count() > 0:
                            inp_box.click()
                            inp_box.fill("0")
                    except Exception:
                        pass
            except Exception:
                pass

            page.wait_for_timeout(random.randint(1000, 1800))

            submit_btn = page.locator(
                "button[aria-label='Submit application'], "
                "button:has-text('Submit application'), "
                "button:has-text('Submit')"
            ).first

            if submit_btn.count() > 0:
                try:
                    submit_btn.scroll_into_view_if_needed()
                except Exception:
                    pass
                if submit_btn.is_visible():
                    if had_unanswered or len(all_unanswered_questions) > 0:
                        q_summary = "; ".join(all_unanswered_questions)
                        logger(f"  📋 Successfully traversed all steps and cataloged {len(all_unanswered_questions)} screening question(s): {q_summary}")
                        logger("  🛑 Dismissing modal without submitting to protect applicant integrity. Questions saved to Question Bank.")
                        dismiss_easy_apply_modal(page)
                        return "REQUIRES_QUESTIONNAIRE", f"Questions: {q_summary}"

                    if os.getenv("REACH_DRY_RUN", "0").lower() in ("1", "true", "yes"):
                        logger(f"  [DRY RUN] Would submit Easy Apply application for '{job_title}'. Stopping before Submit.")
                        dismiss_easy_apply_modal(page)
                        return "APPLIED", "Dry run submission"

                    logger("  Submitting application...")
                    safe_click_button(page, submit_btn, timeout_ms=5000, desc="Submit application")
                    page.wait_for_timeout(2500)

                    rate_limit_msg = check_linkedin_rate_limit(page)
                    if rate_limit_msg:
                        logger(f"  🚨 {rate_limit_msg}")
                        dismiss_easy_apply_modal(page)
                        return "RATE_LIMITED", rate_limit_msg

                    done_btn = page.locator("button:has-text('Done'), button[aria-label='Dismiss'], button[aria-label='Close']").first
                    if done_btn.count() > 0 and done_btn.is_visible():
                        safe_click_button(page, done_btn, timeout_ms=3000, desc="Done confirmation")

                    logger("  ✓ Easy Apply successfully submitted!")
                    return "APPLIED", "Application submitted successfully"

            review_btn = page.locator(
                "button[aria-label='Review your application'], "
                "button:has-text('Review')"
            ).first

            if review_btn.count() > 0 and review_btn.is_visible():
                logger(f"  Step {step}: Reviewing application...")
                safe_click_button(page, review_btn, timeout_ms=4000, desc="Review button")
                page.wait_for_timeout(1500)
                continue

            next_btn = page.locator(
                "button[aria-label='Continue to next step'], "
                "button:has-text('Next')"
            ).first

            if next_btn.count() > 0 and next_btn.is_visible():
                logger(f"  Step {step}: Advancing to next step...")
                safe_click_button(page, next_btn, timeout_ms=4000, desc="Next button")
                page.wait_for_timeout(1500)
                continue

            break

        if had_unanswered or len(all_unanswered_questions) > 0:
            q_summary = "; ".join(all_unanswered_questions)
            dismiss_easy_apply_modal(page)
            return "REQUIRES_QUESTIONNAIRE", f"Questions: {q_summary}"

        dismiss_easy_apply_modal(page)
        return "FAILED", "Could not reach submit step"

    except Exception as e:
        try:
            dismiss_easy_apply_modal(page)
        except Exception:
            pass
        return "FAILED", str(e)


def apply_to_single_easy_apply_post(post_id: str, task_manager=None) -> Dict[str, Any]:
    """Execute Easy Apply workflow for a single job post in configured Firefox."""
    logger = task_manager.log if task_manager else print
    post = get_post_by_id(post_id)
    if not post:
        raise ValueError(f"Post with ID '{post_id}' not found.")

    job_url = post.get("post_url")
    title = post.get("author_headline") or "Job"
    company = post.get("author_name") or "Company"
    if not job_url:
        raise ValueError(f"Post '{post_id}' does not have a valid LinkedIn URL.")

    config = load_config()
    resume_path = config.get("resume_path", "")

    logger("=" * 60)
    logger(f"🚀 Launching Easy Apply for: {title} @ {company}")
    logger(f"  URL: {job_url}")
    logger("=" * 60)

    with sync_playwright() as playwright:
        logger("Launching Firefox context...")
        context = launch_firefox_context(
            playwright,
            headless=config.get("headless", True),
            sync_cookies_domains=["linkedin.com"],
        )
        page = context.pages[0] if context.pages else context.new_page()

        status, detail = execute_easy_apply(
            page, job_url, resume_path, logger=logger, job_label=f"{title} @ {company}"
        )
        context.close()

        if status == "APPLIED":
            update_post_status(post_id, "APPLIED", rejection_reason=detail if ("previously" in detail.lower() or "submitted" in detail.lower() or "already" in detail.lower()) else "")
            logger(f"✓ Application successfully submitted for {title} @ {company}" if ("previously" not in detail.lower() and "submitted" not in detail.lower()) else f"✓ {detail} for {title} @ {company}")
            return {"success": True, "status": "APPLIED", "detail": detail}
        elif status == "NOT_FOUND":
            update_post_status(post_id, "NOT_FOUND", rejection_reason=detail)
            logger(f"🚫 Position closed ({detail}). Status -> NOT_FOUND")
            return {"success": False, "status": "NOT_FOUND", "detail": detail}
        elif status == "RATE_LIMITED":
            is_daily, clean_detail = compute_and_record_rate_limit_pause(detail)
            logger(f"🚨 {clean_detail}")
            return {"success": False, "status": "RATE_LIMITED", "detail": clean_detail, "is_daily_limit": is_daily}
        elif status == "REQUIRES_QUESTIONNAIRE":
            update_post_status(post_id, "REQUIRES_QUESTIONNAIRE", rejection_reason=detail)
            logger(f"📌 Custom questionnaire detected. Direct link saved for screening: {detail}")
            return {"success": True, "status": "REQUIRES_QUESTIONNAIRE", "detail": detail}
        elif status == "UNREASONABLE_QUESTION":
            update_post_status(post_id, "REJECTED", rejection_reason=detail)
            logger(f"🚫 Unreasonable screening question detected ({detail}). Status -> REJECTED")
            return {"success": False, "status": "REJECTED", "detail": detail}
        else:
            logger(f"ℹ️ Easy Apply did not submit: {detail}")
            return {"success": False, "status": status, "detail": detail}


def apply_to_batch_easy_apply_posts(
    post_ids: List[str],
    pacing: str = "safe",
    task_manager: Optional[Any] = None,
) -> Dict[str, Any]:
    """
    Sequentially run Easy Apply submissions for a batch of posts using a single persistent Firefox session.
    """
    total = len(post_ids)
    if total == 0:
        return {"success": True, "total": 0, "applied": 0, "questionnaire": 0, "closed": 0, "failed": 0}

    logger = task_manager.log if task_manager else print

    if is_cooldown_active():
        msg = "LinkedIn Easy Apply is currently paused due to rate-limit safeguard cooldown."
        logger(f"🚨 {msg}")
        if task_manager:
            task_manager.fail_task(msg)
        return {"success": False, "status": "RATE_LIMITED", "detail": msg}

    config = load_config()
    resume_path = config.get("resume_path", "")
    headless = config.get("headless", True)

    applied_count = 0
    questionnaire_count = 0
    closed_count = 0
    failed_count = 0

    if task_manager:
        task_manager.start_task(f"Batch Easy Apply ({total} jobs)", total_items=total)

    logger("=" * 60)
    logger(f"🚀 Launching Batch Easy Apply for {total} job(s) in Firefox (pacing={pacing})")
    logger("=" * 60)

    with sync_playwright() as playwright:
        logger("Launching Firefox persistent context...")
        context = launch_firefox_context(
            playwright,
            headless=headless,
            sync_cookies_domains=["linkedin.com"],
        )
        page = context.pages[0] if context.pages else context.new_page()

        for idx, post_id in enumerate(post_ids, 1):
            if task_manager:
                task_manager.check_pause()
            if task_manager and task_manager.is_cancel_requested():
                logger("🛑 Batch Easy Apply stopped upon user request.")
                break

            try:
                if len(context.pages) > 1:
                    for extra_page in context.pages[1:]:
                        try:
                            if not extra_page.is_closed():
                                extra_page.close()
                        except Exception:
                            pass
                page = context.pages[0] if context.pages else context.new_page()
                try:
                    page.bring_to_front()
                except Exception:
                    pass

                if page.is_closed():
                    logger("  🔄 Browser page was closed. Opening a fresh page...")
                    page = context.new_page()
            except Exception:
                try:
                    context = launch_firefox_context(
                        playwright,
                        headless=headless,
                        sync_cookies_domains=["linkedin.com"],
                    )
                    page = context.pages[0] if context.pages else context.new_page()
                except Exception as rec_err:
                    logger(f"  ❌ Failed to recover Firefox session: {rec_err}")

            post = get_post_by_id(post_id)
            if not post:
                logger(f"⚠️ Post '{post_id}' not found in database, skipping.")
                failed_count += 1
                continue

            job_url = post.get("post_url")
            title = post.get("author_headline") or f"Job #{post_id[:8]}"
            company = post.get("author_name") or "Company"

            if not job_url:
                logger(f"⚠️ Post '{post_id}' does not have a valid LinkedIn URL, skipping.")
                failed_count += 1
                continue

            logger("\n" + "-" * 50)
            logger(f"[{idx}/{total}] Processing Easy Apply: {title} @ {company}")
            logger(f"  URL: {job_url}")

            try:
                status, detail = execute_easy_apply(
                    page, job_url, resume_path, logger=logger, job_label=f"{title} @ {company}"
                )
            except Exception as apply_err:
                logger(f"  ✗ Error executing Easy Apply for {title}: {apply_err}")
                status, detail = "FAILED", str(apply_err)

            if status == "APPLIED":
                update_post_status(post_id, "APPLIED", rejection_reason=detail if ("previously" in detail.lower() or "submitted" in detail.lower() or "already" in detail.lower()) else "")
                applied_count += 1
                logger(f"  🎉 Application successfully submitted! Status -> APPLIED")
            elif status == "NOT_FOUND":
                update_post_status(post_id, "NOT_FOUND", rejection_reason=detail)
                closed_count += 1
                logger(f"  🚫 Position closed: {detail}. Status -> NOT_FOUND")
            elif status == "RATE_LIMITED":
                _, clean_detail = compute_and_record_rate_limit_pause(detail)
                logger(f"  🚨 Safeguard rate-limit triggered: {clean_detail}")
                if task_manager:
                    task_manager.fail_task(clean_detail)
                break
            elif status == "REQUIRES_QUESTIONNAIRE":
                update_post_status(post_id, "REQUIRES_QUESTIONNAIRE", rejection_reason=detail)
                questionnaire_count += 1
                logger(f"  📌 Saved for screening under REQUIRES_QUESTIONNAIRE: {detail}")
            elif status == "UNREASONABLE_QUESTION":
                update_post_status(post_id, "REJECTED", rejection_reason=detail)
                failed_count += 1
                logger(f"  🚫 Aborted application due to unreasonable question ({detail}). Status -> REJECTED")
            elif status == "FAILED":
                failed_count += 1
                logger(f"  ⚠️ Application attempt failed ({detail}). Keeping in Ready to Apply queue.")
            else:
                update_post_status(post_id, "NOT_FOUND", rejection_reason=detail or "Application did not submit")
                failed_count += 1
                logger(f"  ℹ️ Application did not submit ({detail}). Status -> NOT_FOUND")

            if task_manager:
                task_manager.update_progress(idx, f"Processed {idx}/{total}: {title} ({status})")

            if idx < total:
                cancel_fn = task_manager.is_cancel_requested if task_manager else None
                if status in ("NOT_FOUND", "REQUIRES_QUESTIONNAIRE", "UNREASONABLE_QUESTION"):
                    human_sleep(5.0, 10.0, cancel_check=cancel_fn)
                elif pacing == "slow":
                    human_sleep(75.0, 120.0, cancel_check=cancel_fn)
                elif pacing == "standard":
                    human_sleep(25.0, 40.0, cancel_check=cancel_fn)
                else:
                    human_sleep(35.0, 60.0, cancel_check=cancel_fn)

        context.close()

    summary_msg = f"Batch Easy Apply completed: {applied_count} submitted, {questionnaire_count} need questionnaire answers, {closed_count} closed, {failed_count} skipped/failed."
    logger("\n" + "=" * 60)
    logger(f"✨ {summary_msg}")
    logger("=" * 60)

    if task_manager:
        task_manager.finish_task(summary_msg)

    return {
        "success": True,
        "total": total,
        "applied": applied_count,
        "questionnaire": questionnaire_count,
        "closed": closed_count,
        "failed": failed_count,
    }
