"""Reach Sources: Infopark Kochi Jobs Crawler.

Scrapes job opportunities from https://infopark.in/companies-job:
1. Paginates through listings table (Date of Posting, Job Title, Company, Deadline, Details URL).
2. Checks against database to skip already added jobs in O(1).
3. Navigates to each job's details page to extract:
   - Full Job Description (clean text)
   - Direct company/recruiter contact email(s)
   - Experience requirements (via extract_experience)
   - Application deadline and company profile
4. Persists into PostgreSQL (posts table) with stage and category.
"""

import html
import json
import os
import re
import ssl
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime
from typing import Any, Callable, Dict, List, Optional, Set, Tuple

from reach.core.db import get_connection, set_stage
from reach.core.text import canonicalize_url, extract_emails, extract_phone_numbers
from reach.screening.dismissed import check_title_previously_dismissed, get_dismissed_role_titles
from reach.screening.experience import extract_experience
from reach.core.db import run_migrations as init_db
from reach.sources.store import get_existing_post_identifiers, upsert_post

INFOPARK_JOBS_URL = "https://infopark.in/companies-job"
USER_AGENT = "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"

SSL_CONTEXT = ssl.create_default_context()
SSL_CONTEXT.check_hostname = False
SSL_CONTEXT.verify_mode = ssl.CERT_NONE


def fetch_html(url: str, timeout: int = 15) -> str:
    """Fetch URL content with standard user-agent and SSL handling."""
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, context=SSL_CONTEXT, timeout=timeout) as resp:
        return resp.read().decode("utf-8", errors="ignore")


