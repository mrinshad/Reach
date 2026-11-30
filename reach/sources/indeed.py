"""Reach Sources: Indeed Jobs Discovery & Extraction Crawler.

Discovers Indeed job openings (with preference for 'Easily apply' tag):
1. Opens localized Indeed site (in.indeed.com for India, indeed.com worldwide).
2. Scrolls and detects job cards (data-jk, jobTitle, company, location).
3. Cross-platform dismissed-roles check (skips roles matching user blacklist).
4. Clicks active cards to harvest full JD, parses experience, and harvests recruiter emails.
5. Saves to PostgreSQL (posts table) with category='INDEED_APPLY', status='DISCOVERED'.
"""

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from typing import Any, Callable, Dict, List, Optional, Set, Tuple
from urllib.parse import urlencode

from playwright.sync_api import Page, sync_playwright
from reach.core.browser import launch_browser_context
from reach.core.config import is_headless, load_config
from reach.core.text import canonicalize_url, extract_emails, extract_phone_numbers
from reach.screening import check_title_previously_dismissed, extract_experience, get_dismissed_role_titles
from src.db.posts import upsert_post
from src.db.settings import get_setting

INDEED_BASE_URL = "https://www.indeed.com"
INDEED_IN_BASE_URL = "https://in.indeed.com"

PUBLIC_EMAIL_DOMAINS = {
    "gmail.com", "googlemail.com", "hotmail.com", "outlook.com",
    "yahoo.com", "yahoo.co.in", "yahoo.co.uk", "yahoo.com.br",
    "live.com", "msn.com", "icloud.com", "me.com", "mac.com",
    "proton.me", "protonmail.com", "aol.com", "zoho.com",
    "mail.com", "yandex.com", "gmx.com", "rediffmail.com",
    "indeed.com", "github.com",
}


def build_indeed_search_url(
    keywords: str,
    location: str = "India",
    time_filter: str = "24h",
    start: int = 0,
) -> str:
    """Construct an Indeed job search URL with the 'Easily apply' filter and recency filter."""
    kw_clean = (keywords or "").strip()
    loc_clean = (location or "India").strip()

    tf_low = (time_filter or "").lower().strip()
    fromage = ""
    if tf_low in ("24h", "1", "today", "past 24 hours"):
        fromage = "1"
    elif tf_low in ("week", "7", "past week"):
        fromage = "7"
    elif tf_low in ("14", "14d", "14 days", "2 weeks"):
        fromage = "14"
    elif tf_low in ("month", "30", "past month"):
        fromage = "30"

    base = INDEED_IN_BASE_URL if "india" in loc_clean.lower() else INDEED_BASE_URL

    params = [
        ("q", kw_clean),
        ("l", loc_clean),
        ("sc", "0kf:attr(DSQF7);"),
    ]
    if fromage:
        params.append(("fromage", fromage))
    if start > 0:
        params.append(("start", str(start)))

    query_str = urlencode(params)
    return f"{base}/jobs?{query_str}"


def is_job_title_relevant(title: str, query: str) -> Tuple[bool, str]:
    """Verify if an Indeed job title matches the user's targeted keywords."""
    if not title:
        return False, "Missing job title"

    t_low = title.lower()
    q_low = (query or "").lower().strip()

    irrelevant_keywords = [
        "driver", "cook", "chef", "nurse", "waiter", "security guard",
        "carpenter", "plumber", "electrician", "telecaller", "cashier",
        "receptionist", "data entry", "bpo", "housekeeping",
    ]
    for irr in irrelevant_keywords:
        if irr in t_low and irr not in q_low:
            return False, f"Irrelevant occupation: {irr}"

    return True, ""


def detect_cloudflare_challenge(page: Page) -> bool:
    """Detect if Cloudflare Turnstile or captcha challenge is active on the page."""
    try:
        title = (page.title() or "").lower()
        if "just a moment" in title or "attention required" in title:
            return True

        indicators = [
            "iframe[src*='challenges.cloudflare.com']",
            "div#challenge-running",
            "div#cf-challenge-running",
            "div.cf-turnstile-wrapper",
            "iframe[title*='Cloudflare']",
            "text='Additional Verification Required'",
            "text='Verify you are human'",
        ]
        for sel in indicators:
            if page.locator(sel).count() > 0:
                return True
    except Exception:
        pass
    return False


