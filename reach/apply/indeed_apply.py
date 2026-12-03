"""
Indeed SmartApply Automation Service (reach/apply/indeed_apply.py).
Handles SmartApply wizard navigation, screening questions, confirmation checks,
single & batch submission runners with REACH_DRY_RUN=1 safety protection.
"""

import os
import random
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from playwright.sync_api import sync_playwright, Page

from reach.apply.form_filler import (
    is_submission_confirmed,
    resolve_field_value,
    upload_resume,
)
from reach.apply.question_bank import (
    lookup_answer_for_question,
    match_option_to_answer,
    upsert_screening_question,
)
from reach.core.browser import launch_browser_context
from reach.core.config import is_headless, load_config
from reach.core.text import extract_emails
from reach.outreach.questions import ask_chatgpt_for_reason_for_applying
from reach.screening import extract_experience
from reach.sources.indeed import (
    handle_cloudflare_or_captcha_pause,
    scrape_indeed_jobs,
)
from src.db.posts import get_post_by_id, update_post_status, upsert_post


def harvest_jd_text_and_emails(
    page: Page,
    job_key: Optional[str] = None,
    post_url: Optional[str] = None,
    logger=print,
) -> Tuple[str, List[str]]:
    """Harvest full job description text and extract recruiter emails on job page."""
    jd_text = ""
    jd_selectors = [
        "div#jobDescriptionText",
        "div[data-testid='jobsearch-JobComponent-description']",
        "div.jobsearch-JobComponent-description",
        "div.jobsearch-jobDescriptionText",
    ]
    for sel in jd_selectors:
        try:
            el = page.locator(sel).first
            if el.count() > 0:
                txt = el.inner_text().strip()
                if txt and len(txt) > len(jd_text):
                    jd_text = txt
        except Exception:
            pass

    if not jd_text and post_url and (post_url not in page.url and page.url not in post_url):
        try:
            logger(f"  Fetching full JD text directly from {post_url}...")
            resp = page.goto(post_url, wait_until="domcontentloaded", timeout=20000)
            page.wait_for_timeout(1500)
            if detect_indeed_closed_or_404(page, response=resp):
                logger("  ⚠️ Listing is expired or 404 Not Found. Skipping JD fetch.")
                return "", []
            for sel in jd_selectors:
                el = page.locator(sel).first
                if el.count() > 0:
                    txt = el.inner_text().strip()
                    if txt:
                        jd_text = txt
                        break
        except Exception as e:
            logger(f"  Notice fetching JD page: {e}")

    return jd_text, extract_emails(jd_text)


def detect_indeed_closed_or_404(page: Page, response: Optional[Any] = None) -> Optional[str]:
    """Check if the Indeed job page indicates a 404 Not Found, deleted listing, or expired position."""
    try:
        if response and hasattr(response, "status") and response.status in (404, 410):
            return "Job expired or removed (404 Page Not Found)"
    except Exception:
        pass

    try:
        title = page.title()
        if "not found | indeed" in title.lower() or "404 - indeed" in title.lower():
            return "Job expired or removed (404 Page Not Found)"
    except Exception:
        pass

    try:
        cur_url = (page.url or "").split("?")[0].rstrip("/")
        if re.search(r"^https?://[a-z0-9\.\-]*indeed\.com$", cur_url):
            return "Job listing expired or redirected to homepage"
    except Exception:
        pass

    try:
        is_404 = page.evaluate("""() => {
            const h1 = document.querySelector('h1');
            if (h1) {
                const h1Text = h1.innerText || '';
                if (/we can['’]t find this page/i.test(h1Text) || /^404/i.test(h1Text.trim())) {
                    return true;
                }
            }
            const bodyText = document.body ? document.body.innerText : '';
            return /we can['’]t find this page/i.test(bodyText) && /doesn['’]t exist/i.test(bodyText);
        }""")
        if is_404:
            return "Job expired or removed (404 Page Not Found)"
    except Exception:
        pass

    try:
        expired_reason = page.evaluate("""() => {
            const expiredEl = document.querySelector('.jobsearch-JobInfoHeader-expiredNotice, div[data-testid="expired-job-banner"], .jobsearch-JobComponent-expired');
            if (expiredEl && expiredEl.innerText.trim()) return expiredEl.innerText.trim();
            const bodyText = document.body ? document.body.innerText : '';
            if (/this job has expired on indeed/i.test(bodyText)) return 'This job has expired on Indeed';
            if (/this job is no longer available/i.test(bodyText)) return 'This job is no longer available';
            if (/the job you are looking for is no longer available/i.test(bodyText)) return 'The job you are looking for is no longer available';
            if (/job has been closed/i.test(bodyText)) return 'Job has been closed';
            return null;
        }""")
        if expired_reason:
            return expired_reason if isinstance(expired_reason, str) else "Job expired or closed on Indeed"
    except Exception:
        pass

    return None


