"""
Question & Answer Bank Module (reach/apply/question_bank.py).
Provides candidate option matching, Question Bank CRUD delegates,
and a single DB-first ChatGPT batch answering entrypoint for both UI and CLI.
"""

import json
import re
import time
from typing import Any, Dict, List, Optional
from playwright.sync_api import sync_playwright

from reach.apply.question_bank_store import (
    STANDARD_BASIC_QUESTIONS,
    TOMBSTONE_SETTING_KEY,
    normalize_question_key,
    infer_question_category,
    get_deleted_question_keys,
    add_to_deleted_question_keys,
    remove_from_deleted_question_keys,
    init_question_bank,
    upsert_screening_question,
    save_screening_answers,
    get_aggregated_question_bank,
    get_unanswered_screening_questions_count,
    lookup_answer_for_question,
    delete_screening_question,
    delete_screening_questions_batch,
)
from reach.core.browser import launch_browser_context
from reach.core.config import get_setting, is_headless
from reach.core.db import get_connection
from reach.outreach.chatgpt import (
    ASSISTANT_MSG_SELECTOR,
    PROMPT_BOX_SELECTOR,
    SEND_BTN_SELECTOR,
    dismiss_chatgpt_overlays,
    get_chatgpt_question_url,
    navigate_to_conversation,
)
from reach.outreach.questions import send_question_and_get_answer


def match_option_to_answer(answer: str, options: List[str], prompt: str = "") -> Optional[str]:
    """
    Intelligently match a stored Question Bank answer or candidate profile value
    to one of the available multiple-choice radio or dropdown options.
    Supports exact match, numeric experience ranges, notice period, yes/no semantics,
    and substring/token containment.
    """
    if not answer or not options:
        return None
    ans_clean = str(answer).strip()
    if not ans_clean:
        return None
    ans_low = ans_clean.lower()
    prompt_low = (prompt or "").lower()

    opt_map = [(opt, str(opt).strip().lower()) for opt in options if str(opt).strip()]
    if not opt_map:
        return None

    # 1. Exact match (case-insensitive)
    for orig, low in opt_map:
        if low == ans_low:
            return orig

    # 2. Number / Experience Range matching
    is_exp_q = any(k in prompt_low for k in ["experience", "year", "ctc", "salary"]) or any(k in ans_low for k in ["year", "exp", "lpa"])
    num_val = None
    m_ans = re.search(r'(\d+(?:\.\d+)?)', ans_clean)
    if m_ans:
        try:
            num_val = float(m_ans.group(1))
        except Exception:
            pass
    elif ans_low in ["0", "none", "no experience", "nil", "zero", "no", "nope"] and is_exp_q:
        num_val = 0.0

    if num_val is not None:
        if num_val == 0:
            for orig, low in opt_map:
                if any(k in low for k in ["no professional", "no experience", "none", "0 year", "0-", "zero"]):
                    return orig
            for orig, low in opt_map:
                if low in ["no", "none"]:
                    return orig

        for orig, low in opt_map:
            m_range = re.search(r'(\d+(?:\.\d+)?)\s*(?:[-–—]|to)\s*(\d+(?:\.\d+)?)', low)
            if m_range:
                try:
                    if float(m_range.group(1)) <= num_val <= float(m_range.group(2)):
                        return orig
                except Exception:
                    pass

        for orig, low in opt_map:
            m_less = re.search(r'(?:less than|<|under)\s*(\d+(?:\.\d+)?)', low)
            if m_less:
                try:
                    max_v = float(m_less.group(1))
                    if num_val < max_v and (num_val > 0 or not any("no" in o[1] or "none" in o[1] for o in opt_map)):
                        return orig
                except Exception:
                    pass

        for orig, low in opt_map:
            m_plus = re.search(r'(?:(\d+(?:\.\d+)?)\s*\+|\b(?:more than|>)\s*(\d+(?:\.\d+)?))', low)
            if m_plus:
                try:
                    min_v = float(m_plus.group(1) or m_plus.group(2))
                    if num_val >= min_v:
                        return orig
                except Exception:
                    pass

    # 3. Notice Period / Immediate Joiner handling
    if any(k in prompt_low for k in ["notice", "joiner", "immediate", "serving"]):
        if any(k in ans_low for k in ["immediate", "serving", "lwd", "15 days", "30 days", "0 days", "yes", "true"]):
            for orig, low in opt_map:
                if low in ["yes", "immediate", "serving notice period", "yes, immediate", "15-30 days", "< 15 days", "1- 15 days", "1-15 days"]:
                    return orig
                if "yes" in low:
                    return orig

    # 4. Affirmative / Negative matching
    is_affirmative = (
        ans_low in ["yes", "true", "y", "i do", "i have", "definitely", "open", "comfortable", "agreed", "sure"]
        or ans_low.startswith("yes,")
        or ans_low.startswith("yes ")
    )
    is_negative = (
        ans_low in ["no", "false", "n", "nope", "i have not", "none", "not yet", "not comfortable", "nil"]
        or ans_low.startswith("no,")
        or ans_low.startswith("no ")
    )

    if is_affirmative:
        for orig, low in opt_map:
            if low == "yes":
                return orig
        for orig, low in opt_map:
            if low.startswith("yes"):
                return orig
        for orig, low in opt_map:
            if "yes" in low:
                return orig

    if is_negative:
        for orig, low in opt_map:
            if low == "no":
                return orig
        for orig, low in opt_map:
            if low.startswith("no"):
                return orig
        for orig, low in opt_map:
            if "no" in low or "none" in low:
                return orig

    # 5. Substring / Prefix match
    for orig, low in opt_map:
        if len(low) >= 3 and low in ans_low:
            return orig
        if len(ans_low) >= 3 and ans_low in low:
            return orig

    # 6. Fallback word overlap
    ans_words = set(re.findall(r'\b\w{3,}\b', ans_low))
    if ans_words:
        best_opt = None
        best_score = 0.0
        for orig, low in opt_map:
            opt_words = set(re.findall(r'\b\w{3,}\b', low))
            if opt_words:
                overlap = len(ans_words.intersection(opt_words)) / max(len(ans_words), len(opt_words))
                if overlap > 0.6 and overlap > best_score:
                    best_score = overlap
                    best_opt = orig
        if best_opt:
            return best_opt

    return None


