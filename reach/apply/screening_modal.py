"""
Screening questionnaire modal inspection and handling for LinkedIn Easy Apply.
Extracts questions, detects closed/already-applied jobs, queries Question Bank
with ChatGPT fallback (DB-first), and handles multi-step form steps.
"""

import re
from typing import Any, Dict, List, Optional, Tuple
from playwright.sync_api import Page

from reach.apply.form_filler import resolve_field_value
from reach.outreach.questions import ask_chatgpt_for_question_answer
from src.db.question_bank import lookup_answer_for_question, upsert_screening_question
from src.services.question_bank_service import match_option_to_answer

STANDARD_SKIP_TERMS = [
    "select language", "search", "photo", "terms", "agree", "privacy", "drag and drop", "upload resume"
]
BASIC_PROFILE_TERMS = [
    "first name", "last name", "phone", "mobile", "email", "resume",
    "country code", "contact info", "headline", "summary",
    "city", "location", "address", "state", "postal", "zip"
]
DOCUMENT_EXTS = (".pdf", ".docx", ".doc", ".rtf", ".odt", ".txt")


def _is_skip_label(text: str) -> bool:
    t = (text or "").lower().strip()
    if not t or len(t) < 2:
        return True
    if any(ext in t for ext in DOCUMENT_EXTS):
        return True
    for s in STANDARD_SKIP_TERMS:
        if s == "search":
            if re.search(r'\bsearch\b', t) and "elasticsearch" not in t:
                return True
        elif s in t:
            return True
    if any(s in t for s in ["resume", "choose a resume", "select a resume", "uploaded resume", "choose resume", "cv"]):
        return True
    return False


def _is_basic_profile_field(text: str) -> bool:
    t = (text or "").lower().strip()
    return any(b in t for b in BASIC_PROFILE_TERMS)


def inspect_easy_apply_modal(page: Page) -> Dict[str, Any]:
    """
    Inspect the Easy Apply modal dialog for multi-step questions and determine
    if it can be auto-submitted or if it requires custom questionnaire answers.
    """
    questions: List[str] = []
    custom_questions: List[str] = []

    def add_question(raw_label: str):
        cleaned = raw_label.strip()
        if not cleaned or len(cleaned) < 2:
            return
        cleaned_low = cleaned.lower()
        if any(ext in cleaned_low for ext in DOCUMENT_EXTS[:5]):
            return
        if any(skip in cleaned_low for skip in STANDARD_SKIP_TERMS):
            return
        if any(r in cleaned_low for r in ["choose a resume", "select a resume", "uploaded resume", "choose resume"]):
            return
        if cleaned not in questions:
            questions.append(cleaned)
        if not _is_basic_profile_field(cleaned) and cleaned not in custom_questions:
            custom_questions.append(cleaned)

    try:
        for l in page.locator("label:visible").all():
            try:
                add_question(l.inner_text().strip())
            except Exception:
                pass
    except Exception:
        pass

    try:
        for inp in page.locator("input:visible, select:visible, textarea:visible").all():
            try:
                inp_id = inp.get_attribute("id") or ""
                placeholder = inp.get_attribute("placeholder") or ""
                if inp_id == "_r_3_" or "search" in placeholder.lower() or "search" in inp_id.lower() or "global-nav" in inp_id.lower():
                    continue
                add_question(inp.get_attribute("aria-label") or placeholder or "")
            except Exception:
                pass
    except Exception:
        pass

    try:
        for rg in page.locator("fieldset:visible, [role='radiogroup']:visible").all():
            try:
                radio_labels = rg.locator("div[role='radio']:visible, label:visible, p:visible").all()
                if any(any(ext in (ro.inner_text() or "").lower() for ext in (".pdf", ".docx", ".doc")) for ro in radio_labels):
                    continue
                ltxt = ""
                legend = rg.locator("legend")
                if legend.count() > 0:
                    ltxt = legend.first.inner_text().strip()
                if not ltxt:
                    ltxt = rg.get_attribute("aria-label") or ""
                if not ltxt:
                    r = rg.locator("div[role='radio'][aria-label], input[type='radio'][aria-label]").first
                    if r.count() > 0:
                        ltxt = r.get_attribute("aria-label") or ""
                if not ltxt:
                    pre_el = rg.locator("xpath=preceding::p[1] | preceding::h3[1] | preceding::label[1]").first
                    if pre_el.count() > 0:
                        ltxt = pre_el.inner_text().strip()
                if ltxt:
                    add_question(ltxt)
            except Exception:
                pass
    except Exception:
        pass

    return {
        "has_modal": True,
        "requires_questionnaire": len(custom_questions) > 0,
        "questions": questions,
        "custom_questions": custom_questions,
    }


