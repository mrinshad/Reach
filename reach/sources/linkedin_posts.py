"""Reach Sources: LinkedIn Hiring Posts Crawler.

Searches LinkedIn for recent hiring posts matching target role & location:
1. Navigates to LinkedIn content search filtered by past 24h / selected timeframe.
2. Extracts post cards: author, headline, timestamp, full JD text, contact emails/phones.
3. Classifies posts: job seeker (#OpenToWork), spam / comment-bait, email outreach, draft.
4. Persists into PostgreSQL (posts table).
"""

import argparse
import json
import os
import random
import re
import sys
import time
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import quote

from playwright.sync_api import sync_playwright
from reach.core.browser import extract_post_url_from_card, launch_browser_context
from reach.core.config import is_headless
from reach.core.text import canonicalize_url, extract_emails, extract_phone_numbers
from reach.screening.dismissed import check_title_previously_dismissed, get_dismissed_role_titles
from reach.screening.experience import extract_experience
from reach.screening.job_seeker import JOB_SEEKER_PATTERNS, is_job_seeker_post
from reach.screening.spam import check_comment_bait
from reach.core.config import get_setting
from reach.core.db import run_migrations as init_db
from reach.sources.store import get_existing_post_identifiers, upsert_post

LINKEDIN_BASE = "https://www.linkedin.com"


def human_sleep(min_s: float = 1.8, max_s: float = 3.5):
    """Sleep for a random duration to mimic human pacing."""
    time.sleep(random.uniform(min_s, max_s))


def human_scroll(page, distance: int = 400, steps: int = 5):
    """Scroll smoothly in small increments with natural jitter."""
    step_dist = distance / steps
    for _ in range(steps):
        jitter = random.randint(-15, 15)
        page.mouse.wheel(0, step_dist + jitter)
        time.sleep(random.uniform(0.08, 0.2))
    human_sleep(1.0, 2.2)


def build_posts_search_url(keywords: str, date_posted_filter: str = "past-24h") -> str:
    """Build LinkedIn search URL filtered for Posts posted in the requested timeframe."""
    encoded = quote(keywords)
    return (
        f"{LINKEDIN_BASE}/search/results/content/"
        f"?keywords={encoded}"
        f"&origin=GLOBAL_SEARCH_HEADER"
        f"&sortBy=%22date_posted%22"
        f"&datePosted=%22{date_posted_filter}%22"
    )


def get_max_cutoff_hours(time_filter: str, now: Optional[datetime] = None) -> Tuple[float, str]:
    """Compute maximum post age in hours and LinkedIn datePosted query parameter from time filter."""
    now = now or datetime.now()
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    hours_since_midnight = (now - midnight).total_seconds() / 3600.0

    tf = (time_filter or "24h").strip().lower()

    if tf == "today":
        max_hours = hours_since_midnight + 0.5
        date_param = "past-24h"
    elif tf == "yesterday":
        max_hours = hours_since_midnight + 24.5
        date_param = "past-week" if max_hours > 24 else "past-24h"
    elif tf in ("24h", "last_24h", "past_24h"):
        max_hours = 24.5
        date_param = "past-24h"
    elif tf in ("2d", "last_2_days", "48h"):
        max_hours = 48.5
        date_param = "past-week"
    elif tf in ("3d", "last_3_days", "72h"):
        max_hours = 72.5
        date_param = "past-week"
    elif tf in ("week", "past_week", "7d"):
        max_hours = 168.5
        date_param = "past-week"
    elif tf.startswith("custom_hours:") or tf.startswith("hours:"):
        try:
            hrs = float(tf.split(":")[1])
            max_hours = hrs + 0.5
            date_param = "past-24h" if max_hours <= 24.5 else ("past-week" if max_hours <= 168.5 else "past-month")
        except (ValueError, IndexError):
            max_hours = 24.5
            date_param = "past-24h"
    elif tf.startswith("custom_days:") or tf.startswith("days:"):
        try:
            dys = float(tf.split(":")[1])
            max_hours = (dys * 24.0) + 0.5
            date_param = "past-24h" if max_hours <= 24.5 else ("past-week" if max_hours <= 168.5 else "past-month")
        except (ValueError, IndexError):
            max_hours = 48.5
            date_param = "past-week"
    else:
        max_hours = 24.5
        date_param = "past-24h"

    return max_hours, date_param


