"""
ChatGPT browser interaction driver.
Manages navigation, session persistence, conversation rotation,
overlay dismissal, prompt injection, and response streaming.
"""

import time
from typing import Optional, Tuple
from playwright.sync_api import Page

from reach.core.config import get_setting

DEFAULT_CHATGPT_QUESTION_URL = (
    "https://chatgpt.com/g/g-p-6a6af7de9a388191ba79d3cb135d6bc6-important/c/6a8fb276-b04c-83ee-92e1-89ef66d86bcd"
)

PROMPT_BOX_SELECTOR = (
    "#prompt-textarea, "
    "[data-testid='prompt-textarea'], "
    "form[data-chatgpt-composer] div.ProseMirror[contenteditable='true'], "
    "form div.ProseMirror[contenteditable='true'], "
    "div.ProseMirror[role='textbox'][contenteditable='true']:not([contenteditable='false']), "
    "div[contenteditable='true'][role='textbox']"
)

SEND_BTN_SELECTOR = (
    "button[aria-label='Send'], "
    "form[data-chatgpt-composer] button[type='submit'], "
    "button[data-testid='send-button'], "
    "form button[aria-label='Send prompt'], "
    "form button[data-testid='send-button'], "
    "form button[data-testid='fruitjuice-send-button'], "
    "form button[type='submit']"
)

ASSISTANT_MSG_SELECTOR = (
    "[data-message-author-role='assistant'], "
    "[data-markdown-text-style='assistant-message'], "
    "div[data-dil-message-id]:not([data-message-author-role='user'])"
)

CONVERSATION_LIMIT_PATTERNS = [
    "reached the message limit",
    "reached its limit",
    "conversation limit",
    "too long. please start a new chat",
    "too long, please start a new chat",
    "conversation is too long",
    "start a new chat to continue",
    "maximum number of messages",
    "you've reached the limit for this chat",
    "you've reached your limit for this chat",
    "you've reached your usage limit",
    "limit reached for this chat",
]


def get_default_chatgpt_url() -> str:
    """Retrieve custom GPT URL from database settings, falling back to config or default."""
    try:
        val = get_setting("chatgpt_url")
        if val:
            return val
    except Exception:
        pass
    try:
        from reach.core.config import load_config
        val = load_config().get("chatgpt_url")
        if val:
            return val
    except Exception:
        pass
    return "https://chatgpt.com"


def get_chatgpt_question_url() -> str:
    """Retrieve custom GPT URL for question answering from database settings or default."""
    try:
        val = get_setting("chatgpt_question_url")
        if val and val.strip():
            return val.strip()
    except Exception:
        pass
    try:
        from reach.core.config import load_config
        val = load_config().get("chatgpt_question_url")
        if val and val.strip():
            return val.strip()
    except Exception:
        pass
    return DEFAULT_CHATGPT_QUESTION_URL


def get_custom_gpt_base_url(url: Optional[str] = None) -> str:
    """Extract base Custom GPT URL by stripping conversation thread /c/<id>."""
    target = (url or get_default_chatgpt_url() or "").strip()
    if not target or "example-chat-id" in target:
        return "https://chatgpt.com"
    if "/c/" in target:
        return target.split("/c/")[0].rstrip("/")
    return target.rstrip("/")


def dismiss_chatgpt_overlays(page: Page):
    """Dismiss any onboarding modals, banners, or dialogs blocking the ChatGPT composer."""
    dismiss_selectors = [
        "button:has-text('Okay, let\\'s go')",
        "button:has-text('Got it')",
        "button:has-text('Next')",
        "button:has-text('Done')",
        "button:has-text('Accept all')",
        "button:has-text('Accept')",
        "button:has-text('Stay logged out')",
        "button:has-text('Continue without logging in')",
        "button[aria-label='Close dialog']",
        "button[aria-label='Close']",
        "button[aria-label*='Close canvas' i]",
        "button[aria-label*='Close writing block' i]",
        "button[data-testid='close-canvas-button']",
        "div[role='dialog'] button:has-text('Close')",
    ]
    for sel in dismiss_selectors:
        try:
            btn = page.locator(sel).first
            if btn.count() > 0 and btn.is_visible():
                btn.click(timeout=800)
                page.wait_for_timeout(300)
        except Exception:
            pass


