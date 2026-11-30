"""
Background Automation Task Runner

Manages background execution of Playwright automation workflows (LinkedIn Scraper,
ChatGPT Email Generator, Gmail Draft Composer) in strictly headed mode (headless=False)
while providing real-time status and logs to the FastAPI dashboard.
"""

from src.db import update_post_email
import os
import sys
import re
import json
import subprocess
import time
import random
import threading
from typing import List, Dict, Any, Optional
from playwright.sync_api import sync_playwright

from src.db import (
    get_post_by_id,
    get_posts_by_ids,
    save_chatgpt_response,
    mark_post_sent,
    update_post_status,
    get_recently_sent_recipients,
    SEND_COOLDOWN_DAYS,
    create_activity_log,
    update_activity_log_progress,
    finish_activity_log,
)
from .firefox_connector import launch_firefox_context
from .chatgpt_service import (
    navigate_to_conversation,
    send_jd_and_get_email,
    send_followup_and_get_email,
    extract_unsuitable_reason,
    is_unsuitable_response,
    is_experience_rejection,
    get_default_chatgpt_url,
    is_valid_email_draft,
)
from .gmail_service import (
    navigate_to_gmail,
    populate_email_draft,
    send_email_directly,
    discard_open_compose_dialogs,
)
from .health_service import check_firefox_session_cookies
from src.config import load_config, is_headless
from .timing_service import (
    compute_task_timing_estimate,
    estimate_queued_task,
    format_duration_short,
)

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reach.core.text import is_valid_email


_thread_local = threading.local()

def get_current_task_run_id() -> Optional[str]:
    return getattr(_thread_local, "current_run_id", None)

def get_current_task_lane() -> Optional[str]:
    return getattr(_thread_local, "current_lane", None)

from reach.core.queue import new_queue as task_manager, TaskQueue
TaskManager = TaskQueue