def is_comment_bait_post(text: str) -> bool:
    """Detect if the post asks users to comment to apply or receive details."""
    is_bait, _ = check_comment_bait(text)
    return is_bait


def parse_post_hours_ago(post_date: str) -> float:
    """Parse relative post date string from LinkedIn card into estimated hours ago."""
    if not post_date:
        return 0.0

    clean = re.split(r"[•·]", post_date.strip().lower())[0].strip()

    if clean in ["just now", "now"]:
        return 0.0

    m_match = re.match(r"^(\d+)\s*(?:m|min|minute|minutes)$", clean)
    if m_match:
        return float(m_match.group(1)) / 60.0

    h_match = re.match(r"^(\d+)\s*(?:h|hr|hour|hours)$", clean)
    if h_match:
        return float(h_match.group(1))

    d_match = re.match(r"^(\d+)\s*(?:d|day|days)$", clean)
    if d_match:
        return float(d_match.group(1)) * 24.0

    w_match = re.match(r"^(\d+)\s*(?:w|wk|week|weeks)$", clean)
    if w_match:
        return float(w_match.group(1)) * 168.0

    mo_match = re.match(r"^(\d+)\s*(?:mo|month|months)$", clean)
    if mo_match:
        return float(mo_match.group(1)) * 720.0

    return 0.0


def is_posted_since_midnight(post_date: str, now: Optional[datetime] = None) -> Tuple[bool, float]:
    """Determine whether a post timestamp falls between today's 00:00 midnight and current time."""
    if not post_date:
        return True, 0.0

    if now is None:
        now = datetime.now()

    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    hours_since_midnight = (now - midnight).total_seconds() / 3600.0

    hours_ago = parse_post_hours_ago(post_date)
    is_today = hours_ago <= (hours_since_midnight + 0.5)

    return is_today, hours_ago


def expand_see_more_button(card_element) -> bool:
    """Click the '…more' expander inside a post card."""
    see_more_selectors = [
        'button.feed-shared-inline-show-more-text__see-more-less-toggle',
        'button.update-components-text__see-more-button',
        'button.see-more',
    ]
    for selector in see_more_selectors:
        try:
            buttons = card_element.locator(selector)
            for i in range(buttons.count()):
                btn = buttons.nth(i)
                try:
                    label = (btn.inner_text() or "").strip().lower()
                    if label and "more" in label and "less" not in label and btn.is_visible():
                        btn.click(timeout=2000)
                        human_sleep(0.4, 0.8)
                        return True
                except Exception:
                    continue
        except Exception:
            continue

    try:
        all_buttons = card_element.locator('button')
        for i in range(all_buttons.count()):
            btn = all_buttons.nth(i)
            try:
                label = (btn.inner_text() or "").strip().lower()
                if label in ("…more", "...more", "… more", "... more", "more", "see more"):
                    if btn.is_visible():
                        btn.click(timeout=2000)
                        human_sleep(0.4, 0.8)
                        return True
            except Exception:
                continue
    except Exception:
        pass

    return False


