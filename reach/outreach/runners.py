"""
Outreach Task Runners (reach/outreach/runners.py).
Executes ChatGPT draft generation, Gmail draft compose review,
and direct Gmail single/batch sending within the sequential TaskQueue.
"""

import os
import random
import time
from typing import List
from playwright.sync_api import sync_playwright

from reach.core.browser import launch_browser_context
from reach.core.config import is_headless, load_config
from reach.core.queue import new_queue as task_manager, register_runner
from reach.core.text import is_experience_rejection, is_valid_email
from reach.outreach.chatgpt import get_default_chatgpt_url, navigate_to_conversation
from reach.outreach.gmail import (
    discard_open_compose_dialogs,
    navigate_to_gmail,
    populate_email_draft,
    send_email_directly,
)
from reach.outreach.limits import (
    MAX_DAILY_SEND_LIMIT,
    SEND_COOLDOWN_DAYS,
    get_emails_sent_today,
    get_recently_sent_recipients,
)
from reach.outreach.writer import (
    extract_unsuitable_reason,
    is_unsuitable_response,
    is_valid_email_draft,
    send_followup_and_get_email,
    send_jd_and_get_email,
)
from reach.core.posts import (
    get_post_by_id,
    get_posts_by_ids,
    mark_post_sent,
    save_chatgpt_response,
    update_post_email,
    update_post_status,
)


