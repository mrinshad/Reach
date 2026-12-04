"""Reach Sources: LinkedIn Job Search & Easy Apply Discovery Crawler.

Discovers LinkedIn job listings filtered by Easy Apply (f_AL=true),
extracts structured job cards, and saves them to the database in category='EASY_APPLY'
with status='DISCOVERED' (Ready to Apply) or auto-applies if configured.
"""

import argparse
import hashlib
import json
import os
import random
import re
import sys
import time
from typing import Any, Callable, Dict, List, Optional
from urllib.parse import quote

from playwright.sync_api import Page, sync_playwright
from reach.core.browser import launch_browser_context
from reach.core.config import is_headless, load_config
from reach.screening.dismissed import check_title_previously_dismissed, get_dismissed_role_titles
from reach.screening.experience import extract_experience
from reach.core.config import get_setting
from reach.core.posts import update_post_status
from reach.sources.store import upsert_post

LINKEDIN_BASE = "https://www.linkedin.com"

COMMON_GEO_IDS = {
    "india": "102713980",
    "bengaluru": "105214831",
    "bangalore": "105214831",
    "kochi": "101174742",
    "cochin": "101174742",
    "hyderabad": "105556991",
    "chennai": "105149562",
    "mumbai": "106164952",
    "pune": "104112529",
    "delhi": "104869687",
    "noida": "104145902",
    "gurgaon": "106888324",
    "united states": "103644278",
    "us": "103644278",
    "united kingdom": "101165590",
    "uk": "101165590",
    "canada": "101174742",
    "germany": "101282230",
    "dubai": "100459316",
    "singapore": "102454443",
    "remote": "103644278",
}


def build_easy_apply_search_url(keywords: str, location: str = "India", time_filter: str = "24h") -> str:
    """Build a LinkedIn job search URL with Easy Apply (f_AL=true) filter and geoId."""
    kw = (keywords or "").strip()
    loc = (location or "India").strip()

    time_map = {
        "24h": "r86400",
        "week": "r604800",
        "month": "r2592000",
        "all": "",
    }
    tpr = time_map.get(time_filter.lower(), "r86400")

    url = f"{LINKEDIN_BASE}/jobs/search-results/?keywords={quote(kw)}&location={quote(loc)}&f_AL=true"

    loc_lower = loc.lower()
    geo_id = None
    for k, gid in COMMON_GEO_IDS.items():
        if k in loc_lower or loc_lower in k:
            geo_id = gid
            break

    if geo_id:
        url += f"&geoId={geo_id}"
    if tpr:
        url += f"&f_TPR={tpr}"

    return url


def ensure_search_location(page: Page, target_location: str, logger=print):
    """Verify that the active LinkedIn search page reflects the requested location."""
    if not target_location or target_location.lower() in ["all", "any"]:
        return

    target_low = target_location.lower().strip()
    try:
        loc_btn = page.locator("button[aria-label*='Location filter'], button[aria-label*='location filter']").first
        if loc_btn.count() > 0:
            btn_txt = loc_btn.inner_text().lower().strip()
            if target_low in btn_txt:
                return

            logger(f"  📍 Location filter shows '{btn_txt}'. Updating to target '{target_location}'...")
            loc_btn.click()
            page.wait_for_timeout(800)

            loc_input = page.locator(
                "div[role='dialog'] input[type='text'], "
                ".artdeco-modal input[type='text'], "
                "input[aria-label*='Location'], "
                "input[placeholder*='Location']"
            ).first
            if loc_input.count() > 0:
                loc_input.fill("")
                loc_input.type(target_location, delay=60)
                page.wait_for_timeout(1000)

                first_opt = page.locator(
                    "div[role='dialog'] ul li, .artdeco-modal ul li, .basic-typeahead__selectable-list li"
                ).first
                if first_opt.count() > 0:
                    first_opt.click()
                    page.wait_for_timeout(500)

                apply_btn = page.locator(
                    "button[data-control-name='filter_show_results'], "
                    "button[aria-label*='Apply current filter'], "
                    "button:has-text('Show results'), button:has-text('Apply')"
                ).first
                if apply_btn.count() > 0:
                    apply_btn.click()
                    page.wait_for_timeout(2500)
    except Exception as e:
        logger(f"  Note: ensure_search_location soft-check: {e}")


