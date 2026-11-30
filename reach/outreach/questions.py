"""
Question answering via ChatGPT for Screening Questions and Applications.
Handles prompt formatting, option appending, answer cleaning,
and determination of status (OK, DONT_KNOW, WTF, FAILED).
"""

import re
import time
from typing import List, Optional, Tuple
from playwright.sync_api import Page

from reach.outreach.chatgpt import (
    ASSISTANT_MSG_SELECTOR,
    PROMPT_BOX_SELECTOR,
    SEND_BTN_SELECTOR,
    dismiss_chatgpt_overlays,
    get_chatgpt_question_url,
    navigate_to_conversation,
)


def clean_chatgpt_answer(raw_text: str) -> str:
    """Clean and sanitize ChatGPT's raw response to extract only the answer."""
    if not raw_text:
        return ""
    ans = raw_text.strip()
    ans = re.sub(r"^```[a-zA-Z]*\n?", "", ans)
    ans = re.sub(r"\n?```$", "", ans)
    ans = re.sub(r"^>\s*", "", ans)
    ans = ans.strip("`'\"* \t\n")
    ans = re.sub(r"^(?:answer|ans)\s*:\s*", "", ans, flags=re.IGNORECASE).strip()
    ans = ans.strip("`'\"* \t\n")
    if len(ans.split()) <= 4 and ans.endswith(".") and not ans.endswith(".."):
        ans = ans[:-1].strip()
    return ans


def is_dont_know_response(text: str) -> bool:
    """Check if ChatGPT returned DONT_KNOW or user_response_needed indicating manual screening is required."""
    if not text:
        return False
    norm = text.lower().strip()
    norm = re.sub(r"[`'*_]", " ", norm)
    norm = re.sub(r"\s+", " ", norm).strip()
    return (
        "dont_know" in norm
        or "dont know" in norm
        or "don't know" in norm
        or "user_response_needed" in norm
        or "user response needed" in norm
        or norm == "dont_know"
        or norm == "dont know"
        or norm == "user_response_needed"
    )


def is_unreasonable_response(text: str) -> bool:
    """Check if ChatGPT returned WTF indicating the question is unreasonable/spam/abusive."""
    if not text:
        return False
    norm = text.lower().strip()
    norm = re.sub(r"[`'*_]", " ", norm)
    norm = re.sub(r"\s+", " ", norm).strip()
    tokens = norm.split()
    return (
        "wtf" in tokens
        or norm == "wtf"
        or norm.startswith("wtf")
        or "unreasonable" in norm
    )


def is_chatgpt_error_response(text: str) -> bool:
    """Check if ChatGPT returned a client-side or network error banner instead of a real response."""
    if not text:
        return False
    t = text.lower().strip()
    return any(err in t for err in [
        "this response couldn't load",
        "this response couldn’t load",
        "something went wrong",
        "an error occurred",
        "failed to generate",
        "unable to load conversation",
        "unable to load",
        "network error",
        "there was an error",
        "our systems are currently",
    ])


def is_user_response_needed(text: str) -> bool:
    """Check if ChatGPT returned user_response_needed or DONT_KNOW."""
    return is_dont_know_response(text)


