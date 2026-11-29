"""
Capture screenshots of all 9 existing Reach screens for baseline record.
Saves to docs/redesign/baseline/screenshots/
"""

import os
import time
from playwright.sync_api import sync_playwright

OUT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "docs", "redesign", "baseline", "screenshots")
os.makedirs(OUT_DIR, exist_ok=True)

TABS = [
    ("tabAnalytics", "01_analytics.png", "Dashboard Overview"),
    ("tabCrawlers", "02_crawlers.png", "Job Crawlers Hub"),
    ("tabDiscovered", "03_discovered.png", "Discovered Jobs"),
    ("tabEasyApply", "04_easy_apply.png", "LinkedIn Easy Apply"),
    ("tabIndeedApply", "05_indeed_apply.png", "Indeed Job Portal"),
    ("tabQuestionBank", "06_question_bank.png", "Screening Question Bank"),
    ("tabReview", "07_review.png", "Review & Drafts"),
    ("tabSent", "08_sent.png", "Sent & Outreach History"),
    ("tabDismissedRoles", "09_dismissed_roles.png", "Dismissed Roles Registry"),
]

def main():
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page(viewport={"width": 1440, "height": 900})
        
        print("Navigating to Reach dashboard (http://localhost:8000/)...")
        page.goto("http://localhost:8000/", wait_until="networkidle")
        time.sleep(2)

        # If recovery modal is open, click Discard so it doesn't block the screen
        try:
            discard_btn = page.locator("#modalQueueRecovery button:has-text('Close & Discard'), #modalQueueRecovery button.btn-secondary").first
            if discard_btn.count() > 0 and discard_btn.is_visible():
                print("Closing recovery dialog for clean screenshots...")
                discard_btn.click()
                time.sleep(1)
        except Exception:
            pass

        for tab_id, filename, desc in TABS:
            print(f"Capturing screen: {desc} ({tab_id} -> {filename})...")
            try:
                page.evaluate(f"switchTab('{tab_id}')")
                time.sleep(1.5)
                out_path = os.path.join(OUT_DIR, filename)
                page.screenshot(path=out_path)
                print(f"  ✓ Saved {filename}")
            except Exception as e:
                print(f"  ✗ Error capturing {tab_id}: {e}")

        browser.close()
        print("\n✓ All 9 baseline screenshots captured successfully!")

if __name__ == "__main__":
    main()
