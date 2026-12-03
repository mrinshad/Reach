"""
Rate limiting, safe pacing, and anti-abuse safeguard detection for Easy Apply.
Detects LinkedIn daily submission limits and fast-pace warnings,
persisting safeguard cooldowns in settings.
"""

import datetime
import time
from typing import Any, Dict, Optional, Tuple
from playwright.sync_api import Page

from reach.core.config import get_setting, set_setting

DAILY_LIMIT_KEYWORDS = [
    "reached today’s easy apply limit",
    "reached today's easy apply limit",
    "reached today's easy apply",
    "reached today’s easy apply",
    "limit easy apply submissions",
    "continue applying tomorrow",
    "save this job and continue applying tomorrow",
    "great effort applying today",
]

FAST_PACE_KEYWORDS = [
    "applying at a fast pace",
    "briefly paused easy apply",
    "safeguard against automated",
    "automated inauthentic activities",
    "risk of restriction",
    "paused easy apply",
    "unusual activity from your account",
]


def check_linkedin_rate_limit(page: Page) -> Optional[str]:
    """
    Check if LinkedIn has displayed a daily submission limit or fast-pace safeguard warning.
    Returns the exact message if detected, or None.
    """
    try:
        dialog_texts = []
        dialogs = page.locator("div[role='dialog'], .artdeco-modal, .artdeco-toast, [data-test-modal]").all()
        for d in dialogs:
            try:
                if d.is_visible():
                    txt = d.inner_text().strip()
                    if txt:
                        dialog_texts.append(txt)
            except Exception:
                pass

        combined_text = " ".join(dialog_texts)
        if not combined_text:
            combined_text = page.locator("body").inner_text(timeout=2000)

        combined_lower = combined_text.lower()

        # 1. Daily Limit Check
        for kw in DAILY_LIMIT_KEYWORDS:
            if kw in combined_lower:
                return (
                    "You reached today’s Easy Apply limit\n\n"
                    "Great effort applying today. We limit Easy Apply submissions to help ensure each application gets the right attention. "
                    "Save this job and continue applying tomorrow. Learn more"
                )

        # 2. Fast Pace Cooldown Check
        for kw in FAST_PACE_KEYWORDS:
            if kw in combined_lower:
                return "LinkedIn Safeguard: Easy Apply briefly paused due to fast pace. Automation halted to protect account."

    except Exception:
        pass

    return None


def get_rate_limit_safeguard_status() -> Dict[str, Any]:
    """Check if LinkedIn safeguard cooldown is currently active."""
    paused_until_raw = get_setting("easy_apply_paused_until", "0")
    reason = get_setting(
        "easy_apply_safeguard_reason",
        "LinkedIn safeguard: Easy Apply temporarily paused due to fast pace to protect account.",
    )
    limit_type = get_setting("easy_apply_limit_type", "fast_pace")
    try:
        paused_until = int(paused_until_raw)
    except Exception:
        paused_until = 0

    now = int(time.time())
    is_paused = paused_until > now
    seconds_remaining = max(0, paused_until - now) if is_paused else 0
    is_daily = (limit_type == "daily_limit") or (
        "today" in (reason or "").lower() and "limit" in (reason or "").lower()
    ) or ("continue applying tomorrow" in (reason or "").lower())

    return {
        "is_paused": is_paused,
        "paused_until": paused_until,
        "seconds_remaining": seconds_remaining,
        "safeguard_reason": reason if is_paused else None,
        "limit_type": "daily_limit" if is_daily else "fast_pace",
        "is_daily_limit": is_daily,
    }


def reset_rate_limit_safeguard() -> Dict[str, Any]:
    """Clear safeguard cooldown in settings to resume Easy Apply immediately."""
    set_setting("easy_apply_paused_until", "0")
    set_setting("easy_apply_safeguard_reason", "")
    set_setting("easy_apply_limit_type", "fast_pace")
    return {"success": True, "message": "Safeguard pause cleared. Easy Apply resumed."}


def record_rate_limit_pause(
    reason: str,
    limit_type: str = "fast_pace",
    duration_seconds: int = 3600,
    paused_until_override: Optional[int] = None,
):
    """Record a rate-limit safeguard cooldown timestamp in persistent settings."""
    paused_until = paused_until_override if paused_until_override is not None else (int(time.time()) + duration_seconds)
    set_setting("easy_apply_paused_until", str(paused_until))
    set_setting("easy_apply_safeguard_reason", reason)
    set_setting("easy_apply_limit_type", limit_type)


def compute_and_record_rate_limit_pause(detail: str) -> Tuple[bool, str]:
    """
    Classify RATE_LIMITED detail as daily_limit or fast_pace, compute pause duration,
    persist safeguard settings, and return (is_daily_limit, clean_detail).
    """
    d_low = (detail or "").lower()
    is_daily = (
        "today’s easy apply limit" in d_low
        or "today's easy apply limit" in d_low
        or "continue applying tomorrow" in d_low
    )
    if is_daily:
        now_dt = datetime.datetime.now()
        tomorrow_1am = (now_dt + datetime.timedelta(days=1)).replace(hour=1, minute=0, second=0, microsecond=0)
        paused_until = max(int(tomorrow_1am.timestamp()), int(time.time() + 8 * 3600))
        clean_detail = (
            "You reached today’s Easy Apply limit\n\n"
            "Great effort applying today. We limit Easy Apply submissions to help ensure each application gets the right attention. "
            "Save this job and continue applying tomorrow. Learn more"
        )
        record_rate_limit_pause(clean_detail, limit_type="daily_limit", paused_until_override=paused_until)
    else:
        clean_detail = detail or "LinkedIn Safeguard: Easy Apply briefly paused due to fast pace."
        record_rate_limit_pause(clean_detail, limit_type="fast_pace", duration_seconds=3600)
    return is_daily, clean_detail


def is_cooldown_active() -> bool:
    """Check if LinkedIn safeguard cooldown is currently active."""
    status = get_rate_limit_safeguard_status()
    return bool(status.get("is_paused", False))