def send_question_and_get_answer(
    page: Page,
    question_text: str,
    options: Optional[List[str]] = None,
    max_wait: int = 45,
    poll_interval: float = 1.0,
    logger=print,
) -> Tuple[Optional[str], str]:
    """
    Submit a raw question to the custom GPT chat and wait for the single clean answer.
    No extra system prompts are appended, adhering strictly to pre-configured chat behavior.
    Returns:
        (answer_string, status) where status in ('OK', 'DONT_KNOW', 'WTF', 'FAILED')
    """
    if not question_text or not question_text.strip():
        return None, "FAILED"

    prompt_to_send = question_text.strip()
    if options and len(options) > 0:
        clean_opts = [str(o).strip() for o in options if str(o).strip()]
        if clean_opts:
            prompt_to_send += f"\nOptions: {', '.join(clean_opts)}"

    existing_msgs = page.locator(ASSISTANT_MSG_SELECTOR)
    initial_count = existing_msgs.count()
    last_msg_id = ""
    initial_last_text = ""
    if initial_count > 0:
        try:
            last_msg = existing_msgs.last
            last_msg_id = last_msg.evaluate(
                "el => el.getAttribute('data-dil-message-id') || el.getAttribute('data-message-id') || el.closest('[data-dil-message-id]')?.getAttribute('data-dil-message-id') || ''"
            )
        except Exception:
            pass
        try:
            initial_last_text = existing_msgs.last.inner_text().strip()
        except Exception:
            pass

    try:
        dismiss_chatgpt_overlays(page)
        page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=12000)
    except Exception:
        logger(f"  ⚠️ Prompt box not found on ChatGPT page (url: {page.url}, title: {page.title()})")
        return None, "FAILED"

    prompt_box = page.locator(PROMPT_BOX_SELECTOR).last
    try:
        prompt_box.click(force=True, timeout=5000)
    except Exception:
        pass
    page.wait_for_timeout(250)

    inserted = False
    try:
        inserted = page.evaluate("""({sel, text}) => {
            const els = document.querySelectorAll(sel);
            if (!els.length) return false;
            const el = els[els.length - 1];
            el.focus();
            document.execCommand('selectAll', false, null);
            const ok = document.execCommand('insertText', false, text);
            el.dispatchEvent(new Event('input', { bubbles: true }));
            el.dispatchEvent(new Event('change', { bubbles: true }));
            return ok;
        }""", {"sel": PROMPT_BOX_SELECTOR, "text": prompt_to_send})
    except Exception:
        inserted = False

    current_prompt_text = ""
    try:
        current_prompt_text = prompt_box.inner_text().strip()
    except Exception:
        pass

    if not inserted or not current_prompt_text:
        try:
            prompt_box.click()
            lines = prompt_to_send.split("\n")
            for i, line in enumerate(lines):
                if i > 0:
                    page.keyboard.press("Shift+Enter")
                    page.wait_for_timeout(20)
                if line:
                    page.keyboard.insert_text(line)
            current_prompt_text = prompt_box.inner_text().strip()
        except Exception:
            pass

    page.wait_for_timeout(400)

    sent = False
    start_btn = time.time()
    while time.time() - start_btn < 3:
        btn = page.locator(SEND_BTN_SELECTOR).first
        if btn.count() > 0 and btn.is_visible():
            try:
                is_disabled = btn.evaluate("el => el.disabled || el.getAttribute('aria-disabled') === 'true' || el.classList.contains('opacity-50')")
            except Exception:
                is_disabled = False
            if not is_disabled:
                try:
                    btn.click(timeout=2000)
                    sent = True
                    break
                except Exception:
                    pass
        time.sleep(0.3)

    if not sent:
        try:
            prompt_box.focus()
            page.keyboard.press("Enter")
            sent = True
        except Exception:
            pass

    page.wait_for_timeout(800)

    elapsed = 0.0
    has_streamed = False
    response_text = ""

    while elapsed < max_wait:
        time.sleep(poll_interval)
        elapsed += poll_interval

        if page.is_closed():
            logger("  ⚠️ ChatGPT page was closed.")
            return None, "FAILED"

        try:
            retry_btn = page.locator("button:has-text('Retry')")
            if retry_btn.count() > 0 and retry_btn.last.is_visible():
                try:
                    retry_btn.last.click(timeout=1000)
                    time.sleep(1.0)
                except Exception:
                    pass

            stop_btn = page.locator(
                "button[aria-label*='Stop' i], button[data-testid='stop-button'], button[aria-label*='stop' i]"
            )
            is_streaming = stop_btn.count() > 0 and stop_btn.first.is_visible()
            if is_streaming:
                has_streamed = True
                continue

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

                is_new = (
                    (new_last_id and last_msg_id and new_last_id != last_msg_id)
                    or current_count > initial_count
                    or (has_streamed and current_last_text != initial_last_text)
                    or (current_last_text and current_last_text != initial_last_text and not is_streaming)
                )

                if is_new and current_last_text and not is_streaming:
                    md_el = last_msg.locator(".markdown, [class*='MarkdownRoot']")
                    if md_el.count() > 0:
                        response_text = md_el.first.inner_text().strip()
                    else:
                        response_text = current_last_text

                    if response_text:
                        if current_count > initial_count or (new_last_id and new_last_id != last_msg_id) or response_text != initial_last_text:
                            break
        except Exception as e:
            if "closed" in str(e).lower() or page.is_closed():
                logger(f"  ⚠️ Browser/Page closed during wait: {e}")
                return None, "FAILED"

    if not response_text:
        current_msgs = page.locator(ASSISTANT_MSG_SELECTOR)
        if current_msgs.count() > initial_count:
            last_msg = current_msgs.last
            md_el = last_msg.locator(".markdown, [class*='MarkdownRoot']")
            response_text = md_el.first.inner_text().strip() if md_el.count() > 0 else last_msg.inner_text().strip()

    clean_ans = clean_chatgpt_answer(response_text)
    if is_chatgpt_error_response(clean_ans):
        logger(f"  ⚠️ ChatGPT returned an error message ('{clean_ans}'). Left as PENDING.")
        return None, "FAILED"

    if is_unreasonable_response(clean_ans):
        logger(f"  🚫 ChatGPT classified question as unreasonable ('WTF'): {clean_ans}")
        return None, "WTF"

    if is_dont_know_response(clean_ans):
        logger(f"  ⚠️ ChatGPT responded 'DONT_KNOW': {clean_ans}")
        return None, "DONT_KNOW"

    if clean_ans:
        return clean_ans, "OK"

    return None, "FAILED"


