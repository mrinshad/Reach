"""
Shared Form Filler for Reach (LinkedIn Easy Apply and Indeed Apply).
Handles text, number, dropdown, radio, checkbox, file upload,
and multi-step form navigation.
"""

import os
import re
import time
from typing import Any, Dict, List, Optional, Tuple
from playwright.sync_api import Page, Locator

from reach.apply.question_bank import match_option_to_answer


def resolve_field_value(
    prompt: str,
    raw_answer: Optional[str] = None,
    itype: str = "text",
    inputmode: str = "",
    maxlength: Optional[str] = None,
    max_attr: Optional[str] = None,
    pattern: str = "",
    is_dummy_mode: bool = False,
) -> str:
    """
    Resolve and sanitize field values to prevent validation and 'exceeded limit' errors.
    Supports phone (10 digits), postal code (6 digits), numeric (notice, salary, YOE clamped 0..30),
    URLs, city/location, text, and compliant dummy defaults.
    """
    p_low = (prompt or "").lower().strip()
    ans = (raw_answer or "").strip() if raw_answer is not None else ""
    itype_low = (itype or "text").lower().strip()
    imode_low = (inputmode or "").lower().strip()

    max_len = None
    if maxlength:
        try:
            max_len = int(maxlength)
        except Exception:
            pass

    max_val = None
    if max_attr:
        try:
            max_val = int(max_attr)
        except Exception:
            pass

    # 1. Phone / Tel / Mobile (10 digits)
    if itype_low == "tel" or any(k in p_low for k in ["phone", "mobile", "contact number", "telephone"]):
        if ans and not is_dummy_mode:
            digits = re.sub(r"\D", "", ans)
            val = digits[-10:] if len(digits) >= 10 else (digits or "9895612423")
        else:
            val = "9895612423"
        if max_len:
            val = val[:max_len]
        return val

    # 2. Postal / Zip Code (6 digits)
    if any(k in p_low for k in ["postal", "zip", "pin code", "pincode"]):
        if ans and not is_dummy_mode:
            digits = re.sub(r"\D", "", ans)
            val = digits[:6] if digits else "676505"
        else:
            val = "676505"
        if max_len:
            val = val[:max_len]
        return val

    # 3. Numeric / Experience / Notice / Salary / Years
    is_numeric_field = (
        itype_low == "number"
        or imode_low == "numeric"
        or ("[0-9]" in pattern)
        or (max_len is not None and max_len <= 4)
        or any(k in p_low for k in [
            "year", "years", "experience", "how many", "how much", "in days",
            "notice", "notice period", "months", "ctc", "salary", "compensation",
            "lpa", "inr", "pricing execution", "pricing"
        ])
    )

    if is_numeric_field:
        # A. Notice Period
        if "notice" in p_low or "in days" in p_low or "days" in p_low:
            if ans and not is_dummy_mode:
                low_ans = ans.lower().strip()
                if any(w in low_ans.split() for w in ["immediate", "ready", "0", "zero", "none"]) or low_ans in ("0", "zero", "none", "immediate"):
                    val = "0"
                else:
                    digits = re.findall(r"\d+", ans)
                    val = digits[0][:3] if digits else "30"
            else:
                val = "30"
            if max_len:
                val = val[:max_len]
            return val

        # B. Salary / CTC / Compensation
        if any(k in p_low for k in ["ctc", "salary", "lpa", "compensation"]):
            if ans and not is_dummy_mode:
                digits = re.findall(r"\d+", ans)
                val = digits[0] if digits else "1200000"
            else:
                val = "1200000"
            if max_len:
                val = val[:max_len]
            return val

        # C. Years of Experience (General or Specific skill)
        if any(k in p_low for k in ["year", "experience", "how many", "pricing", "pricing execution"]) or (max_len is not None and max_len <= 3):
            if ans and not is_dummy_mode:
                low_ans = ans.lower()
                has_negation = bool(re.search(r"\b(no|none|never|zero|0|fresher|haven't|not\s+have|without)\b", low_ans))
                if has_negation and ("no experience" in low_ans or "0" in low_ans or "none" in low_ans or "without" in low_ans):
                    val = "0"
                else:
                    digits = re.findall(r"\d+", ans)
                    if digits:
                        num = int(digits[0])
                        num = min(max(0, num), 30)
                        val = str(num)
                    else:
                        val = "0"
            else:
                val = "2"
            if max_val is not None:
                try:
                    val = str(min(int(val), max_val))
                except Exception:
                    pass
            if max_len:
                val = val[:max_len]
            return val or "0"

        # D. Generic numbers
        if ans and not is_dummy_mode:
            digits = re.findall(r"\d+", ans)
            val = digits[0][:4] if digits else "1"
        else:
            val = "1"
        if max_len:
            val = val[:max_len]
        return val or "1"

    # 4. URL / Website / Portfolio / LinkedIn / GitHub
    if any(k in p_low for k in ["website", "portfolio", "github", "linkedin", "profile link", "url"]) or itype_low == "url":
        if ans and not is_dummy_mode:
            val = ans
        elif "github" in p_low:
            val = "https://github.com/mrinshad"
        elif "linkedin" in p_low:
            val = "https://www.linkedin.com/in/rinshad"
        else:
            val = "https://github.com/mrinshad"
        if max_len:
            val = val[:max_len]
        return val

    # 5. City / Location / Address
    if any(k in p_low for k in ["city", "location", "address", "state"]):
        val = ans if (ans and not is_dummy_mode) else "Malappuram"
        if max_len:
            val = val[:max_len]
        return val

    # 6. Generic Text / Textarea
    if ans and not is_dummy_mode:
        val = ans
    else:
        val = "Yes"
    if max_len:
        val = val[:max_len]
    return val