def run_chatgpt_batch(post_ids: List[str], force: bool = False):
    """
    Generate cold outreach emails using ChatGPT in headed Firefox (headless=False).
    Runs post-by-post with conservative pacing.
    If force=True, instructs ChatGPT to pitch the profile regardless of tech stack differences.
    """
    task_manager.start_task("ChatGPT Email Generation", total_items=len(post_ids))
    config = load_config()
    hl = is_headless()

    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str}...")
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=hl,
                sync_cookies_domains=["chatgpt.com", "openai.com"],
            )
            task_manager.set_active_context(context)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                custom_gpt_url = config.get("chatgpt_url") or get_default_chatgpt_url()

                task_manager.log(f"Navigating to custom GPT conversation...")
                navigate_to_conversation(page, url=custom_gpt_url)

                success_count = 0
                rejected_count = 0
                failed_posts = []

                for idx, post_id in enumerate(post_ids, start=1):
                    task_manager.check_pause()
                    if task_manager.is_cancel_requested():
                        task_manager.log("🛑 ChatGPT generation stopped by user.")
                        return

                    post = get_post_by_id(post_id)
                    if not post:
                        task_manager.log(f"Post {post_id} not found in database, skipping.")
                        continue

                    author = post.get("author_name", "Unknown")
                    prev_status = post.get("status") or "DISCOVERED"
                    task_manager.update_progress(idx - 1, f"Processing {idx}/{len(post_ids)}: {author}")
                    task_manager.log(f"[{idx}/{len(post_ids)}] Submitting JD for {author}...")

                    update_post_status(post_id, "GENERATING_EMAIL")

                    try:
                        jd_text = (post.get("full_text") or "").strip()
                        subject, body = send_jd_and_get_email(page, jd_text)

                        # If ChatGPT classifies the JD as unsuitable, auto-cancel immediately (unless due to experience)
                        is_unsuitable = (subject == "UNSUITABLE_JD" or is_unsuitable_response(body))
                        if is_unsuitable:
                            reason = extract_unsuitable_reason(body, full_text=jd_text)
                            if is_experience_rejection(reason) or is_experience_rejection(body):
                                task_manager.log(f"  ℹ️ [Experience Override] Role mentions '{reason}', but experience-based cancellation is disabled.")
                                task_manager.log(f"  Prompting ChatGPT to generate outreach email anyway...")
                                followup_prompt = (
                                    "Write the tailored cold outreach application email for this role anyway. "
                                    "Focus on the candidate's relevant hands-on skills, frameworks, and project strengths "
                                    "regardless of the years of experience requirement. Never invent experience, but bridge "
                                    "skill requirements confidently."
                                )
                                retry_subject, retry_body = send_followup_and_get_email(page, followup_prompt)
                                is_valid, val_reason = is_valid_email_draft(retry_subject, retry_body)
                                if retry_subject != "UNSUITABLE_JD" and not is_unsuitable_response(retry_body) and is_valid:
                                    save_chatgpt_response(post_id, retry_subject, retry_body)
                                    success_count += 1
                                    task_manager.log(f"  ✓ Email generated (experience override): '{retry_subject[:60]}...'")
                                else:
                                    update_post_status(post_id, "DISCOVERED")
                                    reason_msg = val_reason if not is_valid else "experience override skipped"
                                    task_manager.log(f"  ℹ️ Kept in Discovered queue ({reason_msg}).")
                            else:
                                update_post_status(post_id, "REJECTED", rejection_reason=reason)
                                update_post_email(post_id, "UNSUITABLE_JD", body)
                                rejected_count += 1
                                task_manager.log(f"  🚫 [Auto-Cancelled] Unsuitable JD for {author}: {reason}")
                        else:
                            is_valid, val_reason = is_valid_email_draft(subject, body)
                            if is_valid:
                                save_chatgpt_response(post_id, subject, body)
                                success_count += 1
                                task_manager.log(f"  ✓ Email generated: '{subject[:60]}...'")
                            else:
                                update_post_status(post_id, "DISCOVERED")
                                task_manager.log(f"  ⚠️ Generated draft rejected ({val_reason}). Kept in Discovered for re-generation.")
                    except Exception as post_err:
                        fallback_status = "EMAIL_GENERATED" if prev_status == "EMAIL_GENERATED" else "DISCOVERED"
                        update_post_status(post_id, fallback_status)
                        if task_manager.is_cancel_requested():
                            task_manager.log(f"  🛑 Generation stopped for {author} upon user request.")
                            return
                        err_str = str(post_err)
                        task_manager.log(f"  ✗ Failed for post {author}: {err_str}")
                        failed_posts.append((author, err_str))

                        # If browser context or page was closed or crashed, abort immediately
                        if "closed" in err_str.lower() or "target crash" in err_str.lower() or "disconnected" in err_str.lower():
                            task_manager.fail_task(f"Browser closed or disconnected while generating for {author}: {err_str}")
                            return
                        continue

                    task_manager.update_progress(idx)

                    # Human pacing pause if more posts remain
                    if idx < len(post_ids):
                        pause = random.uniform(
                            config.get("pacing_min_seconds", 6),
                            config.get("pacing_max_seconds", 12)
                        )
                        task_manager.log(f"  Pacing pause: waiting {pause:.1f}s before next post...")
                        p_start = time.time()
                        while time.time() - p_start < pause:
                            task_manager.check_pause()
                            if task_manager.is_cancel_requested():
                                task_manager.log("🛑 Pacing pause interrupted by user cancellation.")
                                return
                            time.sleep(0.5)

                task_manager.log("Closing browser session...")
                context.close()

                if task_manager.is_cancel_requested():
                    return

                if len(failed_posts) > 0 and success_count == 0 and rejected_count == 0:
                    reasons = "; ".join([f"{a}: {m}" for a, m in failed_posts[:3]])
                    task_manager.fail_task(f"Generation stopped for all {len(failed_posts)} post(s): {reasons}")
                elif len(failed_posts) > 0:
                    reasons = "; ".join([f"{a}: {m}" for a, m in failed_posts[:2]])
                    task_manager.fail_task(f"Generated {success_count} email(s), but stopped on {len(failed_posts)} post(s): {reasons}")
                else:
                    task_manager.finish_task(
                        f"Processed {len(post_ids)} post(s): {success_count} draft(s) created, {rejected_count} unsuitable auto-rejected."
                    )
            finally:
                task_manager.clear_active_context()

    except Exception as e:
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(f"ChatGPT Generation Error: {str(e)}")


def run_open_gmail_draft(post_id: str):
    """
    Launch headed Firefox (headless=False), navigate to Gmail, populate the
    compose window with To, Subject, paragraph-formatted body, and resume attachment.
    Leaves the browser window open for user review.
    """
    task_manager.start_task("Gmail Draft Preparation", total_items=1)
    config = load_config()
    resume_path = config.get("resume_path", "")

    post = get_post_by_id(post_id)
    if not post:
        task_manager.fail_task(f"Post {post_id} not found in database.")
        return

    emails = post.get("contact_emails", [])
    if not emails:
        task_manager.fail_task(f"No contact email found for this post.")
        return

    recipient = emails[0].strip()
    subject = post.get("generated_subject") or "Application for Full Stack Developer"
    body = post.get("generated_body") or ""

    if not is_valid_email(recipient):
        task_manager.fail_task(f"Invalid email address format: '{recipient}'.")
        return

    if not body:
        task_manager.fail_task(f"No generated email body found. Generate email first.")
        return

    try:
        task_manager.log(f"Launching Firefox in headed mode (headless=False)...")
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=False,
                sync_cookies_domains=["google.com", "gmail.com"],
            )

            page = context.pages[0] if context.pages else context.new_page()

            task_manager.log(f"Navigating to Gmail...")
            navigate_to_gmail(page)

            task_manager.log(f"Populating draft for {recipient}...")
            attachment = resume_path if os.path.exists(resume_path) else None
            if attachment:
                task_manager.log(f"  Attaching resume: {os.path.basename(attachment)}")
            else:
                task_manager.log(f"  Note: No resume found at '{resume_path}'")

            discard_open_compose_dialogs(page)
            populate_email_draft(
                page=page,
                recipient=recipient,
                subject=subject,
                body=body,
                attachment_path=attachment,
            )

            task_manager.log("✓ Draft ready in Gmail!")
            task_manager.log("Firefox will stay open on screen for you to review or send.")
            task_manager.finish_task("Gmail draft ready on screen for human review.")

            # Keep context open so user can review and edit in Gmail
            # We poll until all pages in this context are closed by the user
            try:
                while len(context.pages) > 0 and not page.is_closed():
                    time.sleep(2)
            except Exception:
                pass

            task_manager.log("Gmail window closed by user.")

    except Exception as e:
        task_manager.fail_task(str(e))