def get_stored_answers() -> Dict[str, str]:
    """Retrieve legacy saved answers JSON map from PostgreSQL settings if present."""
    raw = get_setting("screening_question_bank", "{}")
    try:
        data = json.loads(raw)
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def save_stored_answers(answers: Dict[str, str]) -> Dict[str, Any]:
    """Persist updated answers into PostgreSQL screening_questions table."""
    return save_screening_answers(answers)


def delete_question(key_or_id: str) -> bool:
    """Delete a single screening question by id or normalized key."""
    return delete_screening_question(key_or_id)


def delete_questions_batch(keys: List[str]) -> int:
    """Delete multiple screening questions by their keys or ids."""
    return delete_screening_questions_batch(keys)


def create_or_update_question(
    question_text: str,
    category: Optional[str] = None,
    answer: Optional[str] = None,
    default_placeholder: Optional[str] = None,
    options: Optional[List[str]] = None,
) -> Dict[str, Any]:
    """Manually insert or update a custom question into the Question Bank."""
    return upsert_screening_question(
        question_text=question_text,
        category=category,
        answer=answer,
        default_placeholder=default_placeholder,
        sample_job="Manual User Ingestion",
        options=options,
    )


def fetch_pending_questions(
    limit: Optional[int] = None,
    question_ids: Optional[List[str]] = None,
) -> List[Dict[str, Any]]:
    """Retrieve pending screening questions that have no existing answer."""
    params: List[Any] = []
    id_filter = ""
    if question_ids:
        id_filter = " AND (id = ANY(%s) OR question_key = ANY(%s))"
        params.extend([question_ids, question_ids])

    query = f"""
        SELECT id, question_key, question_text, options, occurrences, sample_jobs
        FROM screening_questions
        WHERE status = 'PENDING'
          AND (answer IS NULL OR answer = '')
          AND question_text NOT ILIKE '%%.pdf%%'
          AND question_text NOT ILIKE '%%.docx%%'
          AND question_text NOT ILIKE '%%.doc%%'
          AND question_text NOT ILIKE '%%.rtf%%'
          AND question_text NOT ILIKE '%%.odt%%'
          AND question_text NOT ILIKE '%%.txt%%'
          {id_filter}
        ORDER BY occurrences DESC, id ASC
    """
    if limit and limit > 0:
        query += " LIMIT %s"
        params.append(int(limit))

    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute(query, tuple(params))
            rows = cur.fetchall()

    questions: List[Dict[str, Any]] = []
    for q_id, q_key, q_text, options, occurrences, sample_jobs in rows:
        clean_text = (q_text or "").strip()
        if not clean_text or len(clean_text) < 3:
            continue
        if any(ext in clean_text.lower() for ext in [".pdf", ".docx", ".doc", ".rtf", ".odt", ".txt"]):
            continue
        questions.append({
            "id": q_id,
            "key": q_key,
            "question": clean_text,
            "options": options or [],
            "occurrences": occurrences,
            "sample_jobs": sample_jobs or [],
        })
    return questions