def detect_closed_job_reason(page: Page) -> Optional[str]:
    """Check if the LinkedIn job page indicates the job is closed or expired."""
    try:
        flavor_loc = page.locator('.closed-job__flavor--closed, figcaption.closed-job__flavor--closed, figure.closed-job')
        if flavor_loc.count() > 0:
            for i in range(flavor_loc.count()):
                txt = flavor_loc.nth(i).inner_text().strip()
                if txt:
                    return txt
    except Exception:
        pass

    phrases = [
        "Not currently accepting applications",
        "No longer accepting applications",
        "This job is no longer available",
        "This job has expired",
        "This job is closed",
        "This posting is closed",
    ]
    for p in phrases:
        try:
            loc = page.locator(f'text="{p}"')
            if loc.count() > 0 and loc.first.is_visible():
                return loc.first.inner_text().strip() or p
        except Exception:
            pass

    try:
        top_cards = page.locator('.jobs-details__top-card, .topcard, .job-details-jobs-unified-top-card, header, .job-view-layout, .artdeco-inline-feedback--error')
        if top_cards.count() > 0:
            top_text = top_cards.first.inner_text()
            for p in phrases:
                if p.lower() in top_text.lower():
                    return p
    except Exception:
        pass

    try:
        body_text = page.locator("body").inner_text(timeout=1500)
        for p in phrases:
            pattern = re.compile(rf"(?:^|\n|[\.\!\?]\s*)({re.escape(p)})(?:[\.\!\?]|[\n\r]|$)", re.IGNORECASE)
            m = pattern.search(body_text)
            if m:
                return m.group(1).strip()
    except Exception:
        pass

    return None


def detect_already_applied(page: Page) -> Optional[str]:
    """Check if the LinkedIn job page indicates the application has already been submitted."""
    try:
        badge_loc = page.locator(
            ".jobs-s-apply__status--applied, "
            ".jobs-applied-internally, "
            ".jobs-apply-button--disabled, "
            "button:has-text('Applied'), "
            "[aria-label*='Applied to this job'], "
            "[aria-label*='Application submitted']"
        )
        if badge_loc.count() > 0:
            for i in range(badge_loc.count()):
                el = badge_loc.nth(i)
                if el.is_visible():
                    return el.inner_text().strip() or "Application submitted previously on LinkedIn"
    except Exception:
        pass

    try:
        app_sub_loc = page.locator(
            "p:has-text('Application submitted'), "
            "span:has-text('Application submitted'), "
            "h2:has-text('Application status'), "
            "h3:has-text('Application status'), "
            "a:has-text('View resume')"
        )
        if app_sub_loc.count() > 0 and app_sub_loc.first.is_visible():
            return "Application submitted previously on LinkedIn"
    except Exception:
        pass

    try:
        top_cards = page.locator(
            '.jobs-details__top-card, .topcard, .job-details-jobs-unified-top-card, '
            '.jobs-s-apply, .jobs-apply-button--top-card, header, .job-view-layout'
        )
        if top_cards.count() > 0:
            top_text = top_cards.first.inner_text().lower()
            if "application submitted" in top_text or "application status" in top_text or "view resume" in top_text:
                return "Application submitted previously on LinkedIn"
    except Exception:
        pass

    try:
        body_text = page.locator("body").inner_text(timeout=1500)
        for pat in [
            r"(?:^|\n|[\.\!\?]\s*)(Application submitted)(?:[\.\!\?]|[\n\r]|$)",
            r"(?:^|\n|[\.\!\?]\s*)(Application status)(?:[\.\!\?]|[\n\r]|$)",
            r"(?:^|\n|[\.\!\?]\s*)(You applied to this job)(?:[\.\!\?]|[\n\r]|$)",
            r"(?:^|\n|[\.\!\?]\s*)(Already applied)(?:[\.\!\?]|[\n\r]|$)",
        ]:
            if re.search(pat, body_text, re.IGNORECASE):
                return "Application submitted previously on LinkedIn"
    except Exception:
        pass

    return None