def detect_indeed_apply_button(page: Page) -> Tuple[Optional[Any], bool]:
    """Locate the Indeed Apply button or detect external ATS apply ('Apply on company site')."""
    try:
        cookie_btn = page.locator("#onetrust-accept-btn-handler, button#onetrust-accept-btn-handler").first
        if cookie_btn.count() > 0 and cookie_btn.is_visible():
            cookie_btn.click(timeout=1500)
            page.wait_for_timeout(400)
    except Exception:
        pass

    for sel in [
        "button#indeedApplyButton",
        "a.jobsearch-IndeedApplyButton-newDesign",
        "a[href*='smartapply.indeed.com']",
        "div#indeedApplyButtonContainer button",
        "div#indeedApplyButtonContainer a",
        "button.ia-IndeedApplyButton",
        "button[data-testid='indeed-apply-button']",
        "a[data-testid='indeed-apply-button']",
        "button:has-text('Apply now')",
        "a:has-text('Apply now')",
        "button:has-text('Easily apply')",
        "a:has-text('Easily apply')",
        "span:has-text('Apply now')",
    ]:
        try:
            el = page.locator(sel).first
            if el.count() > 0 and el.is_visible():
                return el, False
        except Exception:
            pass

    for sel in [
        "a:has-text('Apply on company site')",
        "button:has-text('Apply on company site')",
        "a[data-testid*='apply-on-company-site']",
        "button[data-testid*='apply-on-company-site']",
        "span:has-text('Apply on company site')",
        "a:has-text('Apply directly')",
    ]:
        try:
            el = page.locator(sel).first
            if el.count() > 0 and el.is_visible():
                return el, True
        except Exception:
            pass

    return None, False


def _handle_indeed_review_step(
    target_page: Page,
    job_id: str,
    job_title: str,
    company_name: str,
    logger,
) -> Optional[Dict[str, Any]]:
    """Handle SmartApply Review / Submit screen including REACH_DRY_RUN protection."""
    logger("  [Step 4/4] Review screen reached. Waiting for final submission button to mount...")
    submit_btn = target_page.locator(
        "button[data-testid*='submit']:visible, "
        "button:not([data-testid*='hp']):has-text('Submit your application'):visible, "
        "button:not([data-testid*='hp']):has-text('Submit application'):visible"
    ).first

    if submit_btn.count() == 0:
        return None

    try:
        for cb in target_page.locator("input[type='checkbox']:visible").all():
            cb_id = cb.get_attribute("id") or ""
            if "recaptcha" in cb_id:
                continue
            if not cb.is_checked():
                cb_lbl = target_page.locator(f"label[for='{cb_id}']").first if cb_id else None
                if cb_lbl and cb_lbl.count() > 0:
                    cb_lbl.click(force=True)
                else:
                    cb.click(force=True)
                logger("  ✓ Checked required confirmation checkbox on review page")
    except Exception:
        pass

    recaptcha_el = target_page.locator("iframe[src*='recaptcha'], [title*='reCAPTCHA'], :has-text('I\\'m not a robot')").first
    if recaptcha_el.count() > 0 and recaptcha_el.is_visible():
        logger("  🛡️ Indeed reCAPTCHA challenge detected on review step ('I'm not a robot').")
        if job_id:
            update_post_status(job_id, "REQUIRES_QUESTIONNAIRE", rejection_reason="Verification Required: Indeed reCAPTCHA ('I\\'m not a robot')")
        return {"status": "REQUIRES_QUESTIONNAIRE", "detail": "reCAPTCHA verification required"}

    for _ in range(20):
        if submit_btn.is_enabled():
            break
        target_page.wait_for_timeout(1000)

    if os.getenv("REACH_DRY_RUN", "0").lower() in ("1", "true", "yes"):
        logger(f"  [DRY RUN] Would submit Indeed application for '{job_title}' @ '{company_name}'. Stopping before Submit.")
        return {"status": "APPLIED", "detail": "Dry run submission"}

    btn_txt = submit_btn.inner_text().strip()
    logger(f"  Clicking '{btn_txt}' to submit application...")
    submit_btn.scroll_into_view_if_needed()
    submit_btn.click(force=True)

    try:
        target_page.wait_for_selector(
            "h1:has-text('submitted'), div:has-text('submitted'), h1:has-text('sent'), div:has-text('Application submitted')",
            timeout=15000,
        )
    except Exception:
        target_page.wait_for_timeout(3000)

    if is_submission_confirmed(target_page):
        logger(f"  🎉 [Success] Application successfully submitted on Indeed for {job_title} @ {company_name}!")
        if job_id:
            update_post_status(job_id, "APPLIED")
        return {"status": "APPLIED", "detail": "Submitted successfully"}
    return None