def wait_for_job_cards_loaded(page: Page, timeout_ms: int = 15000, logger=print) -> bool:
    """Wait for LinkedIn job cards to finish loading."""
    start = time.time()
    max_s = timeout_ms / 1000.0
    while time.time() - start < max_s:
        cards_count = page.evaluate("""() => {
            const ckeys = document.querySelectorAll('[componentkey*="job-card-component-ref-"]');
            if (ckeys.length > 0) return ckeys.length;
            const links = document.querySelectorAll('a[href*="/jobs/view/"]');
            return links.length;
        }""")
        if cards_count > 0:
            return True

        if page.locator("[data-occludable-job-id], li.jobs-search-results__list-item, div.job-card-container").count() > 0:
            return True

        page.wait_for_timeout(500)
    return False


def extract_all_search_job_cards(page: Page, max_jobs: Optional[int] = None) -> List[Dict[str, Any]]:
    """Extract all visible job cards from the search results page."""
    jobs = page.evaluate("""() => {
        const results = [];
        const seen = new Set();

        const components = Array.from(document.querySelectorAll('[componentkey*="job-card-component-ref-"]'));
        for (const el of components) {
            const a = el.querySelector('a[href*="/jobs/view/"], a[href*="/view/"]');
            if (!a) continue;
            const href = a.getAttribute('href') || '';
            const m = href.match(/\\/view\\/(\\d+)/);
            const jid = m ? m[1] : '';
            if (!jid || seen.has(jid)) continue;
            seen.add(jid);

            const title = (a.innerText || '').split('\\n')[0].trim();
            const compEl = el.querySelector('.artdeco-entity-lockup__subtitle, [class*="company"]');
            const locEl = el.querySelector('.artdeco-entity-lockup__caption, [class*="location"]');

            const cText = (el.innerText || '').toLowerCase();
            const isApplied = /\\bapplied\\b/.test(cText);

            results.push({
                job_id: jid,
                title: title,
                company: compEl ? compEl.innerText.split('\\n')[0].trim() : 'Company',
                location: locEl ? locEl.innerText.split('\\n')[0].trim() : '',
                url: `https://www.linkedin.com/jobs/view/${jid}/`,
                is_already_applied: isApplied
            });
        }

        if (results.length === 0) {
            const links = Array.from(document.querySelectorAll('a[href*="/jobs/view/"]'));
            for (const a of links) {
                const href = a.getAttribute('href') || '';
                const m = href.match(/\\/jobs\\/view\\/(\\d+)/);
                if (!m) continue;
                const jid = m[1];
                if (seen.has(jid)) continue;
                seen.add(jid);

                let card = a.closest('li') || a.closest('div[data-job-id]') || a.closest('div.job-card-container') || a.parentElement;
                const title = (a.innerText || '').split('\\n')[0].trim();
                const compEl = card ? card.querySelector('.artdeco-entity-lockup__subtitle, [class*="company"]') : null;
                const locEl = card ? card.querySelector('.artdeco-entity-lockup__caption, [class*="location"]') : null;

                const cText = card ? (card.innerText || '').toLowerCase() : '';
                const isApplied = /\\bapplied\\b/.test(cText);

                results.push({
                    job_id: jid,
                    title: title,
                    company: compEl ? compEl.innerText.split('\\n')[0].trim() : 'Company',
                    location: locEl ? locEl.innerText.split('\\n')[0].trim() : '',
                    url: `https://www.linkedin.com/jobs/view/${jid}/`,
                    is_already_applied: isApplied
                });
            }
        }

        if (results.length === 0) {
            const legacyCards = Array.from(document.querySelectorAll('[data-occludable-job-id], [data-job-id], li.jobs-search-results__list-item'));
            for (const c of legacyCards) {
                const jid = c.getAttribute('data-occludable-job-id') || c.getAttribute('data-job-id') || '';
                const a = c.querySelector('a.job-card-container__link, a.job-card-list__title--link, a[href*="/view/"]');
                if (!a) continue;
                const title = (a.innerText || '').split('\\n')[0].trim();
                const href = a.getAttribute('href') || '';
                const idFromHref = (href.match(/\\/view\\/(\\d+)/) || [])[1] || jid;
                if (!idFromHref || seen.has(idFromHref)) continue;
                seen.add(idFromHref);

                const compEl = c.querySelector('.artdeco-entity-lockup__subtitle, .job-card-container__company-name');
                const locEl = c.querySelector('.artdeco-entity-lockup__caption, .job-card-container__metadata-item');

                const cText = (c.innerText || '').toLowerCase();
                const isApplied = /\\bapplied\\b/.test(cText);

                results.push({
                    job_id: idFromHref,
                    title: title,
                    company: compEl ? compEl.innerText.split('\\n')[0].trim() : 'Company',
                    location: locEl ? locEl.innerText.split('\\n')[0].trim() : '',
                    url: `https://www.linkedin.com/jobs/view/${idFromHref}/`,
                    is_already_applied: isApplied
                });
            }
        }

        return results;
    }""")

    return jobs[:max_jobs] if (jobs and max_jobs) else (jobs or [])