def _submit_chatgpt_prompt_and_wait(page, prompt_text: str, max_wait: int = 90) -> str:
    """Paste a batch prompt into ChatGPT and wait for streaming completion."""
    dismiss_chatgpt_overlays(page)
    page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=15000)
    prompt_box = page.locator(PROMPT_BOX_SELECTOR).first
    existing_count = page.locator(ASSISTANT_MSG_SELECTOR).count()

    try:
        page.evaluate(
            """({sel, text}) => {
                const el = document.querySelector(sel);
                if (!el) return false;
                el.focus();
                document.execCommand('selectAll', false, null);
                document.execCommand('insertText', false, text);
                el.dispatchEvent(new Event('input', { bubbles: true }));
                el.dispatchEvent(new Event('change', { bubbles: true }));
                return true;
            }""",
            {"sel": PROMPT_BOX_SELECTOR, "text": prompt_text.strip()},
        )
    except Exception:
        prompt_box.fill(prompt_text.strip())

    page.wait_for_timeout(1000)
    sent = False
    start_btn = time.time()
    while time.time() - start_btn < 6:
        btn = page.locator(SEND_BTN_SELECTOR).first
        if btn.count() > 0 and btn.is_visible():
            try:
                disabled = btn.evaluate("el => el.disabled || el.getAttribute('aria-disabled') === 'true'")
                if not disabled:
                    btn.click(timeout=3000)
                    sent = True
                    break
            except Exception:
                pass
        time.sleep(0.4)

    if not sent:
        prompt_box.focus()
        page.keyboard.press("Enter")

    time.sleep(3)
    elapsed = 0
    while elapsed < max_wait:
        time.sleep(2)
        elapsed += 2
        if page.is_closed():
            return "(Page closed)"
        try:
            stop_btn = page.locator("button[aria-label*='Stop' i], button[data-testid='stop-button']")
            if stop_btn.count() > 0 and stop_btn.first.is_visible():
                continue
        except Exception:
            pass
        try:
            new_msgs = page.locator(ASSISTANT_MSG_SELECTOR)
            if new_msgs.count() > existing_count or new_msgs.count() > 0:
                last_msg = new_msgs.last
                if len(last_msg.inner_text().strip()) > 10:
                    time.sleep(2)
                    return last_msg.inner_text().strip()
        except Exception:
            pass
    return "(Response completed or timed out)"