def fill_text_field(
    input_locator,
    value: str,
    delay_ms: int = 15,
    handle_city_typeahead: bool = False,
) -> bool:
    """Safely populate a text/textarea field, optionally completing city typeahead."""
    try:
        if input_locator.count() == 0:
            return False
        inp = input_locator.first
        inp.scroll_into_view_if_needed()
        inp.click(force=True)
        inp.fill("")
        if delay_ms > 0:
            inp.press_sequentially(value, delay=delay_ms)
        else:
            inp.fill(value)

        if handle_city_typeahead:
            page = inp.page
            page.wait_for_timeout(600)
            auto_options = page.locator(
                "[data-floating-ui-portal] p, [data-floating-ui-portal] li, "
                "[data-floating-ui-portal] [role='option'], .basic-typeahead__selectable-list li, .search-typeahead-v2__hit"
            ).all()
            if auto_options:
                try:
                    auto_options[0].click(timeout=1500)
                except Exception:
                    inp.press("ArrowDown")
                    inp.press("Enter")
            else:
                inp.press("ArrowDown")
                inp.press("Enter")
        return True
    except Exception:
        try:
            input_locator.first.fill(value)
            return True
        except Exception:
            return False


def fill_numeric_field(
    input_locator,
    value: str,
    max_len: Optional[int] = None,
    max_val: Optional[int] = None,
) -> bool:
    """Populate a numeric field with clean sanitized digits."""
    digits = re.sub(r"\D", "", value or "") or "0"
    if max_val is not None:
        try:
            digits = str(min(int(digits), max_val))
        except Exception:
            pass
    if max_len:
        digits = digits[:max_len]
    return fill_text_field(input_locator, digits, delay_ms=10)


def select_dropdown(
    select_locator,
    option_text: str,
    extracted_options: Optional[List[str]] = None,
    prompt: str = "",
) -> Optional[str]:
    """
    Match `option_text` against `<select>` options (or ARIA dropdown) using
    `match_option_to_answer` plus substring fallback, and select the match.
    Returns the display text selected, or None if no match succeeded.
    """
    try:
        if select_locator.count() == 0:
            return None
        sel = select_locator.first
        tag = sel.evaluate("e => e.tagName.toLowerCase()")
        if tag == "select":
            sel_opts = sel.locator("option").all()
            opts_list = extracted_options if extracted_options is not None else [
                o.inner_text().strip() for o in sel_opts
                if o.inner_text().strip() and o.inner_text().strip().lower() not in ("select", "select an option", "please select", "choose", "-- select --")
            ]
            best_opt_text = match_option_to_answer(option_text, opts_list, prompt)
            matched_opt_val = None
            matched_display = None

            if best_opt_text:
                for opt in sel_opts:
                    if opt.inner_text().strip().lower() == best_opt_text.lower():
                        matched_opt_val = opt.get_attribute("value")
                        matched_display = best_opt_text
                        break

            if matched_opt_val is None:
                ans_low = (option_text or "").lower().strip()
                for opt in sel_opts:
                    otxt_raw = opt.inner_text().strip()
                    otxt = otxt_raw.lower()
                    oval = (opt.get_attribute("value") or "").strip().lower()
                    if (
                        otxt == ans_low or oval == ans_low
                        or (ans_low and ans_low in otxt) or (otxt and otxt in ans_low)
                        or (ans_low.replace("+", "") and ans_low.replace("+", "") in otxt)
                    ):
                        matched_opt_val = opt.get_attribute("value")
                        matched_display = otxt_raw or option_text
                        break

            if matched_opt_val is not None:
                if sel.input_value() != matched_opt_val:
                    sel.select_option(value=matched_opt_val)
                return matched_display or option_text
            return None

        # Custom dropdown fallback
        sel.click(force=True)
        time.sleep(0.3)
        option_locator = sel.page.locator(
            f"[role='option']:has-text('{option_text}'), li:has-text('{option_text}')"
        ).first
        if option_locator.count() > 0 and option_locator.is_visible():
            option_locator.click(force=True)
            return option_text
    except Exception:
        pass
    return None