def run_interactive_login(service: str):
    """
    Launch headed Firefox (headless=False) so the user can interactively log into
    LinkedIn, ChatGPT, Gmail, or all services simultaneously.
    Saves session cookies and state directly into ~/.playwright_firefox_profile.
    """
    service_map = {
        "linkedin": {
            "name": "LinkedIn",
            "urls": ["https://www.linkedin.com/login"],
            "domains": ["linkedin.com"],
            "cookie_key": "linkedin",
        },
        "chatgpt": {
            "name": "ChatGPT",
            "urls": ["https://chatgpt.com/"],
            "domains": ["chatgpt.com", "openai.com"],
            "cookie_key": "chatgpt",
        },
        "gmail": {
            "name": "Gmail",
            "urls": ["https://mail.google.com/"],
            "domains": ["google.com", "gmail.com"],
            "cookie_key": "gmail",
        },
        "all": {
            "name": "All Services (LinkedIn, ChatGPT, Gmail)",
            "urls": [
                "https://www.linkedin.com/login",
                "https://chatgpt.com/",
                "https://mail.google.com/",
            ],
            "domains": ["linkedin.com", "chatgpt.com", "openai.com", "google.com", "gmail.com"],
            "cookie_key": None,
        }
    }

    target = service_map.get((service or "").strip().lower())
    if not target:
        task_manager.fail_task(f"Unknown login service: '{service}'")
        return

    service_name = target["name"]
    task_manager.start_task(f"Login Session — {service_name}", total_items=1)
    task_manager.log(f"Launching Firefox in headed mode (headless=False) for {service_name}...")

    try:
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=False,
                sync_cookies_domains=target["domains"],
            )
            task_manager.set_active_context(context)

            urls = target["urls"]
            first_page = context.pages[0] if context.pages else context.new_page()
            task_manager.log(f"Navigating to {urls[0]}...")
            try:
                first_page.goto(urls[0], wait_until="domcontentloaded", timeout=45000)
            except Exception as e:
                task_manager.log(f"Navigation note ({urls[0]}): {e}")

            for url in urls[1:]:
                task_manager.log(f"Opening {url} in new tab...")
                try:
                    new_p = context.new_page()
                    new_p.goto(url, wait_until="domcontentloaded", timeout=45000)
                except Exception as e:
                    task_manager.log(f"Navigation note ({url}): {e}")

            task_manager.log("👉 Please complete login in the opened Firefox window.")
            task_manager.log("👉 When finished, simply close the Firefox browser window (or click Stop in Reach) to save.")

            while not task_manager.is_cancel_requested():
                try:
                    open_pages = [p for p in context.pages if not p.is_closed()]
                    if not open_pages:
                        break
                except Exception:
                    break
                time.sleep(1.0)

            try:
                context.close()
            except Exception:
                pass
            task_manager.clear_active_context()

            cookies = check_firefox_session_cookies()
            if target["cookie_key"]:
                is_authed = cookies.get(target["cookie_key"], False)
                if is_authed:
                    task_manager.log(f"✓ {service_name} authentication detected!")
                    task_manager.finish_task(f"{service_name} login successful.")
                else:
                    task_manager.log(f"⚠️ {service_name} cookies not yet detected. Refresh health if already logged in.")
                    task_manager.finish_task(f"{service_name} login session closed.")
            else:
                summary = [f"{k.capitalize()}: {'✓ Logged in' if v else '✗ Missing'}" for k, v in cookies.items()]
                task_manager.log(f"Session cookies: {', '.join(summary)}")
                task_manager.finish_task("Login session completed.")

    except Exception as e:
        task_manager.clear_active_context()
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(f"Login Session Error: {str(e)}")