def _process_indeed_questions(
    target_page: Page,
    post_data: Dict[str, Any],
    jd_text: str,
    job_title: str,
    logger,
) -> List[str]:
    """Process SmartApply screening fields using Question Bank and ChatGPT reason generator."""
    unanswered_questions: List[str] = []
    processed_prompts = set()
    try:
        form_fields = target_page.locator("fieldset, div.ia-Questions-item, div[class*='question'], div[data-testid*='question']").all()
        for field in form_fields:
            try:
                is_child_option = field.evaluate("""(el) => {
                    if (el.tagName !== 'FIELDSET' && el.closest('fieldset')) return true;
                    const ssq = el.closest('[data-testid="single-select-question"]');
                    if (ssq && el !== ssq) return true;
                    const qItem = el.closest('div.ia-Questions-item');
                    if (qItem && el !== qItem) return true;
                    const inputs = el.querySelectorAll('input[type="radio"], input[type="checkbox"]');
                    const labels = el.querySelectorAll('label');
                    if (inputs.length === 1 && labels.length === 1 && el.innerText.trim() === labels[0].innerText.trim()) return true;
                    return false;
                }""")
                if is_child_option:
                    continue
            except Exception:
                pass

            prompt_raw = ""
            try:
                prompt_raw = field.evaluate("""(el) => {
                    const leg = el.querySelector('legend');
                    if (leg && leg.innerText.trim().length > 2) return leg.innerText.trim();
                    const lblSpan = el.querySelector('[data-testid*="question-label"]');
                    if (lblSpan && lblSpan.innerText.trim().length > 2) return lblSpan.innerText.trim();
                    const hdr = el.querySelector('[class*="header"], [class*="title"], h2, h3, h4');
                    if (hdr && hdr.innerText.trim().length > 2) return hdr.innerText.trim();
                    for (let l of el.querySelectorAll('label')) {
                        const forId = l.getAttribute('for');
                        if (forId) {
                            const inp = document.getElementById(forId);
                            if (inp && (inp.type === 'radio' || inp.type === 'checkbox')) continue;
                        }
                        if (l.innerText.trim().length > 2) return l.innerText.trim();
                    }
                    return '';
                }""")
            except Exception:
                lbl_el = field.locator("legend, label, span[class*='header'], h3").first
                prompt_raw = lbl_el.inner_text().strip() if lbl_el.count() > 0 else ""

            prompt = re.sub(r"\s*\*+", "", re.sub(r"\s*\*+\s*required", "", prompt_raw or "", flags=re.IGNORECASE)).strip()
            if not prompt or len(prompt) < 3 or prompt.lower() in processed_prompts:
                continue
            processed_prompts.add(prompt.lower())

            low_prompt = prompt.lower()
            if any(k in low_prompt for k in ["reason for applying", "why are you applying", "why should we hire", "why are you interested", "tell us why you", "good fit", "cover letter"]):
                gen_reason = ask_chatgpt_for_reason_for_applying(
                    target_page.context, jd_text=jd_text or post_data.get("full_text") or "", logger=logger
                )
                inp = field.locator("textarea, input[type='text']").first
                if inp.count() > 0:
                    inp.fill(gen_reason)
                continue

            ans, _ = lookup_answer_for_question(prompt)

            # 1. Radios
            radios = field.locator("input[type='radio']").all()
            if radios:
                extracted_options = []
                for r in radios:
                    r_id = r.get_attribute("id") or ""
                    r_lbl = field.locator(f"label[for='{r_id}']").first if r_id else None
                    r_text = (r_lbl.inner_text() if r_lbl and r_lbl.count() > 0 else r.get_attribute("value") or "").strip()
                    if r_text and r_text not in extracted_options:
                        extracted_options.append(r_text)
                matched = False
                if ans:
                    matched_opt_text = match_option_to_answer(ans, extracted_options, prompt)
                    for r in radios:
                        r_id = r.get_attribute("id") or ""
                        r_lbl = field.locator(f"label[for='{r_id}']").first if r_id else None
                        r_text = (r_lbl.inner_text() if r_lbl and r_lbl.count() > 0 else r.get_attribute("value") or "").strip()
                        if (
                            (matched_opt_text and r_text.lower() == matched_opt_text.lower())
                            or ans.lower() == r_text.lower()
                            or (ans.lower() in ("yes", "y", "true") and "yes" in r_text.lower())
                            or (ans.lower() in ("no", "n", "false") and "no" in r_text.lower())
                            or (ans.lower() in r_text.lower() and len(ans) > 3)
                            or (r_text.lower() in ans.lower() and len(r_text) > 3)
                        ):
                            (r_lbl if r_lbl and r_lbl.count() > 0 else r).click(force=True)
                            matched = True
                            break
                if not matched:
                    upsert_screening_question(prompt, sample_job=job_title, options=extracted_options)
                    unanswered_questions.append(prompt)
                continue

            # 2. Native <select>
            sel = field.locator("select").first
            if sel.count() > 0:
                extracted_options = [
                    opt.inner_text().strip() for opt in sel.locator("option").all()
                    if opt.inner_text().strip() and opt.inner_text().strip().lower() not in ("select an option", "select", "choose", "-- select --", "")
                ]
                matched = False
                if ans:
                    matched_opt_text = match_option_to_answer(ans, extracted_options, prompt)
                    for opt in sel.locator("option").all():
                        otxt = opt.inner_text().strip()
                        if (matched_opt_text and otxt.lower() == matched_opt_text.lower()) or ans.lower() == otxt.lower() or ans.lower() in otxt.lower() or otxt.lower() in ans.lower():
                            sel.select_option(value=opt.get_attribute("value"))
                            matched = True
                            break
                if not matched:
                    upsert_screening_question(prompt, sample_job=job_title, options=extracted_options)
                    unanswered_questions.append(prompt)
                continue

            # 3. Custom Mosaic dropdown
            custom_sel = field.locator("[data-testid*='select-list'], [role='combobox'], div[id*='single-select-question']").first
            if custom_sel.count() > 0 and custom_sel.is_visible():
                try:
                    cur_val = (custom_sel.inner_text() or "").strip()
                    if ans and ans.lower() in cur_val.lower():
                        continue
                    custom_sel.scroll_into_view_if_needed(timeout=1000)
                    custom_sel.click(force=True)
                    target_page.wait_for_timeout(500)
                    opts_els = target_page.locator("li[role='option'], div[role='option'], [role='option']").all()
                    extracted_options = []
                    for opt_el in opts_els:
                        otxt = opt_el.inner_text().strip()
                        if otxt and otxt.lower() not in ("select an option", "select", "choose", "") and otxt not in extracted_options:
                            extracted_options.append(otxt)
                    matched = False
                    if ans:
                        for opt_el in opts_els:
                            otxt = opt_el.inner_text().strip().lower()
                            if ans.lower() == otxt or ans.lower() in otxt or otxt in ans.lower():
                                opt_el.scroll_into_view_if_needed(timeout=1000)
                                opt_el.click(force=True)
                                matched = True
                                target_page.wait_for_timeout(500)
                                break
                    if not matched:
                        target_page.keyboard.press("Escape")
                        upsert_screening_question(prompt, sample_job=job_title, options=extracted_options)
                        unanswered_questions.append(prompt)
                    continue
                except Exception as err_sel:
                    logger(f"  Notice processing custom dropdown: {err_sel}")

            # 4. Checkbox group
            checkboxes = field.locator("input[type='checkbox']").all()
            if len(checkboxes) > 1:
                extracted_options = []
                for cb in checkboxes:
                    cb_id = cb.get_attribute("id") or ""
                    cb_lbl = field.locator(f"label[for='{cb_id}']").first if cb_id else None
                    cb_text = (cb_lbl.inner_text() if cb_lbl and cb_lbl.count() > 0 else cb.get_attribute("value") or "").strip()
                    if cb_text and cb_text not in extracted_options:
                        extracted_options.append(cb_text)
                if ans:
                    for cb in checkboxes:
                        cb_id = cb.get_attribute("id") or ""
                        cb_lbl = field.locator(f"label[for='{cb_id}']").first if cb_id else None
                        cb_text = (cb_lbl.inner_text() if cb_lbl and cb_lbl.count() > 0 else cb.get_attribute("value") or "").strip().lower()
                        if ans.lower() in cb_text or cb_text in ans.lower():
                            (cb_lbl if cb_lbl and cb_lbl.count() > 0 else cb).click(force=True)
                else:
                    upsert_screening_question(prompt, sample_job=job_title, options=extracted_options)
                    unanswered_questions.append(prompt)
                continue

            # 5. Text / Number inputs via shared form_filler
            inp = field.locator("input[type='text'], input[type='number'], textarea").first
            if inp.count() > 0 and not inp.input_value().strip():
                if ans:
                    clean_ans = resolve_field_value(
                        prompt, ans, itype=inp.get_attribute("type") or "text", maxlength=inp.get_attribute("maxlength")
                    )
                    inp.fill(clean_ans)
                    logger(f"  ✓ Input answered from Question Bank for '{prompt[:40]}...': {clean_ans}")
                else:
                    upsert_screening_question(prompt, sample_job=job_title)
                    unanswered_questions.append(prompt)
    except Exception as e:
        logger(f"  Notice processing screening form step: {e}")

    return unanswered_questions