def select_radio(
    field_locator,
    option_text: str,
    extracted_options: Optional[List[str]] = None,
    options_data: Optional[List[Dict[str, Any]]] = None,
    prompt: str = "",
) -> Optional[str]:
    """
    Find and click the matching radio button inside a container using Question Bank
    option matching, DOM ID click (if options_data given), or label/value fallback.
    Returns selected display string or None.
    """
    try:
        if field_locator.count() == 0 or not option_text:
            return None
        opts_list = extracted_options or []
        matched_opt_text = match_option_to_answer(option_text, opts_list, prompt) if opts_list else None
        clicked = False

        if matched_opt_text and options_data:
            target_id = next((item.get("id") for item in options_data if item.get("text") == matched_opt_text), None)
            if target_id:
                field_locator.page.evaluate("""id => {
                    const el = document.getElementById(id);
                    if (el) {
                        el.click();
                        el.dispatchEvent(new Event('change', { bubbles: true }));
                    }
                }""", target_id)
                clicked = True

        if not clicked:
            ans_low = option_text.lower().strip()
            for opt in field_locator.locator(
                "div[role='radio']:visible, label:visible, .fb-radio-label:visible, .artdeco-radio-button__label:visible"
            ).all():
                p_el = opt.locator("p").first
                opt_txt = (p_el.inner_text() if p_el.count() > 0 else opt.inner_text()).strip()
                opt_low = opt_txt.lower()
                if opt_low and (
                    (matched_opt_text and opt_low == matched_opt_text.lower())
                    or opt_low == ans_low
                    or (ans_low in ("yes", "y", "true") and "yes" in opt_low)
                    or (ans_low in ("no", "n", "false") and "no" in opt_low)
                    or (len(ans_low) > 2 and (opt_low in ans_low or ans_low in opt_low))
                ):
                    opt.click(force=True)
                    clicked = True
                    matched_opt_text = matched_opt_text or opt_txt
                    break

        if not clicked:
            for r in field_locator.locator("input[type='radio']").all():
                val = (r.get_attribute("value") or "").strip()
                v_low = val.lower()
                if v_low and (v_low == ans_low or (matched_opt_text and v_low == matched_opt_text.lower())):
                    r.click(force=True)
                    clicked = True
                    matched_opt_text = matched_opt_text or val
                    break

        return (matched_opt_text or option_text) if clicked else None
    except Exception:
        return None


def check_checkbox_group(
    field_locator,
    answer: str,
    extracted_options: List[str],
    options_data: Optional[List[Dict[str, Any]]] = None,
    prompt: str = "",
) -> List[str]:
    """Select one or more matching checkboxes in a multi-checkbox group."""
    checked_labels: List[str] = []
    if field_locator.count() == 0 or not answer:
        return checked_labels
    try:
        for part in [p.strip() for p in re.split(r'[,;|\n]', answer) if p.strip()]:
            matched_text = match_option_to_answer(part, extracted_options, prompt)
            if options_data and matched_text:
                for item in options_data:
                    if item.get("text") == matched_text and item.get("id"):
                        field_locator.page.evaluate("""id => {
                            const el = document.getElementById(id);
                            if (el && !el.checked) {
                                el.click();
                                el.dispatchEvent(new Event('change', { bubbles: true }));
                            }
                        }""", item["id"])
                        checked_labels.append(matched_text)
            else:
                target_low = (matched_text or part).lower()
                for cb in field_locator.locator("input[type='checkbox']").all():
                    cb_id = cb.get_attribute("id") or ""
                    cb_lbl = field_locator.locator(f"label[for='{cb_id}']").first if cb_id else None
                    cb_text = (cb_lbl.inner_text() if cb_lbl and cb_lbl.count() > 0 else cb.get_attribute("value") or "").strip()
                    if cb_text and (target_low in cb_text.lower() or cb_text.lower() in target_low):
                        if not cb.is_checked():
                            (cb_lbl if cb_lbl and cb_lbl.count() > 0 else cb).click(force=True)
                        checked_labels.append(cb_text)
    except Exception:
        pass
    return checked_labels


def check_checkbox(checkbox_locator, check: bool = True) -> bool:
    """Check or uncheck a single checkbox."""
    try:
        if checkbox_locator.count() == 0:
            return False
        cb = checkbox_locator.first
        if check and not cb.is_checked():
            cb.check(force=True)
        elif not check and cb.is_checked():
            cb.uncheck(force=True)
        return True
    except Exception:
        return False