def run_send_single_draft(post_id: str):
    """
    Directly send outreach email for a single post via Gmail without manual interaction,
    attaching the resume, clicking Send, and updating post status in PostgreSQL to SENT.
    """
    task_manager.start_task("Sending Outreach Email", total_items=1)
    config = load_config()
    resume_path = config.get("resume_path", "")

    post = get_post_by_id(post_id)
    if not post:
        task_manager.fail_task(f"Post {post_id} not found.")
        return

    emails = post.get("contact_emails", [])
    if not emails:
        task_manager.fail_task(f"No contact email found for {post.get('author_name')}.")
        return

    recipient = emails[0].strip()
    subject = post.get("generated_subject") or "Application for Full Stack Developer"
    body = post.get("generated_body") or ""
    author = post.get("author_name", "Recruiter")

    if not is_valid_email(recipient):
        task_manager.fail_task(f"Invalid email address format: '{recipient}' for {author}.")
        return

    if not body:
        task_manager.fail_task("Email draft is empty. Generate draft before sending.")
        return

    recent = get_recently_sent_recipients([recipient], cooldown_days=SEND_COOLDOWN_DAYS)
    if recipient.strip().lower() in recent:
        hit = recent[recipient.strip().lower()]
        wait = hit["wait_seconds"]
        hours = wait // 3600
        task_manager.fail_task(
            f"An email was already sent to {recipient} within the last "
            f"{SEND_COOLDOWN_DAYS} days. Please wait ~{hours}h before sending again."
        )
        return

    hl = is_headless()
    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str} for direct sending to {author} ({recipient})...")
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=hl,
                sync_cookies_domains=["google.com", "gmail.com"],
            )
            task_manager.set_active_context(context)
            try:
                page = context.pages[0] if context.pages else context.new_page()

                task_manager.log("Navigating to Gmail...")
                navigate_to_gmail(page)

                attachment = resume_path if os.path.exists(resume_path) else None
                task_manager.log(f"Composing email to {recipient}...")
                discard_open_compose_dialogs(page)
                populate_email_draft(
                    page=page,
                    recipient=recipient,
                    subject=subject,
                    body=body,
                    attachment_path=attachment,
                )

                task_manager.log("Clicking Send directly...")
                send_email_directly(page)

                # Update database
                mark_post_sent(post_id)
                task_manager.log(f"✓ Application to {author} ({recipient}) sent successfully!")
                task_manager.update_progress(1)
                time.sleep(1)

                context.close()
                task_manager.finish_task(f"Successfully sent application to {author} ({recipient})!")
            finally:
                task_manager.clear_active_context()
    except Exception as e:
        task_manager.fail_task(f"Send Error: {str(e)}")