def extract_job_card_metadata(card) -> Dict[str, Any]:
    """Extract summary metadata from a visible job card."""
    job_id = card.evaluate("el => el.getAttribute('data-occludable-job-id') || el.getAttribute('data-job-id') || ''")

    title_link = card.locator("a.job-card-container__link, a.job-card-list__title--link, a[href*='/jobs/view/'], a[href*='/view/']").first
    title = ""
    href = ""
    if title_link.count() > 0:
        raw_title = title_link.inner_text().strip()
        title = raw_title.split("\n")[0].strip()
        href = title_link.get_attribute("href") or ""
        if href.startswith("/"):
            href = LINKEDIN_BASE + href
        elif href and not href.startswith("http"):
            href = f"{LINKEDIN_BASE}/{href}"

    company_el = card.locator(".artdeco-entity-lockup__subtitle, .job-card-container__company-name, [class*='company-name']").first
    company = ""
    if company_el.count() > 0:
        company = company_el.inner_text().strip().split("\n")[0].strip()

    location_el = card.locator(".artdeco-entity-lockup__caption, .job-card-container__metadata-item, [class*='metadata-item']").first
    location = ""
    if location_el.count() > 0:
        location = location_el.inner_text().strip().split("\n")[0].strip()

    if not job_id and "/view/" in href:
        m = re.search(r"/view/(\d+)", href)
        if m:
            job_id = m.group(1)

    clean_url = f"{LINKEDIN_BASE}/jobs/view/{job_id}/" if job_id else (href.split("?")[0] if href else "")

    return {
        "job_id": job_id,
        "title": title,
        "company": company or "Unknown Company",
        "location": location,
        "url": clean_url,
    }


def scroll_job_list(page: Page, cycles: int = 8):
    """Scroll the job list container to load occluded job cards."""
    for c in range(cycles):
        print(f"  [Cycle {c+1}/{cycles}] Scrolling job listings container...")
        page.evaluate("""() => {
            const el = document.querySelector('div[data-testid="lazy-column"]') ||
                       document.querySelector('.scaffold-layout__list-container') ||
                       document.querySelector('.jobs-search-results-list');
            if (el) el.scrollTop += 500;
            else window.scrollBy(0, 500);
        }""")
        page.wait_for_timeout(800)