def handle_cloudflare_or_captcha_pause(
    page: Page,
    logger=print,
    max_wait_seconds: int = 120,
    task_manager=None,
) -> bool:
    """Pause execution if Cloudflare challenge is active and wait for manual completion."""
    if not detect_cloudflare_challenge(page):
        return True

    logger("\n" + "=" * 66)
    logger("  🛡️ CLOUDFLARE VERIFICATION DETECTED ON INDEED")
    logger("  'Additional Verification Required' (Ray ID / Cloudflare Turnstile)")
    logger("  ⚠️ Automation paused for manual user approval in the browser.")
    logger("=" * 66)

    start_time = time.time()
    last_heartbeat = start_time
    poll_interval = 2.0

    while time.time() - start_time < max_wait_seconds:
        if task_manager and hasattr(task_manager, "is_cancel_requested") and task_manager.is_cancel_requested():
            logger("  🛑 Task cancelled by user while waiting for Cloudflare verification.")
            return False

        if task_manager and hasattr(task_manager, "check_pause"):
            task_manager.check_pause()

        page.wait_for_timeout(int(poll_interval * 1000))

        now = time.time()
        if now - last_heartbeat >= 15.0:
            elapsed = int(now - start_time)
            remaining = max(0, int(max_wait_seconds - elapsed))
            logger(f"  ⏳ Cloudflare challenge active: Waiting for manual approval in browser ({elapsed}s elapsed, {remaining}s remaining)...")
            last_heartbeat = now

        if not detect_cloudflare_challenge(page):
            page.wait_for_timeout(2000)
            if not detect_cloudflare_challenge(page):
                logger("  🎉 ✓ Cloudflare verification completed! Resuming Indeed workflow...")
                return True

    logger(f"  ⏱️ Timed out waiting for Cloudflare verification after {max_wait_seconds}s.")
    return False