def upload_resume(page: Page, resume_path: Optional[str]) -> bool:
    """Locate file input and upload resume if file exists."""
    if not resume_path or not os.path.exists(resume_path):
        return False
    try:
        file_input = page.locator("input[type='file']").first
        if file_input.count() > 0:
            file_input.set_input_files(resume_path)
            page.wait_for_timeout(1000)
            return True
    except Exception:
        pass
    return False


def fill_contact_info(page: Page, phone: str = "9895612423", city: str = "Malappuram"):
    """Fill standard contact phone and city typeahead autocomplete if empty."""
    try:
        phone_input = page.locator("input[type='tel'], input[id*='phone'], input[name*='phone']").first
        if phone_input.count() > 0 and phone_input.is_visible():
            current_val = phone_input.input_value().strip()
            if not current_val:
                phone_input.click()
                phone_input.press_sequentially(phone, delay=30)
                page.wait_for_timeout(300)
    except Exception:
        pass

    try:
        city_input = page.locator(
            "input[id*='city' i], input[name*='city' i], input[placeholder*='city' i], "
            "input[aria-label*='city' i], input[id*='location' i], input[name*='location' i], "
            "input[placeholder*='location' i], input[aria-label*='location' i]"
        ).first
        if city_input.count() > 0 and city_input.is_visible():
            current_val = city_input.input_value().strip()
            if not current_val:
                city_input.click()
                city_input.press_sequentially(city, delay=25)
                page.wait_for_timeout(600)
                options = page.locator(
                    "[data-floating-ui-portal] p, [data-floating-ui-portal] li, [data-floating-ui-portal] [role='option'], "
                    ".basic-typeahead__selectable-list li, .search-typeahead-v2__hit"
                ).all()
                if options:
                    try:
                        options[0].click(timeout=2000)
                    except Exception:
                        city_input.press("ArrowDown")
                        city_input.press("Enter")
                else:
                    city_input.press("ArrowDown")
                    city_input.press("Enter")
                page.wait_for_timeout(300)
    except Exception:
        pass


def safe_click_button(page: Page, locator, timeout_ms: int = 4000, desc: str = "button") -> bool:
    """
    Robustly clicks an element with multiple fallbacks:
    1. Center-scrolls into viewport so sticky headers/navbars do not overlap it.
    2. Tries Playwright click with no_wait_after=True so background network requests don't time out the click.
    3. Tries Playwright force=True click with no_wait_after=True.
    4. Falls back to direct DOM JavaScript click and MouseEvent dispatch (immune to coordinate/occlusion/focus bugs).
    Returns True if click succeeded, False if all attempts failed.
    """
    if not locator:
        return False
    try:
        if locator.count() == 0:
            return False
    except Exception:
        return False

    target = locator.first

    # 1. Scroll into center of viewport
    try:
        page.evaluate("el => { if (el) el.scrollIntoView({ block: 'center', inline: 'nearest' }); }", target.element_handle())
    except Exception:
        try:
            target.scroll_into_view_if_needed(timeout=1500)
        except Exception:
            pass

    # 2. Standard Playwright click with no_wait_after=True
    try:
        target.click(timeout=timeout_ms, no_wait_after=True)
        return True
    except Exception:
        pass

    # 3. Forced Playwright click with no_wait_after=True
    try:
        target.click(force=True, timeout=timeout_ms, no_wait_after=True)
        return True
    except Exception:
        pass

    # 4. Direct DOM JavaScript click and event dispatch
    try:
        page.evaluate("""el => {
            if (el) {
                el.scrollIntoView({ block: 'center', inline: 'nearest' });
                el.focus();
                el.dispatchEvent(new MouseEvent('mousedown', { bubbles: true, cancelable: true }));
                el.dispatchEvent(new MouseEvent('mouseup', { bubbles: true, cancelable: true }));
                el.click();
            }
        }""", target.element_handle())
        return True
    except Exception:
        pass

    return False


def is_submission_confirmed(page: Page) -> bool:
    """Check if application submission confirmation is rendered on page."""
    current_url = page.url.lower()
    if any(k in current_url for k in ["post-apply", "postapply", "confirmation", "applied"]):
        return True
    confirmation_locators = [
        "h1:has-text('Your application has been submitted')",
        "h1:has-text('Application submitted')",
        "div:has-text('Application submitted')",
        "div:has-text('Your application has been submitted')",
        "div:has-text('Your application was sent')",
        ":has-text('Application sent')",
    ]
    for sel in confirmation_locators:
        try:
            if page.locator(sel).count() > 0 and page.locator(sel).first.is_visible():
                return True
        except Exception:
            pass
    return False