def run_send_batch_drafts(post_ids: List[str]):
    """
    Directly send multiple outreach emails in a batch via a single Gmail browser session.
    Iterates through each post, composes, attaches resume, clicks Send directly,
    marks each sent in PostgreSQL, and applies human pacing delays between messages.
    """
    task_manager.start_task("Batch Outreach Sending", total_items=len(post_ids))
    config = load_config()
    resume_path = config.get("resume_path", "")
    attachment = resume_path if os.path.exists(resume_path) else None

    successful = 0
    failed = []

    # Final cooldown guard: skip any recipients emailed within the cooldown window.
    batch_posts = get_posts_by_ids(post_ids)
    posts_cache = {p["id"]: p for p in batch_posts}
    candidate_emails = []
    for post in batch_posts:
        post_emails = post.get("contact_emails", [])
        if post_emails:
            candidate_emails.append(post_emails[0])
    recent = get_recently_sent_recipients(candidate_emails, cooldown_days=SEND_COOLDOWN_DAYS)
    if recent:
        skipped = []
        remaining = []
        for pid in post_ids:
            post = posts_cache.get(pid)
            post_emails = (post or {}).get("contact_emails", [])
            recipient = post_emails[0].strip().lower() if post_emails else ""
            if recipient and recipient in recent:
                wait_h = recent[recipient]["wait_seconds"] // 3600
                skipped.append((post.get("author_name", pid), recipient, wait_h))
            else:
                remaining.append(pid)
        for author, recipient, wait_h in skipped:
            task_manager.log(
                f"  ⏭ Skipping {author} ({recipient}): already emailed within the last "
                f"{SEND_COOLDOWN_DAYS} days (~{wait_h}h remaining)."
            )
            failed.append((author, f"Already emailed recently (~{wait_h}h cooldown remaining)"))
        post_ids = remaining
        if not post_ids:
            task_manager.fail_task(
                f"All recipients were emailed within the last {SEND_COOLDOWN_DAYS} days. Nothing to send."
            )
            return

    hl = is_headless()
    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str} to send {len(post_ids)} applications...")
        with sync_playwright() as playwright:
            context = launch_firefox_context(
                playwright,
                headless=hl,
                sync_cookies_domains=["google.com", "gmail.com"],
            )
            task_manager.set_active_context(context)
            try:
                page = context.pages[0] if context.pages else context.new_page()

                task_manager.log("Navigating to Gmail...")
                navigate_to_gmail(page)

                for idx, post_id in enumerate(post_ids, 1):
                    if task_manager.is_cancel_requested():
                        task_manager.log("🛑 Batch sending stopped by user.")
                        return

                    post = get_post_by_id(post_id)
                    if not post:
                        failed.append((post_id, "Post not found"))
                        continue

                    emails = post.get("contact_emails", [])
                    if not emails:
                        failed.append((post.get("author_name", post_id), "No email found"))
                        continue

                    recipient = emails[0].strip()
                    author = post.get("author_name", "Recruiter")
                    subject = post.get("generated_subject") or "Application for Full Stack Developer"
                    body = post.get("generated_body") or ""

                    if not is_valid_email(recipient):
                        task_manager.log(f"  ✗ Skipping {author}: invalid email address format '{recipient}'.")
                        failed.append((author, f"Invalid email format: '{recipient}'"))
                        task_manager.update_progress(idx)
                        continue

                    if not body:
                        failed.append((author, "Empty email body"))
                        task_manager.update_progress(idx)
                        continue

                    # Validate email body content quality (prevent sending prompt directives or leaks)
                    is_valid_draft, draft_err = is_valid_email_draft(subject, body)
                    if not is_valid_draft:
                        task_manager.log(f"  🛑 Skipping {author}: draft content invalid ({draft_err}). Will not send.")
                        failed.append((author, f"Invalid draft ({draft_err})"))
                        task_manager.update_progress(idx)
                        continue

                    # Daily Gmail quota safeguard (Gmail 500 emails/day cap)
                    try:
                        with get_connection() as conn:
                            with conn.cursor() as cur:
                                cur.execute("SELECT count(*) FROM posts WHERE status = 'SENT' AND sent_at >= CURRENT_DATE;")
                                daily_sent_count = cur.fetchone()[0]
                        if daily_sent_count >= 490:
                            task_manager.log(f"🛑 Approaching Gmail daily limit ({daily_sent_count}/500 sent today). Halting further dispatches to protect account standing.")
                            break
                    except Exception:
                        pass

                    task_manager.log(f"[{idx}/{len(post_ids)}] Composing to {author} ({recipient})...")
                    task_manager.set_current_step(f"Sending {idx}/{len(post_ids)}: {author}")

                    try:
                        discard_open_compose_dialogs(page)
                        populate_email_draft(
                            page=page,
                            recipient=recipient,
                            subject=subject,
                            body=body,
                            attachment_path=attachment,
                        )
                        send_email_directly(page)
                        mark_post_sent(post_id)
                        successful += 1
                        task_manager.log(f"  ✓ Sent application {idx}/{len(post_ids)} to {author} ({recipient})")
                    except Exception as send_err:
                        if task_manager.is_cancel_requested():
                            task_manager.log(f"  🛑 Sending stopped for {author} upon user request.")
                            return
                        task_manager.log(f"  ✗ Failed to send to {author}: {send_err}")
                        failed.append((author, str(send_err)))
                        try:
                            discard_open_compose_dialogs(page)
                        except Exception:
                            pass

                    task_manager.update_progress(idx)

                    if idx < len(post_ids):
                        pause = random.uniform(
                            config.get("pacing_min_seconds", 4),
                            config.get("pacing_max_seconds", 8)
                        )
                        task_manager.log(f"  Waiting {pause:.1f}s before sending next email...")
                        p_start = time.time()
                        while time.time() - p_start < pause:
                            task_manager.check_pause()
                            if task_manager.is_cancel_requested():
                                task_manager.log("🛑 Pacing pause interrupted by user cancellation.")
                                return
                            time.sleep(0.5)

                task_manager.log("Closing browser session...")
                context.close()

                if task_manager.is_cancel_requested():
                    return

                if failed and successful == 0:
                    reasons = "; ".join([f"{a}: {m}" for a, m in failed[:3]])
                    task_manager.fail_task(f"Failed to send all {len(failed)} emails: {reasons}")
                elif failed:
                    task_manager.finish_task(f"Sent {successful} of {len(post_ids)} applications. ({len(failed)} failed)")
                else:
                    task_manager.finish_task(f"Successfully sent all {successful} applications via Gmail!")
            finally:
                task_manager.clear_active_context()

    except Exception as e:
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(f"Batch Send Error: {str(e)}")


import subprocess
import threading