def execute_indeed_apply(
    page: Page,
    post_data: Dict[str, Any],
    resume_path: Optional[str] = None,
    logger=print,
    cancel_check=None,
) -> Dict[str, Any]:
    """Multi-step Indeed SmartApply Automation Runner with REACH_DRY_RUN support."""
    job_id = post_data.get("id") or ""
    job_title = post_data.get("author_headline") or "Software Engineer"
    company_name = post_data.get("author_name") or "Company"
    post_url = post_data.get("post_url") or ""
    current_emails = list(post_data.get("contact_emails") or [])

    closed_reason = detect_indeed_closed_or_404(page)
    if closed_reason:
        if job_id:
            update_post_status(job_id, "NOT_FOUND", rejection_reason=closed_reason)
        return {"status": "NOT_FOUND", "detail": closed_reason}

    jd_text, discovered_emails = harvest_jd_text_and_emails(page, post_url=post_url, logger=logger)
    all_emails = list(set(current_emails + discovered_emails))
    if (discovered_emails or jd_text) and job_id:
        try:
            exp_data = extract_experience(jd_text) if jd_text else {}
            upsert_post(post_data={
                "id": job_id,
                "post_url": post_url,
                "author_name": company_name,
                "author_headline": job_title,
                "location": post_data.get("location") or "",
                "full_text": jd_text or post_data.get("full_text") or "",
                "contact_emails": all_emails,
                "min_experience": exp_data.get("min_years"),
                "max_experience": exp_data.get("max_years"),
                "category": "INDEED_APPLY",
                "status": post_data.get("status") or "DISCOVERED",
            })
        except Exception:
            pass

    apply_btn, is_external = detect_indeed_apply_button(page)
    if is_external:
        if job_id:
            update_post_status(job_id, "NOT_FOUND", rejection_reason="External application required (Apply on company site)")
        return {"status": "NOT_FOUND", "detail": "External application required (Apply on company site)"}

    if not apply_btn:
        final_reason = detect_indeed_closed_or_404(page) or "Apply button not available"
        if job_id:
            update_post_status(job_id, "NOT_FOUND", rejection_reason=final_reason)
        return {"status": "NOT_FOUND", "detail": final_reason}

    try:
        apply_href = apply_btn.get_attribute("href") or ""
        apply_btn.click(force=True)
        page.wait_for_timeout(2500)
        if apply_href and "smartapply.indeed.com" in apply_href and "smartapply" not in page.url:
            page.goto(apply_href, wait_until="domcontentloaded", timeout=30000)
            page.wait_for_timeout(2000)
    except Exception as e:
        return {"status": "FAILED", "detail": str(e)}

    target_page = page.context.pages[-1] if len(page.context.pages) > 1 else page
    if target_page is not page:
        target_page.bring_to_front()
        target_page.wait_for_timeout(2000)

    for current_step in range(1, 16):
        if cancel_check and cancel_check():
            return {"status": "CANCELLED", "detail": "Cancelled by user"}

        try:
            target_page.locator("button[data-testid='continue-button']:visible, button[data-testid*='submit']:visible, button:not([data-testid*='hp']):has-text('Continue'):visible, input:visible, select:visible, textarea:visible").first.wait_for(timeout=6000)
        except Exception:
            pass
        target_page.wait_for_timeout(1500)
        current_url = target_page.url.lower()

        if is_submission_confirmed(target_page):
            if job_id:
                update_post_status(job_id, "APPLIED")
            return {"status": "APPLIED", "detail": "Submitted successfully"}

        tos_cb = target_page.locator("input[type='checkbox'][name*='term'], input[type='checkbox'][id*='term'], input[type='checkbox'][aria-label*='term']").first
        if tos_cb.count() > 0 and not tos_cb.is_checked():
            tos_cb.check(force=True)
            target_page.wait_for_timeout(1000)

        acc_btn = target_page.locator("button:has-text('Accept Terms'), button:has-text('Accept'), button:has-text('I agree'), button:has-text('Agree and continue')").first
        if acc_btn.count() > 0 and acc_btn.is_visible():
            acc_btn.click(force=True)
            target_page.wait_for_timeout(3000)
            continue

        tailor_btn = target_page.locator("button:has-text('Continue without tailoring'), button:text-is('Skip'), button:has-text('Skip this step'), button:has-text('Skip question'), button:has-text('No thanks'), button:has-text('Keep current resume'), button:has-text('Keep original resume')").first
        if tailor_btn.count() > 0 and tailor_btn.is_visible() and "skip to main" not in tailor_btn.inner_text().strip().lower():
            old_u = target_page.url
            tailor_btn.click(force=True)
            try:
                target_page.wait_for_url(lambda u: u != old_u, timeout=12000)
            except Exception:
                target_page.wait_for_timeout(3500)
            target_page.wait_for_timeout(1000)
            continue

        cont_anyway_btn = target_page.locator("button:has-text('Continue anyway'), button:has-text('Apply anyway'), button:has-text('Continue applying')").first
        missing_qual_txt = target_page.locator(":has-text('qualifications you may be missing'), :has-text('missing qualifications'), :has-text('not meet all qualifications')").first
        if (cont_anyway_btn.count() > 0 and cont_anyway_btn.is_visible()) or (missing_qual_txt.count() > 0 and missing_qual_txt.is_visible()):
            reason_box = target_page.locator("textarea:visible, input[type='text']:visible").first
            if reason_box.count() > 0 and not reason_box.input_value().strip():
                gen_reason = ask_chatgpt_for_reason_for_applying(
                    target_page.context, jd_text=jd_text or post_data.get("full_text") or "", logger=logger
                )
                reason_box.fill(gen_reason)
            if cont_anyway_btn.count() > 0 and cont_anyway_btn.is_visible():
                cont_anyway_btn.click(force=True)
                target_page.wait_for_timeout(3500)
                continue

        if "review-module" in current_url or target_page.locator("button[data-testid*='submit']:visible, button:not([data-testid*='hp']):has-text('Submit your application'):visible, button:not([data-testid*='hp']):has-text('Submit application'):visible").count() > 0:
            rev_res = _handle_indeed_review_step(target_page, job_id, job_title, company_name, logger)
            if rev_res:
                return rev_res

        if "resume-selection" in current_url or target_page.locator(":has-text('Review your resume'), :has-text('Select a resume')").count() > 0:
            try:
                resume_radio = target_page.locator("input[name*='resume-selection'], input[type='radio'][name*='resume']").first
                if resume_radio.count() > 0 and not resume_radio.is_checked():
                    resume_radio.check(force=True)
                elif resume_path and os.path.exists(resume_path):
                    upload_resume(target_page, resume_path)
            except Exception:
                pass
            cont_btn = target_page.locator("button[data-testid='continue-button']").first
            if cont_btn.count() > 0 and cont_btn.is_visible():
                old_u = target_page.url
                cont_btn.click(force=True, timeout=5000)
                try:
                    target_page.wait_for_url(lambda u: u != old_u, timeout=12000)
                except Exception:
                    target_page.wait_for_timeout(3500)
                continue

        if "contact-info" in current_url or target_page.locator("input[type='tel'], input#input-phoneNumber").count() > 0:
            try:
                phone_inp = target_page.locator("input[type='tel'], input#input-phoneNumber, input[name*='phone']").first
                if phone_inp.count() > 0 and not phone_inp.input_value().strip():
                    phone_inp.fill("9895612423")
            except Exception:
                pass

        unanswered = _process_indeed_questions(target_page, post_data, jd_text, job_title, logger)
        if unanswered:
            if job_id:
                update_post_status(job_id, "REQUIRES_QUESTIONNAIRE", rejection_reason=f"Questions: {'; '.join(unanswered)}")
            return {"status": "REQUIRES_QUESTIONNAIRE", "questions": unanswered}

        target_page.wait_for_timeout(1000)
        advanced = False
        for sel_btn in [
            "button:has-text('Submit your application'):visible",
            "button:has-text('Submit application'):visible",
            "button:has-text('Review your application'):visible",
            "button[data-testid='continue-button']:visible",
            "button:not([data-testid*='hp']):has-text('Continue'):visible",
            "button:not([data-testid*='hp']):has-text('Next'):visible",
        ]:
            adv_locator = target_page.locator(sel_btn)
            for idx in range(adv_locator.count()):
                btn = adv_locator.nth(idx)
                try:
                    if "hp" in (btn.get_attribute("data-testid") or "").lower():
                        continue
                    txt = btn.inner_text().strip()
                    if not txt or any(k in txt.lower() for k in ["skip", "close", "report", "clear", "save and close"]):
                        continue
                    if btn.is_visible() and btn.is_enabled():
                        old_url = target_page.url
                        btn.scroll_into_view_if_needed(timeout=1000)
                        btn.click(force=True)
                        try:
                            target_page.wait_for_url(lambda u: u != old_url, timeout=10000)
                        except Exception:
                            target_page.wait_for_timeout(2500)
                        target_page.wait_for_timeout(1000)
                        advanced = True
                        break
                except Exception:
                    pass
            if advanced:
                break
        if not advanced:
            break

    target_page.wait_for_timeout(2000)
    if is_submission_confirmed(target_page):
        if job_id:
            update_post_status(job_id, "APPLIED")
        return {"status": "APPLIED", "detail": "Submitted successfully"}

    if job_id:
        existing_reason = (get_post_by_id(job_id) or {}).get("rejection_reason") or ""
        final_reason = (
            existing_reason if (existing_reason and "Questions:" in existing_reason)
            else ("Application Review reached (Pending submission verification)" if "review-module" in target_page.url.lower()
                  else "Additional verification or input required to advance wizard")
        )
        update_post_status(job_id, "REQUIRES_QUESTIONNAIRE", rejection_reason=final_reason)
    return {"status": "REQUIRES_QUESTIONNAIRE", "detail": "Additional input required"}