def feed_approved_questions(
    page=None,
    batch_size: int = 50,
    headless: Optional[bool] = None,
    dry_run: bool = False,
    logger=print,
) -> Dict[str, Any]:
    """Feed approved ANSWERED screening questions from DB to ChatGPT Custom GPT."""
    with get_connection() as conn:
        with conn.cursor() as cur:
            cur.execute("""
                SELECT question_text, answer
                FROM screening_questions
                WHERE status = 'ANSWERED' AND answer IS NOT NULL AND answer != ''
                ORDER BY updated_at ASC;
            """)
            pairs = [(r[0], r[1]) for r in cur.fetchall()]

    total_q = len(pairs)
    if total_q == 0 or dry_run:
        logger(f"📚 Approved Q&A pairs in DB: {total_q}" + (" [DRY RUN]" if dry_run else ""))
        return {"success": True, "fed": 0, "total": total_q, "dry_run": dry_run}

    def _run_batches(target_page):
        total_batches = (total_q + batch_size - 1) // batch_size
        for b_idx in range(total_batches):
            chunk = pairs[b_idx * batch_size : (b_idx + 1) * batch_size]
            start_num = b_idx * batch_size + 1
            header = (
                f"Please learn, memorize, and update your profile memory and knowledge base with these verified screening questions and answers "
                f"(Batch {b_idx + 1} of {total_batches}: Questions {start_num} to {start_num + len(chunk) - 1}).\n"
                f"Whenever you encounter any of these screening questions (or similar phrasing) in future job applications, always answer with the exact verified answer provided below:\n\n"
            )
            body = "\n\n".join(f"{i}. Q: {q}\nA: {a}" for i, (q, a) in enumerate(chunk, start=start_num))
            _submit_chatgpt_prompt_and_wait(target_page, header + body)
            logger(f"  ✓ Fed approved Q&A batch {b_idx + 1}/{total_batches} ({len(chunk)} pairs)")
            if b_idx < total_batches - 1:
                time.sleep(3)

        transition_prompt = (
            "Feeding is done now, lets start questionire again. I hope you know the 3 types of "
            "responses you should give and you'll follow the instrcutions which i gave you before "
            "like not to generate anything except the answer"
        )
        _submit_chatgpt_prompt_and_wait(target_page, transition_prompt)

    if page is not None:
        _run_batches(page)
    else:
        chatgpt_url = get_chatgpt_question_url()
        hl = is_headless() if headless is None else bool(headless)
        with sync_playwright() as playwright:
            context = launch_browser_context(playwright, headless=hl, sync_cookies_domains=["chatgpt.com", "openai.com"])
            own_page = context.pages[0] if context.pages else context.new_page()
            try:
                navigate_to_conversation(own_page, url=chatgpt_url)
                _run_batches(own_page)
            finally:
                context.close()

    return {"success": True, "fed": total_q, "total": total_q}