def run_scraper_subprocess_with_timeout(
    task_name: str,
    script_path: str,
    inactivity_timeout_seconds: float = 90.0,
    finish_message: str = "Scraping finished successfully.",
    extra_env: Optional[Dict[str, str]] = None,
    cwd: Optional[str] = None,
):
    """
    Execute a scraping script in a subprocess monitored with an inactivity watchdog.
    If the scraper stops producing output / making progress for 90 seconds,
    the watchdog terminates the subprocess, closes the task cleanly, and
    preserves all jobs saved in the database up to that point.
    """
    task_manager.start_task(task_name, total_items=1)
    try:
        task_manager.log(f"Starting {task_name} (inactivity timeout: {int(inactivity_timeout_seconds)}s)...")

        env = os.environ.copy()
        if extra_env:
            env.update({k: str(v) for k, v in extra_env.items() if v is not None})

        proc = subprocess.Popen(
            [sys.executable, "-u", script_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            cwd=cwd or PROJECT_ROOT,
        )
        task_manager.set_active_proc(proc)

        last_activity = [time.time()]
        timed_out = [False]
        completed = threading.Event()

        def inactivity_watchdog():
            while not completed.is_set():
                time.sleep(1.0)
                if completed.is_set():
                    break
                if task_manager.is_paused():
                    last_activity[0] = time.time()
                    continue
                elapsed = time.time() - last_activity[0]
                if elapsed >= inactivity_timeout_seconds:
                    timed_out[0] = True
                    task_manager.log(
                        f"⏱️ [Inactivity Timeout] No scraping progress for {int(elapsed)}s "
                        f"(limit: {int(inactivity_timeout_seconds)}s)."
                    )
                    task_manager.log("Terminating scraper process and closing task cleanly...")
                    try:
                        proc.terminate()
                        time.sleep(1.5)
                        if proc.poll() is None:
                            proc.kill()
                    except Exception:
                        pass
                    break

        watchdog_thread = threading.Thread(target=inactivity_watchdog, daemon=True)
        watchdog_thread.start()

        parsed_stats = None
        for line in proc.stdout:
            task_manager.check_pause()
            if task_manager.is_cancel_requested():
                break
            last_activity[0] = time.time()
            cleaned = line.rstrip()
            if cleaned:
                if "__CRAWL_STATS__:" in cleaned:
                    try:
                        import json
                        raw_json = cleaned.split("__CRAWL_STATS__:", 1)[1].strip()
                        parsed_stats = json.loads(raw_json)
                    except Exception:
                        pass
                else:
                    task_manager.log(cleaned)

        completed.set()
        proc.wait()
        task_manager.clear_active_proc()

        if task_manager.is_cancel_requested():
            task_manager.log(f"🛑 {task_name} was stopped upon user request.")
            return

        if timed_out[0]:
            task_manager.finish_task(
                f"{task_name} closed after 90s inactivity timeout. Scraped posts saved.",
                crawl_stats=parsed_stats
            )
        elif proc.returncode == 0:
            if parsed_stats:
                if parsed_stats.get("applied", 0) > 0:
                    custom_msg = (
                        f"Finished: {parsed_stats.get('total_crawled', 0)} jobs found — "
                        f"{parsed_stats.get('applied', 0)} applied, "
                        f"{parsed_stats.get('requires_questionnaire', 0)} screening questions, "
                        f"{parsed_stats.get('ready_in_queue', 0)} ready in queue."
                    )
                elif "ready_in_queue" in parsed_stats:
                    custom_msg = f"Collection complete: {parsed_stats.get('ready_in_queue', 0)} jobs collected & ready to apply."
                else:
                    custom_msg = (
                        f"Crawling complete: {parsed_stats.get('total_crawled', 0)} crawled, "
                        f"{parsed_stats.get('newly_added', 0)} newly added, "
                        f"{parsed_stats.get('skipped_already_added', 0)} skipped (already in DB)."
                    )
                task_manager.finish_task(custom_msg, crawl_stats=parsed_stats)
            else:
                task_manager.finish_task(finish_message)
        else:
            task_manager.fail_task(f"{task_name} exited with code {proc.returncode}")
    except Exception as e:
        task_manager.clear_active_proc()
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(str(e))


def run_infopark_scraper():
    """
    Run the Infopark Jobs Scraper via subprocess with 90-second inactivity timeout.
    Scrapes today's opportunities from https://infopark.in/companies-job,
    extracting full JDs and direct recruiter emails.
    """
    script_path = os.path.join(PROJECT_ROOT, "scripts", "infopark_jobs_search.py")
    run_scraper_subprocess_with_timeout(
        task_name="Infopark Jobs Scraper",
        script_path=script_path,
        inactivity_timeout_seconds=90.0,
        finish_message="Infopark jobs scraping finished successfully."
    )


def run_linkedin_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
):
    """
    Run the LinkedIn Posts Scraper in headed Firefox (headless=False) via subprocess
    with 90-second inactivity timeout, with optional query, location, time_filter, and cycles parameters.
    """
    script_path = os.path.join(PROJECT_ROOT, "scripts", "linkedin_posts_search.py")
    task_label = "LinkedIn Posts Scraper"
    if location and location.strip():
        task_label = f"LinkedIn Posts Scraper ({location.strip()})"

    extra_env = {
        "HEADLESS": "true" if is_headless() else "false"
    }
    if query:
        extra_env["SCRAPER_QUERY"] = query.strip()
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=90.0,
        finish_message="LinkedIn scraping finished successfully.",
        extra_env=extra_env,
    )