def run_indeed_apply_crawler(
    keywords: str = "Full Stack Developer",
    location: str = "India",
    time_filter: str = "24h",
    cycles: int = 8,
    max_jobs: int = 50,
    pacing: str = "safe",
    auto_apply: bool = False,
    task_manager=None,
) -> Dict[str, Any]:
    """Delegate Indeed discovery crawl to canonical reach.sources.indeed.scrape_indeed_jobs."""
    res = scrape_indeed_jobs(
        query=keywords,
        location=location,
        time_filter=time_filter,
        cycles=cycles,
        max_jobs=max_jobs,
    )
    return {"success": True, **res}


def apply_to_single_indeed_post(post_id: str, task_manager=None) -> Dict[str, Any]:
    """Execute Indeed Apply for a single post from the queue."""
    logger = task_manager.log if task_manager else print
    post = get_post_by_id(post_id)
    if not post:
        return {"status": "FAILED", "detail": "Post not found"}

    resume_path = load_config().get("resume_path", "")
    with sync_playwright() as playwright:
        context = launch_browser_context(playwright, headless=is_headless(), sync_cookies_domains=["indeed.com"])
        page = context.pages[0] if context.pages else context.new_page()
        post_url = post.get("post_url") or ""
        try:
            resp = page.goto(post_url, wait_until="domcontentloaded", timeout=35000)
            page.wait_for_timeout(2000)
            handle_cloudflare_or_captcha_pause(page, logger=logger)
        except Exception as e:
            context.close()
            return {"status": "FAILED", "detail": str(e)}

        closed_reason = detect_indeed_closed_or_404(page, response=resp)
        if closed_reason:
            update_post_status(post_id, "NOT_FOUND", rejection_reason=closed_reason)
            context.close()
            return {"status": "NOT_FOUND", "detail": closed_reason}

        res = execute_indeed_apply(page, post_data=post, resume_path=resume_path, logger=logger)
        context.close()
        return res