def ask_chatgpt_for_question_answer(
    context,
    question_text: str,
    options: Optional[List[str]] = None,
    logger=print,
) -> Tuple[Optional[str], str]:
    """
    High-level automation helper to query the dedicated ChatGPT question answering conversation.
    Reuses an open ChatGPT tab or creates one in current Playwright Firefox context.
    Returns:
        (answer_string, status_code) where status_code in ('OK', 'DONT_KNOW', 'WTF', 'FAILED')
    """
    if not context:
        logger("  ⚠️ No browser context provided for ChatGPT question answering.")
        return None, "FAILED"

    target_url = get_chatgpt_question_url()
    chat_page = None

    try:
        chat_id = ""
        if "/c/" in target_url:
            chat_id = target_url.split("/c/")[-1].split("?")[0].strip("/")

        for p in context.pages:
            try:
                p_url = p.url or ""
                if chat_id and chat_id in p_url:
                    chat_page = p
                    break
                elif "6a8fb276-b04c-83ee-92e1-89ef66d86bcd" in p_url:
                    chat_page = p
                    break
            except Exception:
                pass

        if not chat_page:
            logger("  Opening dedicated ChatGPT question answering chat...")
            chat_page = context.new_page()
            navigate_to_conversation(chat_page, url=target_url)
        else:
            try:
                dismiss_chatgpt_overlays(chat_page)
                chat_page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=4000)
            except Exception:
                try:
                    chat_page.goto(target_url, wait_until="commit", timeout=20000)
                    chat_page.wait_for_timeout(3000)
                    dismiss_chatgpt_overlays(chat_page)
                    chat_page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=15000)
                except Exception:
                    pass

        ans, status = send_question_and_get_answer(
            chat_page,
            question_text=question_text,
            options=options,
            logger=logger,
        )
        return ans, status
    except Exception as e:
        logger(f"  Notice querying ChatGPT for question: {e}")
        return None, "FAILED"


def ask_chatgpt_for_reason_for_applying(
    context,
    jd_text: str,
    logger=print,
) -> str:
    """
    Query ChatGPT to generate a concise, tailored reason for applying based on the JD.
    Directive format: {jd_text}\n\nNeed reason for applying
    """
    clean_jd = (jd_text or "").strip()
    if not clean_jd:
        clean_jd = "Software engineering and full-stack development role."

    prompt_to_send = f"{clean_jd}\n\nNeed reason for applying"
    logger("  🤖 Requesting tailored 'Reason for applying' from ChatGPT...")

    chat_page = None
    target_url = get_chatgpt_question_url()

    try:
        if context:
            for p in context.pages:
                try:
                    p_url = p.url or ""
                    if "chatgpt.com" in p_url:
                        chat_page = p
                        break
                except Exception:
                    pass

            if not chat_page:
                chat_page = context.new_page()
                navigate_to_conversation(chat_page, url=target_url)
            else:
                try:
                    dismiss_chatgpt_overlays(chat_page)
                    chat_page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=4000)
                except Exception:
                    try:
                        chat_page.goto(target_url, wait_until="commit", timeout=20000)
                        chat_page.wait_for_timeout(3000)
                        dismiss_chatgpt_overlays(chat_page)
                        chat_page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=15000)
                    except Exception:
                        pass

        if chat_page:
            ans, status = send_question_and_get_answer(
                chat_page,
                question_text=prompt_to_send,
                logger=logger,
            )
            if ans and status == "OK":
                clean_reason = ans.strip().strip('"\'')
                try:
                    import subprocess
                    subprocess.run(["pbcopy"], input=clean_reason, text=True, check=False)
                    logger("    📋 Copied generated reason to system clipboard (pbcopy)")
                except Exception:
                    pass
                return clean_reason
    except Exception as e:
        logger(f"  Notice querying ChatGPT for reason: {e}")

    fallback = (
        "With hands-on experience building full-stack web applications, robust RESTful APIs, and scalable "
        "cloud infrastructure, I possess the direct technical background and problem-solving skills required "
        "to deliver immediate value to your engineering team."
    )
    try:
        import subprocess
        subprocess.run(["pbcopy"], input=fallback, text=True, check=False)
    except Exception:
        pass
    return fallback