def clean_html_to_text(raw_html: str) -> str:
    """Convert raw HTML block into clean formatted plain text."""
    if not raw_html:
        return ""
    text = html.unescape(raw_html)
    text = re.sub(r"<br\s*/?>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"</?(?:p|div|h\d|li|tr)[^>]*>", "\n", text, flags=re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    lines = [line.strip() for line in text.split("\n")]
    cleaned = "\n".join(line for line in lines if line)
    return cleaned.strip()


def parse_job_detail_page(detail_url: str) -> Dict[str, Any]:
    """
    Fetch and parse the Infopark job detail page.
    Extracts JD, company email, company profile link, and deadline.
    """
    detail_html = fetch_html(detail_url)

    # 1. Company Contact Email
    carer_box_match = re.search(r'<div class="carer-box">(.*?)<div class="comp-job-deatiil">', detail_html, re.DOTALL)
    company_email = ""
    if carer_box_match:
        carer_emails = extract_emails(carer_box_match.group(1))
        if carer_emails:
            company_email = carer_emails[0]

    contact_box_match = re.search(r'<div class="contact">(.*?)</div>', detail_html, re.DOTALL)
    contact_email = ""
    if contact_box_match:
        contact_emails = extract_emails(contact_box_match.group(1))
        if contact_emails:
            contact_email = contact_emails[0]

    all_page_emails = extract_emails(detail_html)
    emails = []
    if company_email:
        emails.append(company_email)
    if contact_email and contact_email not in emails:
        emails.append(contact_email)
    for em in all_page_emails:
        if em not in emails:
            emails.append(em)

    # 2. Company Profile link
    company_profile = ""
    profile_match = re.search(r'<a\s+href="([^"]+/companies/profile/[^"]+)"', detail_html)
    if profile_match:
        company_profile = profile_match.group(1)

    # 3. Full Job Description
    jd_raw = ""
    detail_box_match = re.search(r'<div class="deatil-box">(.*?)</div>\s*</div>', detail_html, re.DOTALL)
    if detail_box_match:
        jd_raw = detail_box_match.group(1)
    else:
        comp_match = re.search(r'<div class="comp-job-deatiil">(.*?)</div>\s*</div>\s*</div>', detail_html, re.DOTALL)
        if comp_match:
            jd_raw = comp_match.group(1)

    jd_clean = clean_html_to_text(jd_raw)

    return {
        "full_text": jd_clean,
        "contact_emails": emails,
        "company_profile": company_profile,
    }


def parse_job_listings_page(page_html: str) -> List[Dict[str, str]]:
    """
    Parse the table rows on an Infopark listing page.
    Returns list of dicts: {post_date, job_title, company_name, last_date, detail_url}
    """
    jobs = []
    row_pattern = re.compile(
        r'<tr>\s*<td class="head">([^<]+)</td>\s*<td class="head">([^<]+)</td>\s*<td class="date">([^<]+)</td>\s*<td>([^<]*)</td>\s*<td class="btn-sec">\s*<a href="([^"]+)"',
        re.DOTALL,
    )

    matches = row_pattern.findall(page_html)
    for post_date, job_title, company_name, last_date, detail_url in matches:
        jobs.append({
            "post_date": post_date.strip(),
            "job_title": html.unescape(job_title.strip()),
            "company_name": html.unescape(company_name.strip()),
            "last_date": last_date.strip(),
            "detail_url": detail_url.strip(),
        })

    return jobs


def scrape_infopark_jobs(
    target_date: Optional[str] = None,
    max_pages: int = 15,
    stop_on_older_date: bool = True,
    progress_callback: Optional[Callable[[Dict[str, Any]], None]] = None,
) -> Dict[str, Any]:
    """
    Main scraping function for Infopark jobs.
    - target_date: 'DD-MM-YYYY' (e.g. '18-09-2026'). If None, defaults to today.
    - max_pages: Maximum number of pagination pages to scan.
    - stop_on_older_date: Stop paginating once encountering dates older than target_date.
    """
    if target_date is None:
        target_date = datetime.now().strftime("%d-%m-%Y")

    print("=" * 68)
    print("  Infopark Jobs Search — Sourcing Today's Opportunities")
    print("=" * 68)
    print(f"  Source URL:       {INFOPARK_JOBS_URL}")
    print(f"  Target Date:      {target_date} (Today's postings)")
    print(f"  Max Pages:        {max_pages}")
    print("=" * 68)
    print()

    init_db()

    existing_identifiers = get_existing_post_identifiers()
    print(f"  [DB Deduplication] Preloaded {len(existing_identifiers)} existing post signatures/URLs from database.")

    dismissed_titles = get_dismissed_role_titles()
    print(f"  [Auto-Dismiss] Preloaded {len(dismissed_titles)} previously dismissed role titles.")

    total_scanned = 0
    added_email_outreach = 0
    added_draft_portal = 0
    skipped_existing = 0
    skipped_other_date = 0
    skipped_dismissed = 0

    new_jobs = []

    for page_num in range(1, max_pages + 1):
        page_url = f"{INFOPARK_JOBS_URL}?page={page_num}"
        print(f"\n[Page {page_num}/{max_pages}] Fetching: {page_url}...")

        try:
            html_content = fetch_html(page_url)
        except Exception as err:
            print(f"  ✗ Failed to fetch page {page_num}: {err}")
            break

        listings = parse_job_listings_page(html_content)
        if not listings:
            print("  No more job rows found on this page. Reached end of listings.")
            break

        print(f"  Found {len(listings)} job opportunities on page {page_num}.")

        consecutive_older = 0
        should_stop = False

        for job in listings:
            total_scanned += 1
            post_date = job["post_date"]
            title = job["job_title"]
            company = job["company_name"]
            detail_url = job["detail_url"]
            last_date = job["last_date"]

            if target_date and post_date != target_date:
                consecutive_older += 1
                skipped_other_date += 1
                if stop_on_older_date and consecutive_older >= 3:
                    print(f"  -> Encountered postings from earlier date ({post_date}); completed today's jobs.")
                    should_stop = True
                    break
                continue
            else:
                consecutive_older = 0

            canon_u, _, _ = canonicalize_url(detail_url)
            clean_url = canon_u or detail_url.split("?")[0].rstrip("/")
            sig = f"{company.strip().lower()}:{title.strip().lower()}"
            if (clean_url in existing_identifiers) or (detail_url in existing_identifiers) or (sig in existing_identifiers):
                skipped_existing += 1
                print(f"  ⏩ [Skipped - Already Added] {company} | {title}")
                continue

            is_prev_dismissed, dismiss_reason = check_title_previously_dismissed(title, dismissed_titles)
            if is_prev_dismissed:
                headline = f"{title} • Deadline: {last_date}" if last_date else title
                post_record = {
                    "author_name": company,
                    "author_headline": headline,
                    "author_profile": "",
                    "post_date": post_date,
                    "post_url": detail_url,
                    "full_text": f"Role: {title}\nCompany: {company}\nApplication Deadline: {last_date}\nJob URL: {detail_url}",
                    "detected_emails": [],
                    "detected_links": [detail_url],
                    "category": "DRAFT_PORTAL",
                    "status": "REJECTED",
                    "rejection_reason": dismiss_reason,
                    "is_dismissed": True,
                    "location": "Kochi",
                }
                upsert_post(post_record, skip_if_exists=True)
                existing_identifiers.add(clean_url)
                existing_identifiers.add(detail_url)
                existing_identifiers.add(sig)
                skipped_dismissed += 1
                print(f"  🚫 [Auto-Dismissed] {company} | {title} | ❌ {dismiss_reason}")
                continue

            try:
                details = parse_job_detail_page(detail_url)
                time.sleep(0.15)
            except Exception as d_err:
                print(f"  ✗ Error loading detail page for {title} ({company}): {d_err}")
                continue

            full_jd = details["full_text"]
            emails = details["contact_emails"]
            company_profile = details.get("company_profile") or ""

            if not full_jd:
                full_jd = f"{title} at {company}.\nApplication Deadline: {last_date}."

            exp_info = extract_experience(full_jd)
            exp_label = exp_info["raw_text"] if exp_info["raw_text"] else exp_info["seniority_level"]

            if emails:
                category = "EMAIL_OUTREACH"
                added_email_outreach += 1
                cat_tag = "✓ [EMAIL OUTREACH]"
            else:
                category = "DRAFT_PORTAL"
                added_draft_portal += 1
                cat_tag = "📋 [SAVED AS DRAFT]"

            headline = f"{title}"
            if last_date:
                headline += f" • Deadline: {last_date}"

            contact_phones = extract_phone_numbers(full_jd)

            post_record = {
                "author_name": company,
                "author_headline": headline,
                "author_profile": company_profile,
                "post_date": post_date,
                "post_url": detail_url,
                "full_text": full_jd,
                "detected_emails": emails,
                "contact_phones": contact_phones,
                "detected_links": [detail_url],
                "experience": exp_info,
                "category": category,
                "location": "Kochi",
            }

            try:
                post_id, inserted = upsert_post(post_record, skip_if_exists=True)
                if inserted:
                    existing_identifiers.add(clean_url)
                    existing_identifiers.add(detail_url)
                    existing_identifiers.add(sig)
                    new_jobs.append(post_record)
                    print(f"  {cat_tag} {company} | {title} | Exp: {exp_label} | Emails: {emails}")
                else:
                    skipped_existing += 1
                    print(f"  ⏩ [Skipped - Already In DB] {company} | {title}")
            except Exception as db_err:
                print(f"  (Warning: DB save error: {db_err})")

            if progress_callback:
                progress_callback({
                    "total_scanned": total_scanned,
                    "newly_added": len(new_jobs),
                })

        if should_stop:
            break

    print("\n" + "=" * 68)
    print("  EXTRACTION SUMMARY:")
    print("=" * 68)
    print(f"  Total Opportunities Scanned:      {total_scanned}")
    print(f"  - Direct Email Outreach Added:    {added_email_outreach}")
    print(f"  - Draft / Portal Jobs Added:      {added_draft_portal}")
    print(f"  - Previously Added (Skipped):     {skipped_existing}")
    print(f"  - Other Dates (Skipped):          {skipped_other_date}")
    print("=" * 68)

    crawl_stats = {
        "total_crawled": total_scanned,
        "newly_added": len(new_jobs),
        "new_email_outreach": added_email_outreach,
        "new_draft_portal": added_draft_portal,
        "skipped_already_added": skipped_existing,
        "skipped_other": skipped_other_date,
    }
    print(f"__CRAWL_STATS__: {json.dumps(crawl_stats)}")

    return {
        "total_scanned": total_scanned,
        "new_email_outreach": added_email_outreach,
        "new_draft_portal": added_draft_portal,
        "skipped_existing": skipped_existing,
        "new_jobs_count": len(new_jobs),
    }


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Scrape jobs from Infopark")
    parser.add_argument("--date", type=str, default=None, help="Target date (DD-MM-YYYY), defaults to today")
    parser.add_argument("--max-pages", type=int, default=15, help="Maximum pages to scan (default 15)")
    parser.add_argument("--all-dates", action="store_true", help="Do not stop on older dates")

    args = parser.parse_args()
    scrape_infopark_jobs(
        target_date=args.date if not args.all_dates else None,
        max_pages=args.max_pages,
        stop_on_older_date=not args.all_dates,
    )


if __name__ == "__main__":
    main()


__all__ = [
    "INFOPARK_JOBS_URL",
    "fetch_html",
    "clean_html_to_text",
    "parse_job_detail_page",
    "parse_job_listings_page",
    "scrape_infopark_jobs",
    "main",
]