def run_linkedin_easy_apply_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    pacing: Optional[str] = None,
    max_jobs: Optional[int] = None,
):
    """
    Run the LinkedIn Job Portal & Easy Apply crawler in persistent Firefox context.
    Executes scripts/linkedin_job_search.py via run_scraper_subprocess_with_timeout
    with 180-second inactivity watchdog and real-time terminal streaming.
    """
    script_path = os.path.join(PROJECT_ROOT, "scripts", "linkedin_job_search.py")
    task_label = "LinkedIn Easy Apply Collector"
    if location and location.strip():
        task_label = f"LinkedIn Easy Apply Collector ({location.strip()})"

    if cycles and cycles > 0 and (not max_jobs or max_jobs <= 25):
        limit_val = max(max_jobs or 25, cycles * 5)
    else:
        from src.config import is_headless
    limit_val = max_jobs if (max_jobs and max_jobs > 0) else 50
    extra_env = {
        "SCRAPER_SOURCE": "dashboard",
        "SCRAPER_LIMIT": str(limit_val),
        "HEADLESS": "true" if is_headless() else "false",
        "SCRAPER_SEARCH_QUERY": query.strip() if (query and query.strip()) else "",
    }
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)
    if pacing:
        extra_env["SCRAPER_PACING"] = str(pacing)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=180.0,
        finish_message="LinkedIn Easy Apply crawling finished successfully.",
        extra_env=extra_env,
    )


def run_single_easy_apply(post_id: str):
    """Run Easy Apply submission for a single job post in Firefox."""
    from src.services.easy_apply_service import apply_to_single_easy_apply_post
    post = get_post_by_id(post_id)
    title = (post.get("author_headline") if post else None) or f"Job #{post_id[:8]}"
    company = (post.get("author_name") if post else None) or "Company"
    task_manager.start_task(f"Easy Apply — {title} @ {company}", total_items=1, short_name="Easy Apply", snippet=company)
    try:
        result = apply_to_single_easy_apply_post(post_id, task_manager=task_manager)
        status = (result or {}).get("status")
        detail = (result or {}).get("detail", "")
        if status == "APPLIED":
            task_manager.finish_task(f"Application successfully submitted for {title} @ {company}!")
        elif status == "NOT_FOUND":
            task_manager.finish_task(f"Position closed ({detail}). Marked as Closed / Not Found.")
        elif status == "REQUIRES_QUESTIONNAIRE":
            task_manager.finish_task(f"Custom questionnaire detected for {title}. Saved for screening.")
        elif status == "RATE_LIMITED":
            task_manager.fail_task(f"LinkedIn safeguard pause: {detail}")
        else:
            task_manager.finish_task(f"Easy Apply completed for {title}: {detail}")
    except Exception as e:
        task_manager.fail_task(str(e))


def run_batch_easy_apply(post_ids: List[str], pacing: str = "safe"):
    """Run sequential batch Easy Apply submissions in Firefox using Question Bank answers."""
    from src.services.easy_apply_service import apply_to_batch_easy_apply_posts
    return apply_to_batch_easy_apply_posts(post_ids, pacing=pacing, task_manager=task_manager)


def run_indeed_apply_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    pacing: Optional[str] = None,
    max_jobs: Optional[int] = None,
):
    """
    Run Indeed Job Search & Indeed Apply crawler in persistent Firefox context.
    Executes scripts/indeed_job_search.py via run_scraper_subprocess_with_timeout
    with 180-second inactivity watchdog, in-stream JD recruiter email harvesting,
    and real-time terminal streaming.
    """
    script_path = os.path.join(PROJECT_ROOT, "scripts", "indeed_job_search.py")
    task_label = "Indeed Apply Collector"
    if location and location.strip():
        task_label = f"Indeed Apply Collector ({location.strip()})"

    from src.config import is_headless
    limit_val = max_jobs if (max_jobs and max_jobs > 0) else 50
    extra_env = {
        "SCRAPER_SOURCE": "dashboard",
        "SCRAPER_LIMIT": str(limit_val),
        "HEADLESS": "true" if is_headless() else "false",
        "SCRAPER_SEARCH_QUERY": query.strip() if (query and query.strip()) else "",
    }
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)
    if pacing:
        extra_env["SCRAPER_PACING"] = str(pacing)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=180.0,
        finish_message="Indeed Apply crawling and in-stream JD harvesting finished successfully.",
        extra_env=extra_env,
    )


