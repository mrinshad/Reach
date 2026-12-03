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


def fill_text_field(input_locator, value: str, delay_ms: int = 20) -> bool:
    """Safely populate a text/textarea field."""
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
        return True
    except Exception:
        try:
            inp.fill(value)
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
    digits = re.sub(r"\D", "", value or "")
    if not digits:
        digits = "0"
    if max_val is not None:
        try:
            digits = str(min(int(digits), max_val))
        except Exception:
            pass
    if max_len:
        digits = digits[:max_len]
    return fill_text_field(input_locator, digits, delay_ms=10)


def select_dropdown(select_or_container, option_text: str) -> bool:
    """
    Select an option in a native <select> element or custom ARIA listbox/dropdown.
    """
    try:
        if select_or_container.count() == 0:
            return False
        el = select_or_container.first
        tag = el.evaluate("e => e.tagName.toLowerCase()")
        if tag == "select":
            try:
                el.select_option(label=option_text)
                return True
            except Exception:
                try:
                    el.select_option(value=option_text)
                    return True
                except Exception:
                    pass

        # Custom dropdown: click to expand, then select option
        el.click(force=True)
        time.sleep(0.3)
        option_locator = el.page.locator(
            f"[role='option']:has-text('{option_text}'), li:has-text('{option_text}')"
        ).first
        if option_locator.count() > 0 and option_locator.is_visible():
            option_locator.click(force=True)
            return True
    except Exception:
        pass
    return False


def select_radio(field_locator, option_text: str) -> bool:
    """
    Find and select matching radio button or its label inside a field container.
    """
    try:
        if field_locator.count() == 0:
            return False
        radio_locator = field_locator.locator(
            f"label:has-text('{option_text}'), input[type='radio'][value*='{option_text}' i]"
        ).first
        if radio_locator.count() > 0:
            radio_locator.click(force=True)
            return True
    except Exception:
        pass
    return False


def check_checkbox(checkbox_locator, check: bool = True) -> bool:
    """Check or uncheck a checkbox."""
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