def run_chatgpt_batch(post_ids: List[str], force: bool = False):
    """
    Generate cold outreach emails using ChatGPT in configured Firefox.
    Runs post-by-post with conservative pacing.
    """
    task_manager.start_task("ChatGPT Email Generation", total_items=len(post_ids))
    config = load_config()
    hl = is_headless()

    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str}...")
        with sync_playwright() as playwright:
            context = launch_browser_context(
                playwright,
                headless=hl,
                sync_cookies_domains=["chatgpt.com", "openai.com"],
            )
            task_manager.set_active_context(context)
            try:
                page = context.pages[0] if context.pages else context.new_page()
                custom_gpt_url = config.get("chatgpt_url") or get_default_chatgpt_url()

                task_manager.log("Navigating to custom GPT conversation...")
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

                        is_unsuitable = (subject == "UNSUITABLE_JD" or is_unsuitable_response(body))
                        if is_unsuitable:
                            reason = extract_unsuitable_reason(body, full_text=jd_text)
                            if is_experience_rejection(reason) or is_experience_rejection(body):
                                task_manager.log(f"  ℹ️ [Experience Override] Role mentions '{reason}', but experience-based cancellation is disabled.")
                                task_manager.log("  Prompting ChatGPT to generate outreach email anyway...")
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
                        if any(k in err_str.lower() for k in ("closed", "target crash", "disconnected")):
                            task_manager.fail_task(f"Browser closed or disconnected while generating for {author}: {err_str}")
                            return
                        continue

                    task_manager.update_progress(idx)

                    if idx < len(post_ids):
                        pause = random.uniform(
                            config.get("pacing_min_seconds", 6),
                            config.get("pacing_max_seconds", 12),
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
    """Launch headed Firefox, open Gmail compose, populate draft and resume attachment for review."""
    task_manager.start_task("Gmail Draft Preparation", total_items=1)
    resume_path = load_config().get("resume_path", "")

    post = get_post_by_id(post_id)
    if not post:
        task_manager.fail_task(f"Post {post_id} not found in database.")
        return

    emails = post.get("contact_emails", [])
    if not emails:
        task_manager.fail_task("No contact email found for this post.")
        return

    recipient = emails[0].strip()
    subject = post.get("generated_subject") or "Application for Full Stack Developer"
    body = post.get("generated_body") or ""

    if not is_valid_email(recipient):
        task_manager.fail_task(f"Invalid email address format: '{recipient}'.")
        return
    if not body:
        task_manager.fail_task("No generated email body found. Generate email first.")
        return

    try:
        task_manager.log("Launching Firefox in headed mode (headless=False)...")
        with sync_playwright() as playwright:
            context = launch_browser_context(
                playwright,
                headless=False,
                sync_cookies_domains=["google.com", "gmail.com"],
            )
            page = context.pages[0] if context.pages else context.new_page()

            task_manager.log("Navigating to Gmail...")
            navigate_to_gmail(page)

            task_manager.log(f"Populating draft for {recipient}...")
            attachment = resume_path if os.path.exists(resume_path) else None
            discard_open_compose_dialogs(page)
            populate_email_draft(
                page=page,
                recipient=recipient,
                subject=subject,
                body=body,
                attachment_path=attachment,
            )

            task_manager.log("✓ Draft ready in Gmail!")
            task_manager.finish_task("Gmail draft ready on screen for human review.")

            try:
                while len(context.pages) > 0 and not page.is_closed():
                    time.sleep(2)
            except Exception:
                pass
            task_manager.log("Gmail window closed by user.")
    except Exception as e:
        task_manager.fail_task(str(e))


def run_send_single_draft(post_id: str):
    """Directly send outreach email for a single post via Gmail."""
    task_manager.start_task("Sending Outreach Email", total_items=1)
    resume_path = load_config().get("resume_path", "")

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
        hours = recent[recipient.strip().lower()]["wait_seconds"] // 3600
        task_manager.fail_task(
            f"An email was already sent to {recipient} within the last {SEND_COOLDOWN_DAYS} days. Please wait ~{hours}h before sending again."
        )
        return

    hl = is_headless()
    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str} for direct sending to {author} ({recipient})...")
        with sync_playwright() as playwright:
            context = launch_browser_context(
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
    """Directly send multiple outreach emails in a batch via a single Gmail browser session."""
    task_manager.start_task("Batch Outreach Sending", total_items=len(post_ids))
    config = load_config()
    resume_path = config.get("resume_path", "")
    attachment = resume_path if os.path.exists(resume_path) else None

    successful = 0
    failed = []

    batch_posts = get_posts_by_ids(post_ids)
    posts_cache = {p["id"]: p for p in batch_posts}
    candidate_emails = [
        p["contact_emails"][0] for p in batch_posts if p.get("contact_emails")
    ]
    recent = get_recently_sent_recipients(candidate_emails, cooldown_days=SEND_COOLDOWN_DAYS)
    if recent:
        remaining = []
        for pid in post_ids:
            post = posts_cache.get(pid)
            post_emails = (post or {}).get("contact_emails", [])
            recipient = post_emails[0].strip().lower() if post_emails else ""
            if recipient and recipient in recent:
                wait_h = recent[recipient]["wait_seconds"] // 3600
                author = post.get("author_name", pid)
                task_manager.log(
                    f"  ⏭ Skipping {author} ({recipient}): already emailed within the last {SEND_COOLDOWN_DAYS} days (~{wait_h}h remaining)."
                )
                failed.append((author, f"Already emailed recently (~{wait_h}h cooldown remaining)"))
            else:
                remaining.append(pid)
        post_ids = remaining
        if not post_ids:
            task_manager.fail_task(f"All recipients were emailed within the last {SEND_COOLDOWN_DAYS} days. Nothing to send.")
            return

    hl = is_headless()
    try:
        mode_str = "headless mode (silent background)" if hl else "headed mode (visible window)"
        task_manager.log(f"Launching Firefox in {mode_str} to send {len(post_ids)} applications...")
        with sync_playwright() as playwright:
            context = launch_browser_context(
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
                        failed.append((author, f"Invalid email format: '{recipient}'"))
                        task_manager.update_progress(idx)
                        continue
                    if not body:
                        failed.append((author, "Empty email body"))
                        task_manager.update_progress(idx)
                        continue

                    is_valid_draft, draft_err = is_valid_email_draft(subject, body)
                    if not is_valid_draft:
                        task_manager.log(f"  🛑 Skipping {author}: draft content invalid ({draft_err}). Will not send.")
                        failed.append((author, f"Invalid draft ({draft_err})"))
                        task_manager.update_progress(idx)
                        continue

                    daily_sent_count = get_emails_sent_today()
                    if daily_sent_count >= MAX_DAILY_SEND_LIMIT:
                        task_manager.log(f"🛑 Approaching Gmail daily limit ({daily_sent_count}/{MAX_DAILY_SEND_LIMIT} sent today). Halting further dispatches.")
                        break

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
                            config.get("pacing_max_seconds", 8),
                        )
                        task_manager.log(f"  Waiting {pause:.1f}s before sending next email...")
                        p_start = time.time()
                        while time.time() - p_start < pause:
                            task_manager.check_pause()
                            if task_manager.is_cancel_requested():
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


register_runner("run_chatgpt_batch", run_chatgpt_batch)
register_runner("run_open_gmail_draft", run_open_gmail_draft)
register_runner("run_send_single_draft", run_send_single_draft)
register_runner("run_send_batch_drafts", run_send_batch_drafts)