def run_single_indeed_apply(post_id: str):
    """Run Indeed Apply submission for a single job post in Firefox."""
    from src.services.indeed_apply_service import apply_to_single_indeed_post
    post = get_post_by_id(post_id)
    title = (post.get("author_headline") if post else None) or f"Job #{post_id[:8]}"
    company = (post.get("author_name") if post else None) or "Company"
    task_manager.start_task(f"Indeed Apply — {title} @ {company}", total_items=1, short_name="Indeed Apply", snippet=company)
    try:
        result = apply_to_single_indeed_post(post_id, task_manager=task_manager)
        status = (result or {}).get("status")
        detail = (result or {}).get("detail", "")
        if status == "APPLIED":
            task_manager.finish_task(f"Indeed application successfully submitted for {title} @ {company}!")
        elif status == "NOT_FOUND":
            task_manager.finish_task(f"Position closed or not eligible ({detail}).")
        elif status == "REQUIRES_QUESTIONNAIRE":
            task_manager.finish_task(f"Custom screening questions encountered for {title}. Saved to Question Bank.")
        else:
            task_manager.finish_task(f"Indeed Apply completed for {title}: {detail}")
    except Exception as e:
        task_manager.fail_task(str(e))


def run_batch_indeed_apply(post_ids: List[str], pacing: str = "safe"):
    """Run sequential batch Indeed Apply submissions in Firefox using Question Bank answers."""
    from src.services.indeed_apply_service import apply_to_batch_indeed_posts
    try:
        return apply_to_batch_indeed_posts(post_ids, pacing=pacing, task_manager=task_manager)
    except Exception as e:
        task_manager.fail_task(str(e))
        raise


SCRAPER_REGISTRY: Dict[str, Dict[str, Any]] = {
    "linkedin": {
        "id": "linkedin",
        "name": "LinkedIn Posts",
        "icon": "💼",
        "description": "Scrapes hiring posts via search query in headed Firefox",
        "runner": run_linkedin_scraper,
    },
    "linkedin_jobs": {
        "id": "linkedin_jobs",
        "name": "LinkedIn Easy Apply",
        "icon": "⚡",
        "description": "Scrapes linkedin.com/jobs with Easy Apply (f_AL=true) and submits applications",
        "runner": run_linkedin_easy_apply_scraper,
    },
    "indeed_jobs": {
        "id": "indeed_jobs",
        "name": "Indeed Apply",
        "icon": "🎯",
        "description": "Scrapes indeed.com with Easily apply filter, harvests JD recruiter emails & submits applications",
        "runner": run_indeed_apply_scraper,
    },
    "infopark": {
        "id": "infopark",
        "name": "Infopark Kochi",
        "icon": "🏢",
        "description": "Scrapes active IT company openings and recruiter emails from infopark.in",
        "runner": run_infopark_scraper,
    },
}


def get_registered_scrapers() -> List[Dict[str, str]]:
    """Return public metadata of all registered website scrapers."""
    return [
        {
            "id": s["id"],
            "name": s["name"],
            "icon": s["icon"],
            "description": s["description"],
        }
        for s in SCRAPER_REGISTRY.values()
    ]


def run_scraper_by_source(
    source_id: str,
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    max_jobs: Optional[int] = None,
):
    """Dispatch and run a scraper background task by source ID with optional query, location, cycles, and max jobs."""
    source_lower = (source_id or "linkedin").strip().lower()
    scraper = SCRAPER_REGISTRY.get(source_lower)
    if not scraper:
        valid_sources = list(SCRAPER_REGISTRY.keys())
        raise ValueError(f"Unknown scraper source '{source_id}'. Supported sources: {valid_sources}")
    
    if source_lower == "linkedin":
        run_linkedin_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles)
    elif source_lower in ("linkedin_jobs", "easy_apply"):
        run_linkedin_easy_apply_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles, max_jobs=max_jobs)
    elif source_lower in ("indeed_jobs", "indeed", "indeed_apply"):
        run_indeed_apply_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles, max_jobs=max_jobs)
    else:
        scraper["runner"]()


from reach.core.queue import register_runner
register_runner("run_linkedin_scraper", run_linkedin_scraper)
register_runner("run_infopark_scraper", run_infopark_scraper)
register_runner("run_linkedin_easy_apply_scraper", run_linkedin_easy_apply_scraper)
register_runner("run_indeed_apply_scraper", run_indeed_apply_scraper)
register_runner("run_chatgpt_batch", run_chatgpt_batch)
register_runner("run_send_batch_drafts", run_send_batch_drafts)
register_runner("run_single_easy_apply", run_single_easy_apply)
register_runner("run_batch_easy_apply", run_batch_easy_apply)
register_runner("run_single_indeed_apply", run_single_indeed_apply)
register_runner("run_batch_indeed_apply", run_batch_indeed_apply)