def scrape_linkedin_jobs(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    max_jobs: Optional[int] = None,
    cycles: Optional[int] = None,
    headless: Optional[bool] = None,
    auto_apply: bool = False,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """Execute LinkedIn Easy Apply discovery and persistence."""
    q = (query or get_setting("search_query") or "Full Stack Developer").strip()
    loc = (location or get_setting("search_location") or "India").strip()
    tf = (time_filter or "24h").strip()
    limit = max_jobs or 50
    cycle_count = cycles or 8

    search_url = build_easy_apply_search_url(q, loc, tf)

    print("=" * 66)
    print("  LinkedIn Job Portal — Easy Apply Discovery Crawler")
    print("=" * 66)
    print(f"  Keywords:    {q}")
    print(f"  Location:    {loc}")
    print(f"  Filter:      {tf}")
    print(f"  Max Jobs:    {limit}")
    print(f"  Search URL:  {search_url}")
    print("=" * 66)

    discovered_count = 0
    auto_dismissed_count = 0

    with sync_playwright() as playwright:
        hl = is_headless() if headless is None else bool(headless)
        context = launch_browser_context(playwright, headless=hl)
        page = context.pages[0] if context.pages else context.new_page()

        page.goto(search_url, wait_until="domcontentloaded", timeout=45000)
        page.wait_for_timeout(3000)

        if page.locator("form.login__form, input[name='session_key']").count() > 0:
            print("❌ Error: Not logged in to LinkedIn.")
            context.close()
            return {"error": "Not logged in to LinkedIn"}

        ensure_search_location(page, loc)
        wait_for_job_cards_loaded(page, timeout_ms=15000)

        collected_jobs_map = {}
        for c in extract_all_search_job_cards(page, max_jobs=limit):
            collected_jobs_map[c["job_id"]] = c

        page_num = 0
        no_new_cycles = 0
        cycle_idx = 0

        while cycle_idx < cycle_count and len(collected_jobs_map) < limit:
            cycle_idx += 1
            page.evaluate("""() => {
                const el = document.querySelector('div[data-testid="lazy-column"]') ||
                           document.querySelector('.scaffold-layout__list-container') ||
                           document.querySelector('.jobs-search-results-list');
                if (el) el.scrollTop += 600;
                else window.scrollBy(0, 600);
            }""")
            page.wait_for_timeout(800)

            prev_count = len(collected_jobs_map)
            for c in extract_all_search_job_cards(page, max_jobs=limit):
                collected_jobs_map[c["job_id"]] = c

            if len(collected_jobs_map) >= limit:
                break

            if len(collected_jobs_map) == prev_count:
                no_new_cycles += 1
                if no_new_cycles >= 2:
                    page_num += 1
                    start_offset = page_num * 25
                    next_url = f"{search_url}&start={start_offset}"
                    try:
                        page.goto(next_url, wait_until="domcontentloaded", timeout=30000)
                        page.wait_for_timeout(2000)
                        wait_for_job_cards_loaded(page, timeout_ms=8000)
                        for c in extract_all_search_job_cards(page, max_jobs=limit):
                            collected_jobs_map[c["job_id"]] = c
                        no_new_cycles = 0
                    except Exception:
                        break
            else:
                no_new_cycles = 0

        extracted_jobs = list(collected_jobs_map.values())[:limit]
        print(f"  ✓ Found {len(extracted_jobs)} job cards.")

        dismissed_titles = get_dismissed_role_titles()

        for idx, job in enumerate(extracted_jobs, start=1):
            title = job["title"]
            company = job["company"]
            j_loc = job["location"] or loc
            job_url = job["url"]
            job_id = job.get("job_id") or hashlib.sha256(job_url.encode()).hexdigest()[:12]

            is_prev_dismissed, dismiss_reason = check_title_previously_dismissed(title, dismissed_titles)
            if is_prev_dismissed:
                post_id = f"easy_apply_{job_id}"
                post_record = {
                    "id": post_id,
                    "post_url": job_url,
                    "author_name": company,
                    "author_headline": title,
                    "location": j_loc,
                    "full_text": f"Role: {title}\nCompany: {company}\nLocation: {j_loc}\nDirect Application Link: {job_url}",
                    "category": "EASY_APPLY",
                    "status": "REJECTED",
                    "rejection_reason": dismiss_reason,
                }
                upsert_post(post_record)
                auto_dismissed_count += 1
                continue

            full_text = f"Role: {title}\nCompany: {company}\nLocation: {j_loc}\nDirect Application Link: {job_url}"
            exp_info = extract_experience(full_text)

            post_id = f"easy_apply_{job_id}"
            post_record = {
                "id": post_id,
                "post_url": job_url,
                "author_name": company,
                "author_headline": title,
                "location": j_loc,
                "full_text": full_text,
                "min_experience": exp_info.get("min_years"),
                "max_experience": exp_info.get("max_years"),
                "raw_experience": exp_info.get("raw_text"),
                "is_fresher": exp_info.get("is_fresher", False),
                "category": "EASY_APPLY",
                "status": "DISCOVERED",
            }
            upsert_post(post_record)
            discovered_count += 1

            if progress_callback:
                progress_callback({
                    "total_scanned": idx,
                    "discovered": discovered_count,
                    "auto_dismissed": auto_dismissed_count,
                })

        context.close()

    crawl_stats = {
        "total_crawled": len(extracted_jobs),
        "newly_added": discovered_count,
        "auto_dismissed": auto_dismissed_count,
    }
    print(f"__CRAWL_STATS__: {json.dumps(crawl_stats)}")

    return {
        "total_scanned": len(extracted_jobs),
        "discovered": discovered_count,
        "auto_dismissed": auto_dismissed_count,
        "crawl_stats": crawl_stats,
    }


def main():
    parser = argparse.ArgumentParser(description="LinkedIn Easy Apply Job Crawler & Collector")
    parser.add_argument("--query", "-q", default=None, help="Job title or keywords")
    parser.add_argument("--location", "-l", default=None, help="Target location")
    parser.add_argument("--time-filter", "-t", default=None, help="Time filter: 24h, week, month, all")
    parser.add_argument("--max-jobs", "-m", type=int, default=None, help="Max jobs to process")
    parser.add_argument("--cycles", "-c", type=int, default=None, help="Scroll discovery cycles")
    args = parser.parse_args()

    scrape_linkedin_jobs(
        query=args.query,
        location=args.location,
        time_filter=args.time_filter,
        max_jobs=args.max_jobs,
        cycles=args.cycles,
    )


if __name__ == "__main__":
    main()


__all__ = [
    "COMMON_GEO_IDS",
    "build_easy_apply_search_url",
    "ensure_search_location",
    "wait_for_job_cards_loaded",
    "extract_all_search_job_cards",
    "extract_job_card_metadata",
    "scroll_job_list",
    "scrape_linkedin_jobs",
    "main",
]