def apply_to_batch_indeed_posts(
    post_ids: List[str],
    pacing: str = "safe",
    task_manager=None,
) -> Dict[str, Any]:
    """Sequential batch runner for Indeed Apply submissions with human pacing."""
    logger = task_manager.log if task_manager else print
    resume_path = load_config().get("resume_path", "")
    pacing_mode = (pacing or "safe").lower()
    total = len(post_ids)
    applied = questionnaires = failed = 0

    if task_manager:
        task_manager.start_task(f"Batch Indeed Apply ({total} jobs)", total_items=total, short_name="Batch Indeed Apply", snippet=f"{total} jobs")

    with sync_playwright() as playwright:
        context = launch_browser_context(playwright, headless=is_headless(), sync_cookies_domains=["indeed.com"])
        page = context.pages[0] if context.pages else context.new_page()

        for idx, pid in enumerate(post_ids):
            if task_manager:
                task_manager.check_pause()
                if task_manager.is_cancel_requested():
                    break
            post = get_post_by_id(pid)
            if not post:
                continue
            title = post.get("author_headline") or "Job"
            company = post.get("author_name") or "Company"
            if task_manager and hasattr(task_manager, "update_progress"):
                task_manager.update_progress(completed=idx, current_step=f"[{idx+1}/{total}] {title} @ {company}")

            try:
                resp = page.goto(post.get("post_url") or "", wait_until="domcontentloaded", timeout=35000)
                page.wait_for_timeout(2000)
                handle_cloudflare_or_captcha_pause(page, logger=logger, task_manager=task_manager)

                closed_reason = detect_indeed_closed_or_404(page, response=resp)
                if closed_reason:
                    update_post_status(pid, "NOT_FOUND", rejection_reason=closed_reason)
                    failed += 1
                    time.sleep(random.uniform(2, 3))
                    continue

                res = execute_indeed_apply(
                    page, post_data=post, resume_path=resume_path, logger=logger,
                    cancel_check=task_manager.is_cancel_requested if task_manager else None,
                )
                st = res.get("status")
                if st == "APPLIED":
                    applied += 1
                elif st == "REQUIRES_QUESTIONNAIRE":
                    questionnaires += 1
                else:
                    failed += 1

                if idx < total - 1:
                    delay = random.uniform(45, 75) if pacing_mode == "safe" else (random.uniform(75, 120) if pacing_mode == "slow" else random.uniform(30, 45))
                    time.sleep(delay)
            except Exception as e:
                logger(f"  ❌ Error applying to {title}: {e}")
                failed += 1
        context.close()

    if task_manager:
        task_manager.finish_task(f"Batch Indeed Apply completed: {applied} applied, {questionnaires} screening, {failed} closed/failed.")
    return {"total": total, "applied": applied, "questionnaires": questionnaires, "failed": failed}