def answer_pending_questions(
    limit: Optional[int] = None,
    headless: Optional[bool] = None,
    delay: float = 2.0,
    dry_run: bool = False,
    question_ids: Optional[List[str]] = None,
    feed_then_answer: bool = False,
    task_manager: Optional[Any] = None,
    logger=print,
) -> Dict[str, Any]:
    """
    Canonical DB-first pending question answering function (called by both UI and CLI).
    - Strictly processes PENDING questions with empty answers.
    - Existing ANSWERED questions are never overwritten (`WHERE id = %s AND status = 'PENDING' AND (answer IS NULL OR answer = '')`).
    - Saves valid ChatGPT answers as 'AI_SUGGESTED', unreasonable ('WTF') as 'UNREASONABLE',
      and 'DONT_KNOW' remains 'PENDING'.
    """
    if task_manager:
        logger = task_manager.log

    pending = fetch_pending_questions(limit=limit, question_ids=question_ids)
    total_found = len(pending)
    logger(f"📋 Found {total_found} genuine PENDING question(s) in database.")

    if total_found == 0:
        return {
            "success": True,
            "total": 0,
            "answered": 0,
            "unreasonable": 0,
            "dont_know": 0,
            "failed": 0,
        }

    if dry_run:
        logger("\n🔍 DRY RUN MODE (no browser launched):")
        for i, q in enumerate(pending, 1):
            opts_str = f" [Options: {', '.join(q['options'])}]" if q["options"] else ""
            logger(f"  {i}. {q['question']}{opts_str} (occurrences: {q['occurrences']})")
        return {
            "success": True,
            "dry_run": True,
            "total": total_found,
            "answered": 0,
            "unreasonable": 0,
            "dont_know": 0,
            "failed": 0,
        }

    if task_manager:
        task_manager.start_task(
            f"AI Answer Pending Questions ({total_found})",
            total_items=total_found,
            short_name="Answer Questions",
        )

    chatgpt_url = get_chatgpt_question_url()
    hl = is_headless() if headless is None else bool(headless)
    answered_count = dont_know_count = wtf_count = failed_count = 0

    with sync_playwright() as playwright:
        context = launch_browser_context(
            playwright,
            headless=hl,
            sync_cookies_domains=["chatgpt.com", "openai.com"],
        )
        page = context.pages[0] if context.pages else context.new_page()

        try:
            navigate_to_conversation(page, url=chatgpt_url)
            dismiss_chatgpt_overlays(page)
            page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=15000)

            if feed_then_answer:
                logger("📚 Syncing approved Q&A pairs to ChatGPT before answering pending questions...")
                feed_approved_questions(page=page, dry_run=dry_run, logger=logger)

            with get_connection() as conn:
                with conn.cursor() as cur:
                    for idx, item in enumerate(pending, 1):
                        if task_manager:
                            task_manager.check_pause()
                            if task_manager.is_cancel_requested():
                                logger("🛑 Cancelled upon user request.")
                                break

                        qid = item["id"]
                        qkey = item["key"]
                        qtext = item["question"]
                        options = item["options"]

                        # DB-first check: verify still PENDING with no existing answer
                        cur.execute("SELECT status, answer FROM screening_questions WHERE id = %s;", (qid,))
                        db_row = cur.fetchone()
                        if not db_row or db_row[0] != "PENDING" or (db_row[1] and db_row[1].strip()):
                            logger(f"  ⏭ Skipping '{qtext[:50]}': already has existing status/answer in DB.")
                            continue

                        if page.is_closed():
                            page = context.new_page()
                            navigate_to_conversation(page, url=chatgpt_url)
                            dismiss_chatgpt_overlays(page)
                            page.wait_for_selector(PROMPT_BOX_SELECTOR, timeout=15000)

                        ans, status = send_question_and_get_answer(
                            page,
                            question_text=qtext,
                            options=options,
                            logger=logger,
                        )

                        if status == "WTF":
                            cur.execute("""
                                UPDATE screening_questions
                                SET status = 'UNREASONABLE', updated_at = CURRENT_TIMESTAMP
                                WHERE id = %s AND status = 'PENDING' AND (answer IS NULL OR answer = '');
                            """, (qid,))
                            conn.commit()
                            wtf_count += 1
                            logger(f"  🚫 [WTF] Marked as UNREASONABLE: '{qtext[:60]}'")
                        elif status == "DONT_KNOW":
                            dont_know_count += 1
                            logger(f"  ⚠️ [DONT_KNOW] Retained PENDING: '{qtext[:60]}'")
                        elif status == "OK" and ans:
                            cur.execute("""
                                UPDATE screening_questions
                                SET answer = %s, status = 'AI_SUGGESTED', updated_at = CURRENT_TIMESTAMP
                                WHERE id = %s AND status = 'PENDING' AND (answer IS NULL OR answer = '');
                            """, (ans, qid))
                            conn.commit()
                            remove_from_deleted_question_keys([qkey, qid, qtext])
                            answered_count += 1
                            logger(f"  ✓ [AI_SUGGESTED] '{qtext[:50]}' -> '{ans}'")
                        else:
                            failed_count += 1
                            logger(f"  ✗ [FAILED] Status={status} for '{qtext[:50]}'. Kept PENDING.")

                        if task_manager:
                            task_manager.update_progress(idx, f"[{idx}/{total_found}] {qtext[:40]}")
                        if idx < total_found and delay > 0:
                            time.sleep(delay)
        finally:
            context.close()

    if task_manager:
        task_manager.finish_task(
            f"Completed: {answered_count} AI suggestions, {wtf_count} unreasonable, {dont_know_count} skipped."
        )

    return {
        "success": True,
        "total": total_found,
        "answered": answered_count,
        "unreasonable": wtf_count,
        "dont_know": dont_know_count,
        "failed": failed_count,
    }