def is_chatgpt_conversation_limit(page: Page, text: str = "") -> bool:
    """Check if ChatGPT conversation message limit has been reached."""
    if text:
        t_low = text.lower()
        if any(p in t_low for p in CONVERSATION_LIMIT_PATTERNS):
            return True

    # 1. Check message list or composer for explicit limit banner/alert
    try:
        limit_banners = page.locator(
            "main div:has-text('reached the message limit'), "
            "main div:has-text('conversation is too long'), "
            "main div:has-text('reached your limit for this chat'), "
            "div[role='alert']:has-text('limit'), "
            "form button:has-text('Start new chat'), "
            "main button:has-text('Start new chat')"
        )
        if limit_banners.count() > 0 and limit_banners.first.is_visible():
            return True
    except Exception:
        pass

    # 2. Check prompt box placeholder
    try:
        box = page.locator(PROMPT_BOX_SELECTOR).last
        if box.count() > 0:
            placeholder = (box.get_attribute("placeholder") or "").lower()
            if any(p in placeholder for p in ["reached the message limit", "conversation is too long", "start a new chat"]):
                return True
    except Exception:
        pass

    # 3. Check the latest assistant message if text wasn't passed
    try:
        last_msg = page.locator(ASSISTANT_MSG_SELECTOR).last
        if last_msg.count() > 0 and last_msg.is_visible():
            last_text = (last_msg.inner_text() or "").lower()
            if any(p in last_text for p in CONVERSATION_LIMIT_PATTERNS):
                return True
    except Exception:
        pass

    return False


def rotate_to_new_chatgpt_conversation(page: Page, url: Optional[str] = None) -> str:
    """
    Navigate to the base Custom GPT URL to create a fresh conversation thread,
    wait for prompt box readiness, and persist the new thread URL in settings.
    """
    base_url = get_custom_gpt_base_url(url)
    print(f"  🔄 [ChatGPT New Chat] Creating fresh conversation thread at: {base_url}")
    try:
        from reach.core.queue import task_queue
        task_queue.log("  🔄 [New Chat Created] Limit reached. Rotating to fresh ChatGPT conversation...")
    except Exception:
        pass

    try:
        page.goto(base_url, wait_until="commit", timeout=30000)
        page.wait_for_timeout(4000)
        dismiss_chatgpt_overlays(page)
        page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=20000)
        print("  ✓ Fresh ChatGPT conversation ready.")
        return page.url
    except Exception as e:
        print(f"  ⚠️ Error opening new chat: {e}")
        raise


def navigate_to_conversation(page: Page, url: Optional[str] = None, timeout: int = 30000):
    """Navigate to the dedicated custom GPT conversation and ensure ready state."""
    target_url = url or get_default_chatgpt_url()
    if not target_url or "example-chat-id" in target_url:
        raise ValueError(
            "ChatGPT Custom GPT URL is not configured. Please set your Custom GPT Chat Link in Settings or PostgreSQL."
        )
    print("Opening ChatGPT conversation...")
    page.goto(target_url, wait_until="commit", timeout=timeout)
    page.wait_for_timeout(5000)

    # Verify login
    login_btn = page.locator("button:has-text('Log in')")
    if login_btn.count() > 0 and login_btn.first.is_visible():
        raise RuntimeError("Not logged in to ChatGPT! Please log in manually in the Firefox window.")

    # Dismiss any transient retry prompts or banners if present
    retry_btn = page.locator("button:has-text('Retry')")
    if retry_btn.count() > 0 and retry_btn.last.is_visible():
        try:
            retry_btn.last.click(timeout=1500)
            page.wait_for_timeout(2000)
        except Exception:
            pass

    # Wait for prompt box
    page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=20000)
    print("✓ ChatGPT conversation loaded and prompt box ready.")


