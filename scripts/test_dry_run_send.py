"""
Step 0.4 Verification: Test that REACH_DRY_RUN=1 prevents Gmail dispatch
and leaves Gmail's Sent folder completely unchanged.
"""

import os
import sys
import time

# Ensure project root is in sys.path
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, PROJECT_ROOT)

os.environ["REACH_DRY_RUN"] = "1"

from playwright.sync_api import sync_playwright
from src.services.firefox_connector import extract_desktop_cookies
from src.services.gmail_service import (
    navigate_to_gmail,
    populate_email_draft,
    send_email_directly,
    discard_open_compose_dialogs
)

DEV_PROFILE_DIR = os.path.expanduser("~/.playwright_firefox_profile_dev")
ARTIFACTS_DIR = os.path.join(PROJECT_ROOT, "artifacts", "scratch")
os.makedirs(ARTIFACTS_DIR, exist_ok=True)

def main():
    print("Testing REACH_DRY_RUN=1 with Gmail compose & send...")
    with sync_playwright() as p:
        context = p.firefox.launch_persistent_context(
            user_data_dir=DEV_PROFILE_DIR,
            headless=True
        )
        desktop_cookies = extract_desktop_cookies(["google.com", "gmail.com"])
        context.add_cookies(desktop_cookies)

        page = context.new_page()
        
        # 1. Check Sent folder before
        print("Checking Sent folder before dry-run send...")
        page.goto("https://mail.google.com/mail/u/0/#sent", wait_until="domcontentloaded")
        time.sleep(5)
        page.screenshot(path=os.path.join(ARTIFACTS_DIR, "sent_folder_before.png"))
        
        # Get total sent count (e.g. '1-50 of 1,347')
        count_locator_before = page.locator('span.Dj, span.ts').first
        sent_count_text_before = count_locator_before.inner_text().strip() if count_locator_before.count() > 0 else ""
        print(f"Sent folder count before: '{sent_count_text_before}'")

        # 2. Attempt a dry-run send
        print("Composing test email...")
        navigate_to_gmail(page)
        test_recipient = "dryrun-test-reach@example.com"
        test_subject = "Reach Dry Run Verification Test"
        test_body = "This is a dry-run verification test. This email should NEVER be sent."

        discard_open_compose_dialogs(page)
        populate_email_draft(
            page=page,
            recipient=test_recipient,
            subject=test_subject,
            body=test_body,
            attachment_path=None
        )

        print("Executing send_email_directly (should be intercepted by REACH_DRY_RUN)...")
        send_result = send_email_directly(page)
        print(f"send_email_directly returned: {send_result}")

        # 3. Check Sent folder after
        print("Checking Sent folder after dry-run send...")
        page.goto("https://mail.google.com/mail/u/0/#sent", wait_until="domcontentloaded")
        time.sleep(5)
        page.screenshot(path=os.path.join(ARTIFACTS_DIR, "sent_folder_after.png"))

        count_locator_after = page.locator('span.Dj, span.ts').first
        sent_count_text_after = count_locator_after.inner_text().strip() if count_locator_after.count() > 0 else ""
        print(f"Sent folder count after: '{sent_count_text_after}'")

        # Check if test subject appears anywhere in Sent
        has_test_subject = page.locator(f':has-text("{test_subject}")').count() > 0
        context.close()

        if has_test_subject:
            print("❌ FAILURE: Test email was found in Sent folder! Dry run failed.")
            sys.exit(1)
        elif sent_count_text_before and sent_count_text_after and sent_count_text_before != sent_count_text_after:
            print(f"❌ FAILURE: Sent folder count changed from '{sent_count_text_before}' to '{sent_count_text_after}'!")
            sys.exit(1)
        else:
            print(f"✓ SUCCESS: Sent folder count unchanged ({sent_count_text_before}). Test email not sent. Dry-run intercept verified!")
            sys.exit(0)

if __name__ == "__main__":
    main()