def extract_post_from_card(page, card_element, index: int = 0) -> dict:
    """Extract structured details from a LinkedIn post card."""
    try:
        expand_see_more_button(card_element)
    except Exception:
        pass

    card_text = card_element.inner_text().strip()

    # 1. Author Name & Profile Link
    author_links = card_element.locator('a[href*="/in/"]')
    author_name = ""
    author_profile = ""
    for i in range(author_links.count()):
        al = author_links.nth(i)
        txt = al.inner_text().strip()
        if txt and not author_name:
            author_name = txt.split("\n")[0].split("•")[0].strip()
            author_profile = al.get_attribute("href") or ""
            if "?" in author_profile:
                author_profile = author_profile.split("?")[0]

    # 2. Author Headline & Timestamp
    author_headline = ""
    post_date = ""
    lines = [line.strip() for line in card_text.split("\n") if line.strip()]

    for line in lines[:10]:
        if re.match(r"^\d+[hdmy]\b", line):
            post_date = line.split("•")[0].strip()
        elif (
            not author_headline
            and author_name
            and line != "Feed post"
            and author_name not in line
            and "Follow" not in line
            and not re.search(r"^[•·]?\s*(1st|2nd|3rd\+?)$", line)
            and not re.match(r"^\d+[hdmy]\b", line)
        ):
            author_headline = line

    # 3. Clean Post Body
    body_lines = []
    capture = False
    for line in lines:
        if "Follow" in line:
            capture = True
            continue
        if capture:
            if re.match(r"^\d+$", line) and len(body_lines) > 3:
                break
            body_lines.append(line)

    body_lines = [
        line for line in body_lines
        if not re.fullmatch(r"[…\.]{1,3}\s*(more|less)", line.strip(), re.IGNORECASE)
        and line.strip().lower() not in ("see more", "show more", "show less")
    ]

    post_body = "\n".join(body_lines) if body_lines else card_text

    # 4. Extract Emails & External URLs
    emails = extract_emails(post_body)
    url_regex = r'https?://[^\s<>"]+|www\.[^\s<>"]+'
    found_urls = re.findall(url_regex, post_body)
    external_links = [u for u in found_urls if "linkedin.com" not in u]

    # 5. Extract Direct Post URL directly from DOM
    post_url = extract_post_url_from_card(card_element) or ""
    if not post_url:
        activity_links = card_element.locator('a[href*="/feed/update/urn:li:activity:"]')
        if activity_links.count() > 0:
            post_url = activity_links.first.get_attribute("href") or ""

    exp = extract_experience(post_body)
    is_since_mid, hours_ago = is_posted_since_midnight(post_date)

    return {
        "index": index + 1,
        "author_name": author_name,
        "author_headline": author_headline,
        "author_profile": author_profile,
        "post_date": post_date,
        "post_url": post_url,
        "full_text": post_body,
        "detected_emails": emails,
        "detected_links": external_links,
        "experience": exp,
        "is_job_seeker": is_job_seeker_post(post_body),
        "is_comment_bait": is_comment_bait_post(post_body),
        "is_today": is_since_mid,
        "hours_ago": hours_ago,
    }