def _send_prompt_and_wait_response(
    page: Page,
    prompt_text: str,
    max_wait: int = 120,
    poll_interval: int = 2,
) -> Tuple[str, str]:
    """
    Internal helper to submit a prompt to the active ChatGPT conversation and wait for completion.
    Supports both traditional streaming chat messages and Canvas writing blocks.
    """
    from reach.outreach.writer import parse_email_response

    # 1. Record existing state before sending prompt
    wbs_loc = page.locator("[data-testid='chatgpt-writing-block'], .group\\/writing-block-surface")
    initial_wb_count = wbs_loc.count()
    initial_wb_text = ""
    if initial_wb_count > 0:
        try:
            initial_wb_text = wbs_loc.last.inner_text().strip()
        except Exception:
            pass

    existing_msgs = page.locator(ASSISTANT_MSG_SELECTOR)
    initial_count = existing_msgs.count()
    last_msg_id = ""
    initial_last_text = ""
    if initial_count > 0:
        try:
            last_msg_id = existing_msgs.last.evaluate(
                "el => el.getAttribute('data-dil-message-id') || el.getAttribute('data-message-id') || el.closest('[data-dil-message-id]')?.getAttribute('data-dil-message-id') || ''"
            )
        except Exception:
            pass
        try:
            initial_last_text = existing_msgs.last.inner_text().strip()
        except Exception:
            pass

    # Pre-check: if conversation limit is already reached on the page, rotate first!
    if is_chatgpt_conversation_limit(page):
        print("    ⚠️ Conversation limit already present before sending. Rotating to new chat...")
        try:
            from reach.core.queue import task_queue
            task_queue.log("  ⚠️ [Limit Reached] ChatGPT conversation limit reached. Rotating to fresh chat...")
        except Exception:
            pass
        rotate_to_new_chatgpt_conversation(page)
        return _send_prompt_and_wait_response(page, prompt_text, max_wait=max_wait, poll_interval=poll_interval)

    # 2. Focus prompt box
    prompt_box = page.locator(PROMPT_BOX_SELECTOR).last
    try:
        prompt_box.click(force=True, timeout=3000)
    except Exception:
        try:
            prompt_box.focus()
        except Exception:
            pass
    page.wait_for_timeout(300)

    # 3. Fast & Safe insert into ProseMirror contenteditable
    inserted = False
    try:
        inserted = page.evaluate("""({sel, text}) => {
            const els = Array.from(document.querySelectorAll(sel));
            const el = els.find(e => e.getAttribute('contenteditable') === 'true' || e.tagName === 'TEXTAREA') || els[els.length - 1];
            if (!el) return false;
            el.focus();

            // Method A: Synthetic Clipboard paste event (ProseMirror native multiline handler)
            try {
                const dt = new DataTransfer();
                dt.setData('text/plain', text);
                const ev = new ClipboardEvent('paste', { bubbles: true, cancelable: true, clipboardData: dt });
                el.dispatchEvent(ev);
                if (el.innerText && el.innerText.trim().length > 10) return true;
            } catch (e) {}

            // Method B: execCommand
            try {
                document.execCommand('selectAll', false, null);
                const ok = document.execCommand('insertText', false, text);
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                if (ok && el.innerText && el.innerText.trim().length > 10) return true;
            } catch (e) {}

            return false;
        }""", {"sel": PROMPT_BOX_SELECTOR, "text": prompt_text.strip()})
    except Exception as eval_err:
        print(f"    execCommand/paste insert notice: {eval_err}")
        inserted = False

    # Verify text populated in prompt box
    current_prompt_text = ""
    try:
        current_prompt_text = prompt_box.inner_text().strip()
    except Exception:
        pass

    if not inserted or not current_prompt_text:
        # Fallback 1: keyboard.insert_text
        try:
            prompt_box.focus()
            page.keyboard.insert_text(prompt_text.strip())
            current_prompt_text = prompt_box.inner_text().strip()
        except Exception:
            pass

    if not current_prompt_text:
        # Fallback 2: type line-by-line with Shift+Enter
        try:
            prompt_box.focus()
            lines = prompt_text.strip().split("\n")
            for i, line in enumerate(lines):
                if i > 0:
                    page.keyboard.press("Shift+Enter")
                    page.wait_for_timeout(20)
                if line:
                    page.keyboard.insert_text(line)
            current_prompt_text = prompt_box.inner_text().strip()
        except Exception:
            pass

    page.wait_for_timeout(600)

    # 4. Click Send Button or press Enter
    sent = False
    start_btn = time.time()
    while time.time() - start_btn < 4:
        btn = page.locator(SEND_BTN_SELECTOR).first
        if btn.count() > 0 and btn.is_visible():
            try:
                is_disabled = btn.evaluate("el => el.disabled || el.getAttribute('aria-disabled') === 'true' || el.classList.contains('opacity-50')")
            except Exception:
                is_disabled = False
            if not is_disabled:
                try:
                    btn.click(timeout=3000)
                    sent = True
                    break
                except Exception:
                    pass
        time.sleep(0.4)

    if not sent:
        print("    Send button not clickable or delayed; pressing Enter in prompt box...")
        try:
            prompt_box.focus()
            page.keyboard.press("Enter")
            sent = True
        except Exception as enter_err:
            print(f"    Press Enter fallback failed: {enter_err}")

    page.wait_for_timeout(1000)

    # 5. Wait for Response Generation
    elapsed = 0
    response_text = ""
    has_streamed = False

    while elapsed < max_wait:
        time.sleep(poll_interval)
        elapsed += poll_interval

        # Check for transient retry button
        retry_btn = page.locator("button:has-text('Retry')")
        if retry_btn.count() > 0 and retry_btn.last.is_visible():
            try:
                retry_btn.last.click(timeout=1500)
                time.sleep(1.0)
            except Exception:
                pass

        # Check if conversation limit was reached while waiting
        if is_chatgpt_conversation_limit(page):
            print("    ⚠️ Conversation limit detected while waiting. Rotating to new chat...")
            try:
                from reach.core.queue import task_queue
                task_queue.log("  ⚠️ [Limit Reached] ChatGPT conversation limit reached. Rotating to fresh chat...")
            except Exception:
                pass
            rotate_to_new_chatgpt_conversation(page)
            return _send_prompt_and_wait_response(page, prompt_text, max_wait=max_wait, poll_interval=poll_interval)

        if elapsed % 10 == 0:
            print(f"    ...waiting for ChatGPT response ({elapsed}s)")
            try:
                from reach.core.queue import task_queue
                task_queue.log(f"    ...waiting for ChatGPT response ({elapsed}s)")
            except Exception:
                pass

        # Check if currently streaming
        stop_btn = page.locator(
            "button[aria-label*='Stop' i], "
            "button[data-testid='stop-button'], "
            "button[aria-label*='stop' i]"
        )
        is_streaming = stop_btn.count() > 0 and stop_btn.first.is_visible()
        if is_streaming:
            has_streamed = True
            print(f"    ...streaming response ({elapsed}s)")
            continue

        # Check Canvas Writing Blocks
        cur_wbs = page.locator("[data-testid='chatgpt-writing-block'], .group\\/writing-block-surface")
        cur_wb_count = cur_wbs.count()
        if cur_wb_count > 0:
            last_wb = cur_wbs.last
            try:
                cur_wb_text = last_wb.inner_text().strip()
            except Exception:
                cur_wb_text = ""

            is_wb_updated = (cur_wb_count > initial_wb_count) or (has_streamed and cur_wb_text != initial_wb_text) or (cur_wb_text != initial_wb_text and len(cur_wb_text) > 40)
            if is_wb_updated and len(cur_wb_text) > 40:
                pm = last_wb.locator(".ProseMirror")
                if pm.count() > 0:
                    pm_text = pm.inner_text().strip()
                    header = last_wb.locator("header, div[class*='header']").first
                    header_text = header.inner_text().strip() if header.count() > 0 else ""
                    if header_text and header_text not in pm_text:
                        response_text = f"{header_text}\n\n{pm_text}"
                    else:
                        response_text = pm_text
                else:
                    response_text = cur_wb_text

                if response_text and response_text != initial_wb_text:
                    print(f"    ✓ Received writing block response ({elapsed}s, {len(response_text)} chars)")
                    break

        # Check Standard & Modern Assistant Chat Messages
        current_msgs = page.locator(ASSISTANT_MSG_SELECTOR)
        current_count = current_msgs.count()
        if current_count > 0:
            last_msg = current_msgs.last
            try:
                new_last_id = last_msg.evaluate(
                    "el => el.getAttribute('data-dil-message-id') || el.getAttribute('data-message-id') || el.closest('[data-dil-message-id]')?.getAttribute('data-dil-message-id') || ''"
                )
            except Exception:
                new_last_id = ""

            try:
                current_last_text = last_msg.inner_text().strip()
            except Exception:
                current_last_text = ""

            is_new_message = (
                (new_last_id and last_msg_id and new_last_id != last_msg_id)
                or current_count > initial_count
                or (has_streamed and current_last_text != initial_last_text)
                or (
                    current_last_text
                    and current_last_text != initial_last_text
                    and (
                        len(current_last_text) > 15
                        or "unsuitable" in current_last_text.lower()
                        or "not suitable" in current_last_text.lower()
                    )
                )
            )

            if is_new_message:
                md_el = last_msg.locator(".markdown, [class*='MarkdownRoot']")
                if md_el.count() > 0:
                    response_text = md_el.first.inner_text().strip()
                else:
                    response_text = current_last_text

                if response_text and response_text != initial_last_text:
                    print(f"    ✓ Received assistant response ({elapsed}s, {len(response_text)} chars)")
                    break

    if not response_text:
        cur_wbs = page.locator("[data-testid='chatgpt-writing-block'], .group\\/writing-block-surface")
        if cur_wbs.count() > 0:
            last_wb = cur_wbs.last
            pm = last_wb.locator(".ProseMirror")
            response_text = pm.inner_text().strip() if pm.count() > 0 else last_wb.inner_text().strip()

        if not response_text:
            current_msgs = page.locator(ASSISTANT_MSG_SELECTOR)
            if current_msgs.count() > initial_count:
                last_msg = current_msgs.last
                md_el = last_msg.locator(".markdown, [class*='MarkdownRoot']")
                response_text = md_el.first.inner_text().strip() if md_el.count() > 0 else last_msg.inner_text().strip()

    if not response_text:
        raise TimeoutError("Timed out waiting for ChatGPT response (no new assistant reply or writing block was generated).")

    if is_chatgpt_conversation_limit(page, response_text):
        print("    ⚠️ Detected conversation limit in response. Rotating to new chat and retrying...")
        try:
            from reach.core.queue import task_queue
            task_queue.log("  ⚠️ [Limit Reached] Conversation limit detected in response. Rotating to fresh chat...")
        except Exception:
            pass
        rotate_to_new_chatgpt_conversation(page)
        return _send_prompt_and_wait_response(page, prompt_text, max_wait=max_wait, poll_interval=poll_interval)

    # Persist updated ChatGPT URL in settings if conversation ID changed
    try:
        cur_url = (page.url or "").strip()
        if "/c/" in cur_url and cur_url != get_default_chatgpt_url():
            from reach.core.config import set_setting
            set_setting("chatgpt_url", cur_url)
    except Exception:
        pass

    subject, body = parse_email_response(response_text)

    # Copy to system clipboard via pbcopy on macOS
    try:
        import subprocess
        full_clipboard_text = f"Subject: {subject}\n\n{body}" if (subject and subject != "UNSUITABLE_JD") else response_text
        subprocess.run(["pbcopy"], input=full_clipboard_text, text=True, check=False)
        print("    📋 Copied generated response to system clipboard (pbcopy)")
    except Exception:
        pass

    return subject, body