def dismiss_easy_apply_modal(page: Page):
    """Safely dismiss and discard an open Easy Apply modal without saving partial drafts."""
    try:
        dismiss_btn = page.locator(
            "button[aria-label='Dismiss'], "
            "button[aria-label='Close'], "
            "button.artdeco-modal__dismiss, "
            "[data-test-modal-close-btn], "
            "button:has-text('Got it'), "
            "button:has-text('Done')"
        ).first
        if dismiss_btn.count() > 0 and dismiss_btn.is_visible():
            try:
                dismiss_btn.click(force=True, timeout=2500, no_wait_after=True)
            except Exception:
                page.evaluate("el => { if (el) el.click(); }", dismiss_btn.element_handle())
            page.wait_for_timeout(800)

            discard_btn = page.locator(
                "button[data-control-name='discard_application_confirm_btn'], "
                "button:has-text('Discard')"
            ).first
            if discard_btn.count() > 0 and discard_btn.is_visible():
                try:
                    discard_btn.click(force=True, timeout=2500, no_wait_after=True)
                except Exception:
                    page.evaluate("el => { if (el) el.click(); }", discard_btn.element_handle())
                page.wait_for_timeout(600)
    except Exception:
        pass


def _resolve_missing_via_chatgpt(
    page: Page,
    prompt: str,
    qdict: Optional[Dict[str, Any]],
    options: Optional[List[str]],
    job_label: Optional[str],
    unanswered: List[str],
    logger,
) -> Optional[str]:
    """
    When a question is not yet ANSWERED in DB, check for an existing AI suggestion
    or ask ChatGPT. Returns unreasonable prompt string if WTF, else None.
    """
    if qdict and qdict.get("status") == "AI_SUGGESTED" and qdict.get("answer"):
        chat_ans = qdict.get("answer")
        status = "OK"
        logger(f"  🤖 Using existing AI suggestion for '{prompt[:60]}': {chat_ans}")
    else:
        logger(f"  🤖 Question not in DB, asking ChatGPT for '{prompt[:60]}'...")
        chat_ans, status = ask_chatgpt_for_question_answer(
            page.context, prompt, options=options, logger=logger
        )

    if status == "WTF":
        logger(f"  🚫 ChatGPT classified question as unreasonable ('WTF') for '{prompt[:60]}'! Halting application.")
        upsert_screening_question(prompt, sample_job=job_label, options=options, status="UNREASONABLE")
        return prompt
    if status == "DONT_KNOW":
        logger(f"  ⚠️ ChatGPT responded 'DONT_KNOW' for '{prompt[:60]}'. Flagging for manual questionnaire.")
        upsert_screening_question(prompt, sample_job=job_label, options=options)
        if prompt not in unanswered:
            unanswered.append(prompt)
    elif status == "OK" and chat_ans:
        logger(f"  🤖 Learned answer from ChatGPT for '{prompt[:60]}': {chat_ans} (Saved as AI_SUGGESTED)")
        upsert_screening_question(prompt, sample_job=job_label, options=options, answer=chat_ans, status="AI_SUGGESTED")
        if prompt not in unanswered:
            unanswered.append(prompt)
    else:
        logger(f"  ⚠️ Could not retrieve answer from ChatGPT for '{prompt[:60]}'. Flagging for questionnaire.")
        upsert_screening_question(prompt, sample_job=job_label, options=options)
        if prompt not in unanswered:
            unanswered.append(prompt)
    return None


def _fill_fieldset_placeholder(
    page: Page,
    fs,
    is_checkbox_group: bool,
    options_data: List[Dict[str, Any]],
    prompt: str,
    filled_placeholders: List[str],
    logger,
):
    """Select a safe placeholder option in a radio/checkbox fieldset so multi-step traversal can continue."""
    clicked = False
    if is_checkbox_group:
        none_item = next((item for item in options_data if "none" in item.get("text", "").lower()), None)
        pick_id = none_item["id"] if none_item else (options_data[0]["id"] if options_data else None)
        if pick_id:
            page.evaluate("id => { const el = document.getElementById(id); if (el && !el.checked) { el.click(); } }", pick_id)
            clicked = True
    else:
        yes_opt = fs.locator("div[role='radio']:has-text('Yes'), label:has-text('Yes'), input[value='Yes'], div[role='radio'][aria-label*='Yes']").first
        if yes_opt.count() > 0:
            yes_opt.click(force=True)
            clicked = True
        elif options_data and options_data[0].get("id"):
            page.evaluate("id => { const el = document.getElementById(id); if (el) { el.click(); } }", options_data[0]["id"])
            clicked = True
    if clicked:
        filled_placeholders.append(prompt)
        logger(f"  ℹ️ Selected compliant placeholder choice for '{prompt[:60]}' to advance step")
        page.wait_for_timeout(250)