def wait_for_indeed_job_cards_loaded(page: Page, timeout_ms: int = 15000, logger=print, task_manager=None) -> bool:
    """Wait until Indeed job cards render on the page."""
    handle_cloudflare_or_captcha_pause(page, logger=logger, task_manager=task_manager)
    selectors = [
        "div.job_seen_beacon",
        "td.resultContent",
        "div.cardOutline",
        "div[data-testid='jobsearch-JobComponent']",
        "ul.css-zu9cdh",
        "div#mosaic-provider-jobcards",
    ]
    for sel in selectors:
        try:
            page.wait_for_selector(sel, state="attached", timeout=timeout_ms // len(selectors))
            return True
        except Exception:
            pass
    return False


def extract_indeed_job_card_metadata(card) -> Dict[str, Any]:
    """Extract metadata from an individual Indeed search job card element."""
    title = ""
    company = ""
    location = ""
    job_key = ""
    job_url = ""
    snippet = ""
    has_easily_apply = False
    is_already_applied = False

    try:
        title_el = card.locator("h2.jobTitle span, a.jcs-JobTitle span, h2.jobTitle a, h2.jobTitle").first
        if title_el.count() > 0:
            title = title_el.inner_text().strip()

        link_el = card.locator("a.jcs-JobTitle, a[data-jk], h2.jobTitle a").first
        if link_el.count() > 0:
            job_key = link_el.get_attribute("data-jk") or ""
            href = link_el.get_attribute("href") or ""
            if not job_key and "jk=" in href:
                m = re.search(r"jk=([a-zA-Z0-9]+)", href)
                if m:
                    job_key = m.group(1)
            if job_key:
                job_url = f"{INDEED_BASE_URL}/viewjob?jk={job_key}"
            elif href.startswith("http"):
                job_url = href
            elif href.startswith("/"):
                job_url = f"{INDEED_BASE_URL}{href}"

        company_el = card.locator("[data-testid='company-name'], span.css-1x79gah, span.companyName, .company_location span").first
        if company_el.count() > 0:
            company = company_el.inner_text().strip()

        loc_el = card.locator("[data-testid='text-location'], div.companyLocation, span.companyLocation").first
        if loc_el.count() > 0:
            location = loc_el.inner_text().strip()

        snippet_el = card.locator("div.css-9446fg, div.job-snippet, ul.css-9446fg").first
        if snippet_el.count() > 0:
            snippet = snippet_el.inner_text().strip()

        card_text_lower = card.inner_text().lower()
        if "easily apply" in card_text_lower or "easy apply" in card_text_lower:
            has_easily_apply = True
        if "applied" in card_text_lower:
            is_already_applied = True

    except Exception:
        pass

    return {
        "title": title,
        "company": company or "Unknown Company",
        "location": location,
        "job_key": job_key,
        "job_url": job_url,
        "snippet": snippet,
        "has_easily_apply": has_easily_apply,
        "is_already_applied": is_already_applied,
    }


def harvest_jd_text_and_emails(page: Page, card, job_key: str, logger=print) -> Tuple[str, List[str]]:
    """Click job card to load right-side JD pane and harvest text and recruiter emails."""
    full_text = ""
    emails = []

    try:
        card.click(force=True)
        page.wait_for_timeout(1500)

        jd_pane_selectors = [
            "div#jobDescriptionText",
            "div.jobsearch-jobDescriptionText",
            "div#viewJobSSRRoot",
            "div[data-testid='jobsearch-JobComponent']",
        ]
        for sel in jd_pane_selectors:
            el = page.locator(sel).first
            if el.count() > 0 and el.is_visible():
                full_text = el.inner_text().strip()
                if full_text:
                    break

        if not full_text:
            side_pane = page.locator("div.jobsearch-RightPane, div.vjs-highlight").first
            if side_pane.count() > 0:
                full_text = side_pane.inner_text().strip()

        if full_text:
            extracted = extract_emails(full_text)
            for em in extracted:
                if em not in emails:
                    emails.append(em)

    except Exception as e:
        logger(f"  Note during JD harvesting: {e}")

    return full_text, emails


def scrape_indeed_jobs(
    keywords: str = "Full Stack Developer",
    location: str = "India",
    time_filter: str = "24h",
    cycles: int = 8,
    max_jobs: int = 50,
    pacing: str = "safe",
    auto_apply: bool = False,
    task_manager=None,
) -> Dict[str, Any]:
    """Autonomous Indeed job discovery crawler."""
    logger = task_manager.log if task_manager else print

    kw_clean = (keywords or "").strip()
    loc_clean = (location or "India").strip()
    base_domain = INDEED_IN_BASE_URL if "india" in loc_clean.lower() else INDEED_BASE_URL
    scroll_cycles = int(cycles) if cycles and int(cycles) > 0 else 8
    target_max = int(max_jobs) if max_jobs and int(max_jobs) > 0 else 50
    active_headless = is_headless()

    if kw_clean:
        params = {"q": kw_clean}
        if loc_clean:
            params["l"] = loc_clean
        tf = (time_filter or "24h").lower().strip()
        if tf in ("24h", "1d", "day"):
            params["fromage"] = "1"
        elif tf in ("3d", "3days"):
            params["fromage"] = "3"
        elif tf in ("7d", "week", "1w"):
            params["fromage"] = "7"
        elif tf in ("14d", "2w"):
            params["fromage"] = "14"

        params["sc"] = "0kf:attr(DS3S6);"
        target_url = f"{base_domain}/jobs?{urlencode(params)}"
    else:
        target_url = base_domain

    logger("=" * 66)
    logger("🚀 Indeed Job Portal — Autonomous Job Collector")
    logger(f"  Target URL:       {target_url}")
    logger(f"  Search Query:     {kw_clean if kw_clean else '(Direct Feed / No Query)'}")
    logger(f"  Location:         {loc_clean}")
    logger(f"  Max Openings:     {target_max}")
    logger(f"  Scroll Cycles:    {scroll_cycles}")
    logger(f"  Headless Mode:    {'True' if active_headless else 'False'}")
    logger("=" * 66)

    discovered_count = 0
    auto_dismissed_count = 0
    emails_harvested_count = 0

    with sync_playwright() as playwright:
        context = launch_browser_context(playwright, headless=active_headless)
        page = context.pages[0] if context.pages else context.new_page()

        try:
            page.goto(target_url, wait_until="domcontentloaded", timeout=45000)
            page.wait_for_timeout(3000)
        except Exception as e:
            logger(f"  ⚠️ Notice during page navigation: {e}")

        handle_cloudflare_or_captcha_pause(page, logger=logger, task_manager=task_manager)
        wait_for_indeed_job_cards_loaded(page, timeout_ms=12000, logger=logger, task_manager=task_manager)

        collected_cards_map: Dict[str, Dict[str, Any]] = {}
        raw_cards = page.locator("div.job_seen_beacon, td.resultContent, div.cardOutline").all()
        for c in raw_cards:
            try:
                meta = extract_indeed_job_card_metadata(c)
                jk = meta.get("job_key") or (hashlib.sha256(meta.get("job_url", "").encode()).hexdigest()[:12] if meta.get("job_url") else "")
                if jk and jk not in collected_cards_map:
                    meta["card_locator"] = c
                    collected_cards_map[jk] = meta
            except Exception:
                pass

        for cycle_idx in range(1, scroll_cycles + 1):
            if len(collected_cards_map) >= target_max:
                break

            prev_count = len(collected_cards_map)
            page.evaluate("""() => {
                const cards = document.querySelectorAll('div.job_seen_beacon, td.resultContent, div.cardOutline');
                if (cards.length > 0) {
                    cards[cards.length - 1].scrollIntoView({ behavior: 'smooth', block: 'end' });
                } else {
                    window.scrollBy(0, 700);
                }
            }""")
            page.wait_for_timeout(1200)

            fresh_cards = page.locator("div.job_seen_beacon, td.resultContent, div.cardOutline").all()
            for c in fresh_cards:
                try:
                    meta = extract_indeed_job_card_metadata(c)
                    jk = meta.get("job_key") or (hashlib.sha256(meta.get("job_url", "").encode()).hexdigest()[:12] if meta.get("job_url") else "")
                    if jk and jk not in collected_cards_map:
                        meta["card_locator"] = c
                        collected_cards_map[jk] = meta
                except Exception:
                    pass

        target_cards = list(collected_cards_map.values())[:target_max]
        logger(f"  ✓ Found {len(target_cards)} unique job openings.")

        dismissed_titles = get_dismissed_role_titles()

        for idx, job_meta in enumerate(target_cards, start=1):
            title = job_meta["title"]
            company = job_meta["company"]
            j_loc = job_meta["location"] or loc_clean
            job_url = job_meta["job_url"]
            jk = job_meta.get("job_key") or hashlib.sha256(job_url.encode()).hexdigest()[:12]
            post_id = f"indeed_{jk}"

            is_prev_dismissed, dismiss_reason = check_title_previously_dismissed(title, dismissed_titles)
            if is_prev_dismissed:
                post_record = {
                    "id": post_id,
                    "post_url": job_url,
                    "author_name": company,
                    "author_headline": title,
                    "location": j_loc,
                    "full_text": f"Role: {title}\nCompany: {company}\nLocation: {j_loc}\nURL: {job_url}",
                    "category": "INDEED_APPLY",
                    "status": "REJECTED",
                    "rejection_reason": dismiss_reason,
                    "is_dismissed": True,
                }
                upsert_post(post_record)
                auto_dismissed_count += 1
                continue

            card_locator = job_meta.get("card_locator")
            jd_text, emails = "", []
            if card_locator:
                jd_text, emails = harvest_jd_text_and_emails(page, card_locator, jk, logger=logger)

            if not jd_text:
                jd_text = f"Role: {title}\nCompany: {company}\nLocation: {j_loc}\nURL: {job_url}"

            exp_info = extract_experience(jd_text)
            contact_phones = extract_phone_numbers(jd_text)

            post_record = {
                "id": post_id,
                "post_url": job_url,
                "author_name": company,
                "author_headline": title,
                "location": j_loc,
                "full_text": jd_text,
                "detected_emails": emails,
                "contact_phones": contact_phones,
                "min_experience": exp_info.get("min_years"),
                "max_experience": exp_info.get("max_years"),
                "raw_experience": exp_info.get("raw_text"),
                "is_fresher": exp_info.get("is_fresher", False),
                "category": "INDEED_APPLY",
                "status": "DISCOVERED",
            }
            upsert_post(post_record)
            discovered_count += 1
            if emails:
                emails_harvested_count += 1

        context.close()

    crawl_stats = {
        "total_crawled": len(target_cards),
        "newly_added": discovered_count,
        "auto_dismissed": auto_dismissed_count,
        "emails_harvested": emails_harvested_count,
    }
    logger(f"__CRAWL_STATS__: {json.dumps(crawl_stats)}")

    return {
        "total_scanned": len(target_cards),
        "discovered": discovered_count,
        "auto_dismissed": auto_dismissed_count,
        "emails_harvested": emails_harvested_count,
        "crawl_stats": crawl_stats,
    }


run_indeed_apply_crawler = scrape_indeed_jobs


def main():
    parser = argparse.ArgumentParser(description="Indeed Job Crawler")
    parser.add_argument("--query", "-q", default=None, help="Job title or keywords")
    parser.add_argument("--location", "-l", default=None, help="Target location")
    parser.add_argument("--time-filter", "-t", default=None, help="Time filter (24h, week, etc.)")
    parser.add_argument("--cycles", "-c", type=int, default=8, help="Scroll cycles")
    parser.add_argument("--max-jobs", "-m", type=int, default=50, help="Max jobs")
    args = parser.parse_args()

    scrape_indeed_jobs(
        keywords=args.query,
        location=args.location,
        time_filter=args.time_filter,
        cycles=args.cycles,
        max_jobs=args.max_jobs,
    )


if __name__ == "__main__":
    main()


__all__ = [
    "INDEED_BASE_URL",
    "INDEED_IN_BASE_URL",
    "build_indeed_search_url",
    "is_job_title_relevant",
    "detect_cloudflare_challenge",
    "handle_cloudflare_or_captcha_pause",
    "wait_for_indeed_job_cards_loaded",
    "extract_indeed_job_card_metadata",
    "harvest_jd_text_and_emails",
    "scrape_indeed_jobs",
    "run_indeed_apply_crawler",
    "main",
]