def scrape_linkedin_posts(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    headless: Optional[bool] = None,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Execute LinkedIn hiring posts crawl and persistence."""
    init_db()

    base_query = (query or get_setting("search_query") or "Full stack developer").strip()
    raw_location = (location if location is not None else (get_setting("search_location") or "")).strip()
    loc = "" if raw_location.upper() in ("ALL", "ANYWHERE", "NONE") else raw_location

    effective_query = f"{base_query} {loc}".strip() if loc else base_query
    print(f"🔎 [Search Target] Keywords: '{base_query}' | Location: '{loc or 'None'}' => '{effective_query}'")

    time_filter_val = (time_filter or "24h").strip().lower()
    max_cutoff_hours, date_posted_param = get_max_cutoff_hours(time_filter_val)
    print(f"🕒 [Time Window] Filter: '{time_filter_val}' => Max Post Age: ~{max_cutoff_hours:.1f}h")

    search_url = build_posts_search_url(effective_query, date_posted_filter=date_posted_param)

    with sync_playwright() as playwright:
        hl = is_headless() if headless is None else bool(headless)
        mode_desc = "headless mode (silent background)" if hl else "headed mode (visible window)"
        print(f"[1/4] Launching Firefox in {mode_desc}...")
        context = launch_browser_context(playwright, headless=hl)

        page = context.pages[0] if context.pages else context.new_page()

        print("[2/4] Navigating to LinkedIn Posts Search...")
        page.goto(search_url, wait_until="commit", timeout=30000)
        human_sleep(3.5, 5.0)

        # Check for Security Checkpoint / CAPTCHA
        captcha = page.locator("input#captcha-internal, iframe[title*='challenge'], #checkpointSubmitButton")
        if captcha.count() > 0 and captcha.first.is_visible():
            print("\n  SECURITY CHALLENGE / CAPTCHA DETECTED! Waiting...")
            page.wait_for_timeout(60000)

        # Verify login
        login_form = page.locator("form.login__form, input[name='session_key']")
        if login_form.count() > 0 and login_form.first.is_visible():
            print("✗ Not logged in to LinkedIn!")
            context.close()
            return {"error": "Not logged in to LinkedIn"}

        print("[3/4] Scanning feed posts...")
        try:
            page.wait_for_selector('[data-testid="lazy-column"]', timeout=20000)
            lazy_col = page.locator('[data-testid="lazy-column"]')
        except Exception:
            print("  Warning: lazy-column not found, looking for alternative containers...")
            lazy_col = page.locator('main, .scaffold-layout__main')

        existing_identifiers = get_existing_post_identifiers()
        print(f"  [DB Deduplication] Preloaded {len(existing_identifiers)} existing post signatures/URLs.")

        dismissed_titles = get_dismissed_role_titles()
        print(f"  [Auto-Dismiss] Preloaded {len(dismissed_titles)} previously dismissed role titles.")

        email_posts = []
        draft_posts = []
        spam_posts = []
        auto_dismissed_posts = []
        processed_snippets = set()
        skipped_existing_count = 0
        consecutive_older_posts = 0

        max_scroll_cycles = int(cycles) if cycles else 20
        total_scanned_count = 0

        for cycle in range(max_scroll_cycles):
            cards = lazy_col.locator('> div')
            total_cards = cards.count()

            print(f"  [Cycle {cycle+1}/{max_scroll_cycles}] Loaded cards: {total_cards}")

            for i in range(total_cards):
                card = cards.nth(i)
                if card.locator('a[href*="/in/"]').count() == 0:
                    continue

                card_text = card.inner_text().strip()
                if len(card_text) < 80:
                    continue

                snippet = card_text[:120]
                if snippet in processed_snippets:
                    continue
                processed_snippets.add(snippet)
                total_scanned_count += 1

                data = extract_post_from_card(page, card, index=len(email_posts) + len(draft_posts))

                if data["hours_ago"] > max_cutoff_hours:
                    consecutive_older_posts += 1
                    if consecutive_older_posts >= 2:
                        print(f"    -> Reached 2 consecutive posts older than {max_cutoff_hours:.1f}h; stopping scan.")
                        break
                    continue
                else:
                    consecutive_older_posts = 0

                if data["is_job_seeker"]:
                    print(f"    [Skipped] Job-seeker post by '{data['author_name']}'")
                    continue

                url_raw = data.get("post_url", "").strip()
                canon_u, _, _ = canonicalize_url(url_raw)
                url_clean = canon_u or (url_raw.split("?")[0].rstrip("/") if url_raw else "")
                author_clean = data.get("author_name", "").strip().lower()
                text_clean = data.get("full_text", "").strip()[:60].lower()
                sig = f"{author_clean}:{text_clean}"

                is_duplicate = False
                if url_clean and url_clean in existing_identifiers:
                    is_duplicate = True
                elif url_raw and url_raw in existing_identifiers:
                    is_duplicate = True
                elif author_clean and text_clean and sig in existing_identifiers:
                    is_duplicate = True

                if is_duplicate:
                    skipped_existing_count += 1
                    continue

                contact_phones = extract_phone_numbers(data.get("full_text", ""))
                data["contact_phones"] = contact_phones

                is_prev_dismissed, dismiss_reason = check_title_previously_dismissed(data.get("author_headline", ""), dismissed_titles)
                if not is_prev_dismissed and data.get("full_text"):
                    first_lines = [ln.strip() for ln in data["full_text"].split("\n")[:4] if len(ln.strip()) > 3]
                    for ln in first_lines:
                        d_hit, d_why = check_title_previously_dismissed(ln, dismissed_titles)
                        if d_hit:
                            is_prev_dismissed, dismiss_reason = d_hit, d_why
                            break

                if is_prev_dismissed:
                    data["category"] = "DRAFT_PORTAL"
                    data["status"] = "REJECTED"
                    data["rejection_reason"] = dismiss_reason
                    data["is_dismissed"] = True
                    auto_dismissed_posts.append(data)
                elif data["is_comment_bait"]:
                    data["category"] = "DRAFT_PORTAL"
                    data["status"] = "REJECTED"
                    data["rejection_reason"] = "Scam: Comment bait ('comment below' / 'comment interested')"
                    data["is_potential_spam"] = False
                    spam_posts.append(data)
                elif data["detected_emails"]:
                    data["category"] = "EMAIL_OUTREACH"
                    email_posts.append(data)
                else:
                    data["category"] = "DRAFT_PORTAL"
                    draft_posts.append(data)

                if loc:
                    data["location"] = loc

                # Persist to database
                upsert_post(data, skip_if_exists=True)
                if url_clean:
                    existing_identifiers.add(url_clean)
                if url_raw:
                    existing_identifiers.add(url_raw)
                if sig:
                    existing_identifiers.add(sig)

                if progress_callback:
                    progress_callback({
                        "total_scanned": total_scanned_count,
                        "email_posts": len(email_posts),
                        "draft_posts": len(draft_posts),
                    })

            if consecutive_older_posts >= 2:
                break

            human_scroll(page, distance=700, steps=6)
            human_sleep(2.0, 3.5)

        context.close()

    total_added = len(email_posts) + len(draft_posts)
    print("\n" + "=" * 68)
    print(f"  Summary: Scanned {total_scanned_count} posts | {len(email_posts)} Email Outreach | {len(draft_posts)} Drafts | {skipped_existing_count} Skipped")
    print("=" * 68)

    crawl_stats = {
        "total_crawled": total_scanned_count,
        "newly_added": total_added,
        "new_email_outreach": len(email_posts),
        "new_draft_portal": len(draft_posts),
        "new_spam_scam": len(spam_posts),
        "auto_dismissed": len(auto_dismissed_posts),
        "skipped_already_added": skipped_existing_count,
    }
    print(f"__CRAWL_STATS__: {json.dumps(crawl_stats)}")

    return {
        "total_scanned": total_scanned_count,
        "email_posts": len(email_posts),
        "draft_posts": len(draft_posts),
        "skipped_existing": skipped_existing_count,
        "crawl_stats": crawl_stats,
    }


def main():
    parser = argparse.ArgumentParser(description="LinkedIn Posts Scraper")
    parser.add_argument("--query", type=str, default=None, help="Target search keywords")
    parser.add_argument("--location", type=str, default=None, help="Target job place / area")
    parser.add_argument("--time-filter", type=str, default=None, help="Time filter (24h, today, etc.)")
    parser.add_argument("--cycles", type=int, default=None, help="Scroll cycles")
    args, _ = parser.parse_known_args()

    scrape_linkedin_posts(
        query=args.query or os.environ.get("SCRAPER_QUERY"),
        location=args.location or os.environ.get("SCRAPER_LOCATION"),
        time_filter=args.time_filter or os.environ.get("SCRAPER_TIME_FILTER"),
        cycles=args.cycles or (int(os.environ["SCRAPER_CYCLES"]) if "SCRAPER_CYCLES" in os.environ else None),
    )


if __name__ == "__main__":
    main()


__all__ = [
    "LINKEDIN_BASE",
    "build_posts_search_url",
    "get_max_cutoff_hours",
    "parse_post_hours_ago",
    "is_posted_since_midnight",
    "expand_see_more_button",
    "extract_post_from_card",
    "scrape_linkedin_posts",
    "main",
]