def handle_screening_form_step(
    page: Page,
    job_label: Optional[str] = None,
    fill_dummies_to_advance: bool = True,
    logger=print
) -> Dict[str, Any]:
    """
    Inspect the current step of the Easy Apply modal for questionnaire elements:
    - Radio button groups & checkbox groups (<fieldset>)
    - Dropdowns (<select>)
    - Text, number, tel, and textarea inputs
    """
    answered: List[str] = []
    unanswered: List[str] = []
    filled_placeholders: List[str] = []

    def _unreasonable_result(prompt: str) -> Dict[str, Any]:
        return {
            "can_proceed": False,
            "is_unreasonable": True,
            "unreasonable_prompt": prompt,
            "had_unanswered": True,
            "answered": answered,
            "unanswered": unanswered,
            "filled_placeholders": filled_placeholders,
        }

    # 1. Inspect Fieldsets (Radio & Checkbox Groups)
    try:
        for fs in page.locator("fieldset:visible, [role='radiogroup']:visible").all():
            try:
                prompt = fs.evaluate("""el => {
                    const leg = el.querySelector('legend');
                    if (leg && leg.innerText.trim()) return leg.innerText.trim();
                    if (el.getAttribute('aria-label') && el.getAttribute('aria-label').trim()) return el.getAttribute('aria-label').trim();
                    const inp = el.querySelector('input[aria-label]');
                    if (inp && inp.getAttribute('aria-label').trim()) return inp.getAttribute('aria-label').trim();
                    let prev = el.previousElementSibling;
                    while (prev) {
                        const txt = prev.innerText ? prev.innerText.trim() : '';
                        if (txt && txt.length > 2) return txt;
                        prev = prev.previousElementSibling;
                    }
                    const parent = el.closest('[data-test-form-element], .jobs-easy-apply-form-section__grouping, .fb-dash-form-element') || el.parentElement;
                    if (parent) {
                        const h = parent.querySelector('h3, legend, .fb-dash-form-element__label, span[class*="header"], p[class*="header"]');
                        if (h && h.innerText.trim()) return h.innerText.trim();
                    }
                    return '';
                }""")
                if prompt:
                    prompt = re.sub(r'[\*\:]+\s*$', '', prompt).strip()
                if not prompt or _is_skip_label(prompt) or any(ext in prompt.lower() for ext in (".pdf", ".docx", ".doc")):
                    continue

                is_checkbox_group = fs.locator("input[type='checkbox']").count() > 0
                options_data = []
                try:
                    options_data = fs.evaluate("""e => {
                        const inputs = e.querySelectorAll('input[type="radio"], input[type="checkbox"]');
                        const list = [];
                        inputs.forEach((inp, idx) => {
                            const optWrap = inp.closest('.gvymfa, .fb-radio, .fb-checkbox, .artdeco-radio-button, .artdeco-checkbox, [data-test-radio-button], [data-test-checkbox]') || inp.parentElement.parentElement;
                            let txt = '';
                            if (optWrap) {
                                const p = optWrap.querySelector('p, span:not([aria-hidden="true"])');
                                if (p && p.innerText && p.innerText.trim()) txt = p.innerText.trim();
                                else if (optWrap.innerText && optWrap.innerText.trim()) txt = optWrap.innerText.trim();
                            }
                            if (!txt && inp.id) {
                                const lbl = document.querySelector('label[for="' + inp.id + '"]');
                                if (lbl && lbl.innerText && lbl.innerText.trim()) txt = lbl.innerText.trim();
                            }
                            if (!txt) txt = inp.getAttribute('value') || '';
                            list.push({ index: idx, id: inp.id || '', text: txt, type: inp.type });
                        });
                        return list;
                    }""")
                except Exception:
                    pass

                extracted_options = [o["text"] for o in options_data if o.get("text") and len(o["text"]) < 120]
                if not extracted_options:
                    for ro in fs.locator("div[role='radio']:visible, label:visible, .fb-radio-label:visible, .artdeco-radio-button__label:visible, .fb-checkbox-label:visible").all():
                        try:
                            p_el = ro.locator("p").first
                            txt = p_el.inner_text().strip() if p_el.count() > 0 else ro.inner_text().strip()
                            if txt and len(txt) < 120 and txt not in extracted_options:
                                extracted_options.append(txt)
                        except Exception:
                            pass

                if any(any(ext in o.lower() for ext in (".pdf", ".docx", ".doc")) for o in extracted_options):
                    continue

                ans, qdict = lookup_answer_for_question(prompt)
                is_explicit_empty = (ans == "__EMPTY__") or (qdict and qdict.get("status") == "ANSWERED" and not ans)
                if is_explicit_empty:
                    answered.append(f"{prompt} -> (empty)")
                    logger(f"  ✓ Left choice empty for '{prompt}' as configured")
                    continue

                if not ans:
                    bad_prompt = _resolve_missing_via_chatgpt(page, prompt, qdict, extracted_options, job_label, unanswered, logger)
                    if bad_prompt:
                        return _unreasonable_result(bad_prompt)

                clicked = False
                if ans:
                    if is_checkbox_group:
                        for part in [p.strip() for p in re.split(r'[,;|\n]', ans) if p.strip()]:
                            matched_text = match_option_to_answer(part, extracted_options, prompt)
                            if matched_text:
                                for item in options_data:
                                    if item.get("text") == matched_text and item.get("id"):
                                        page.evaluate("""id => {
                                            const el = document.getElementById(id);
                                            if (el && !el.checked) {
                                                el.click();
                                                el.dispatchEvent(new Event('change', { bubbles: true }));
                                            }
                                        }""", item["id"])
                                        clicked = True
                                        answered.append(f"{prompt} -> {matched_text}")
                                        logger(f"  ✓ Checkbox selected for '{prompt[:50]}': {matched_text}")
                    else:
                        matched_opt_text = match_option_to_answer(ans, extracted_options, prompt)
                        target_id = next((item.get("id") for item in options_data if matched_opt_text and item.get("text") == matched_opt_text), None)
                        if target_id:
                            page.evaluate("""id => {
                                const el = document.getElementById(id);
                                if (el) {
                                    el.click();
                                    el.dispatchEvent(new Event('change', { bubbles: true }));
                                }
                            }""", target_id)
                            clicked = True
                        if not clicked:
                            ans_low = ans.lower().strip()
                            for opt in fs.locator("div[role='radio']:visible, label:visible, .fb-radio-label:visible, .artdeco-radio-button__label:visible").all():
                                p_el = opt.locator("p").first
                                opt_txt = p_el.inner_text().strip().lower() if p_el.count() > 0 else opt.inner_text().strip().lower()
                                if opt_txt and (opt_txt == ans_low or opt_txt in ans_low or ans_low in opt_txt):
                                    opt.click(force=True)
                                    clicked = True
                                    break
                        if clicked:
                            selected_display = matched_opt_text if matched_opt_text else ans
                            answered.append(f"{prompt} -> {selected_display}")
                            logger(f"  ✓ Radio selected for '{prompt[:60]}': {selected_display}")

                    if clicked:
                        page.wait_for_timeout(250)
                    else:
                        if prompt not in unanswered:
                            upsert_screening_question(prompt, sample_job=job_label, options=extracted_options)
                            unanswered.append(prompt)
                        if fill_dummies_to_advance:
                            _fill_fieldset_placeholder(page, fs, is_checkbox_group, options_data, prompt, filled_placeholders, logger)
                else:
                    checked_count = fs.locator("input:checked, div[role='radio'][aria-checked='true']").count()
                    if not _is_basic_profile_field(prompt) and prompt not in unanswered:
                        upsert_screening_question(prompt, sample_job=job_label, options=extracted_options)
                        unanswered.append(prompt)
                    if checked_count == 0 and fill_dummies_to_advance:
                        _fill_fieldset_placeholder(page, fs, is_checkbox_group, options_data, prompt, filled_placeholders, logger)
            except Exception as e:
                logger(f"  Notice inspecting fieldset: {e}")
    except Exception:
        pass

    # 2. Inspect Dropdowns (<select>)
    try:
        for sel in page.locator("select:visible").all():
            try:
                sel_id = sel.get_attribute("id") or ""
                prompt = ""
                if sel_id:
                    lbl = page.locator(f"label[for='{sel_id}']").first
                    if lbl.count() > 0:
                        prompt = lbl.inner_text().strip()
                if not prompt:
                    prompt = sel.get_attribute("aria-label") or ""
                if not prompt:
                    pre_lbl = sel.locator("xpath=preceding::label[1]").first
                    if pre_lbl.count() > 0:
                        prompt = pre_lbl.inner_text().strip()
                if not prompt or _is_skip_label(prompt):
                    continue

                sel_opts = sel.locator("option").all()
                extracted_options: List[str] = []
                for so in sel_opts:
                    try:
                        txt = so.inner_text().strip()
                        if txt and txt.lower() not in ["", "select", "select an option", "please select"] and len(txt) < 80 and txt not in extracted_options:
                            extracted_options.append(txt)
                    except Exception:
                        pass

                ans, qdict = lookup_answer_for_question(prompt)
                is_explicit_empty = (ans == "__EMPTY__") or (qdict and qdict.get("status") == "ANSWERED" and not ans)
                if is_explicit_empty:
                    answered.append(f"{prompt} -> (empty)")
                    logger(f"  ✓ Left dropdown empty for '{prompt}' as configured")
                    continue

                if not ans:
                    bad_prompt = _resolve_missing_via_chatgpt(page, prompt, qdict, extracted_options, job_label, unanswered, logger)
                    if bad_prompt:
                        return _unreasonable_result(bad_prompt)

                matched_opt_val = None
                if ans:
                    best_opt_text = match_option_to_answer(ans, extracted_options, prompt)
                    if best_opt_text:
                        for opt in sel_opts:
                            if opt.inner_text().strip().lower() == best_opt_text.lower():
                                matched_opt_val = opt.get_attribute("value")
                                break
                    if matched_opt_val is None:
                        ans_low = ans.lower().strip()
                        for opt in sel_opts:
                            otxt = opt.inner_text().strip().lower()
                            oval = (opt.get_attribute("value") or "").strip().lower()
                            if (
                                otxt == ans_low or oval == ans_low
                                or (ans_low and ans_low in otxt) or (otxt and otxt in ans_low)
                                or (ans_low.replace("+", "") and ans_low.replace("+", "") in otxt)
                            ):
                                matched_opt_val = opt.get_attribute("value")
                                break

                    if matched_opt_val is not None:
                        if sel.input_value() != matched_opt_val:
                            sel.select_option(value=matched_opt_val)
                        selected_display = best_opt_text if best_opt_text else ans
                        answered.append(f"{prompt} -> {selected_display}")
                        logger(f"  ✓ Dropdown selected for '{prompt}': {selected_display}")
                        page.wait_for_timeout(250)
                        continue

                curr_val = sel.input_value()
                curr_text = sel.locator("option:checked").inner_text().strip() if sel.locator("option:checked").count() > 0 else ""
                has_selection = bool(curr_val) and curr_text.lower() not in ["", "select", "select an option", "please select"]
                if not has_selection and not _is_basic_profile_field(prompt) and prompt not in unanswered:
                    upsert_screening_question(prompt, sample_job=job_label, options=extracted_options)
                    unanswered.append(prompt)

                if not has_selection and fill_dummies_to_advance:
                    fallback_val = None
                    for opt in sel_opts:
                        otxt = opt.inner_text().strip().lower()
                        oval = (opt.get_attribute("value") or "").strip()
                        if oval and otxt not in ["", "select", "select an option", "please select"]:
                            if "yes" in otxt:
                                fallback_val = oval
                                break
                            if fallback_val is None:
                                fallback_val = oval
                    if fallback_val is not None:
                        sel.select_option(value=fallback_val)
                        filled_placeholders.append(prompt)
                        logger(f"  ℹ️ Selected compliant placeholder dropdown option for '{prompt}' to advance step")
                        page.wait_for_timeout(250)
            except Exception as e:
                logger(f"  Notice inspecting select: {e}")
    except Exception:
        pass

    # 3. Inspect Text, Number, Tel, and Textarea Inputs
    try:
        inputs = page.locator(
            "input[type='text']:visible, input[type='number']:visible, input[type='tel']:visible, textarea:visible"
        ).all()
        for inp in inputs:
            try:
                itype = (inp.get_attribute("type") or "text").lower()
                if itype in ["radio", "checkbox", "file", "hidden"]:
                    continue
                inp_id = inp.get_attribute("id") or ""
                placeholder = inp.get_attribute("placeholder") or ""
                if inp_id == "_r_3_" or "search" in placeholder.lower() or "search" in inp_id.lower() or "global-nav" in inp_id.lower():
                    continue

                prompt = ""
                if inp_id:
                    lbl = page.locator(f"label[for='{inp_id}']").first
                    if lbl.count() > 0:
                        prompt = lbl.inner_text().strip()
                if not prompt:
                    prompt = inp.get_attribute("aria-label") or placeholder
                if not prompt or _is_skip_label(prompt):
                    continue

                inputmode = inp.get_attribute("inputmode") or ""
                maxlength = inp.get_attribute("maxlength") or ""
                max_attr = inp.get_attribute("max") or ""
                pattern = inp.get_attribute("pattern") or ""

                ans, qdict = lookup_answer_for_question(prompt)
                is_explicit_empty = (ans == "__EMPTY__") or (qdict and qdict.get("status") == "ANSWERED" and not ans)
                if is_explicit_empty:
                    if inp.input_value().strip():
                        inp.click(force=True)
                        inp.fill("")
                    answered.append(f"{prompt} -> (empty)")
                    logger(f"  ✓ Left input empty for '{prompt}' as configured")
                    page.wait_for_timeout(150)
                    continue

                curr_val = inp.input_value().strip()
                is_basic = _is_basic_profile_field(prompt)
                if not ans and not curr_val and not is_basic:
                    bad_prompt = _resolve_missing_via_chatgpt(page, prompt, qdict, None, job_label, unanswered, logger)
                    if bad_prompt:
                        return _unreasonable_result(bad_prompt)

                if ans:
                    fill_val = resolve_field_value(
                        prompt, raw_answer=ans, itype=itype, inputmode=inputmode,
                        maxlength=maxlength, max_attr=max_attr, pattern=pattern, is_dummy_mode=False
                    )
                    if inp.input_value().strip() != fill_val:
                        inp.click(force=True)
                        inp.fill("")
                        inp.press_sequentially(fill_val, delay=15)
                        if any(k in prompt.lower() for k in ["city", "location"]):
                            page.wait_for_timeout(600)
                            auto_options = page.locator("[data-floating-ui-portal] p, [data-floating-ui-portal] li, [data-floating-ui-portal] [role='option'], .basic-typeahead__selectable-list li, .search-typeahead-v2__hit").all()
                            if auto_options:
                                try:
                                    auto_options[0].click(timeout=1500)
                                except Exception:
                                    inp.press("ArrowDown")
                                    inp.press("Enter")
                            else:
                                inp.press("ArrowDown")
                                inp.press("Enter")
                    answered.append(f"{prompt} -> {fill_val}")
                    logger(f"  ✓ Filled input for '{prompt}': {fill_val}")
                    page.wait_for_timeout(200)
                else:
                    curr_val = inp.input_value().strip()
                    if curr_val and maxlength and len(curr_val) > int(maxlength):
                        clean_val = curr_val[:int(maxlength)]
                        inp.click(force=True)
                        inp.fill("")
                        inp.press_sequentially(clean_val, delay=15)
                    if not is_basic and not curr_val and prompt not in unanswered:
                        upsert_screening_question(prompt, sample_job=job_label)
                        unanswered.append(prompt)
                    if not curr_val and fill_dummies_to_advance:
                        fill_val = resolve_field_value(
                            prompt, raw_answer=None, itype=itype, inputmode=inputmode,
                            maxlength=maxlength, max_attr=max_attr, pattern=pattern, is_dummy_mode=True
                        )
                        inp.click(force=True)
                        inp.fill("")
                        inp.press_sequentially(fill_val, delay=15)
                        filled_placeholders.append(prompt)
                        logger(f"  ℹ️ Filled placeholder for '{prompt}': {fill_val} to advance step")
                        page.wait_for_timeout(200)
            except Exception as e:
                logger(f"  Notice inspecting input: {e}")
    except Exception:
        pass

    return {
        "can_proceed": True,
        "had_unanswered": len(unanswered) > 0,
        "answered": answered,
        "unanswered": unanswered,
        "filled_placeholders": filled_placeholders,
    }
