"""
Step 0.3: Visual login verification script.
Launches headed Firefox with dev profile ~/.playwright_firefox_profile_dev
Opens LinkedIn, Gmail, and ChatGPT.
Saves verification screenshots and keeps browser window open for user visual confirmation.
"""

import os
import time
from playwright.sync_api import sync_playwright

DEV_PROFILE_DIR = os.path.expanduser("~/.playwright_firefox_profile_dev")
ARTIFACTS_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "artifacts", "scratch")
os.makedirs(ARTIFACTS_DIR, exist_ok=True)

def main():
    print(f"Launching headed Firefox with dev profile: {DEV_PROFILE_DIR}")
    with sync_playwright() as p:
        context = p.firefox.launch_persistent_context(
            user_data_dir=DEV_PROFILE_DIR,
            headless=False,
            viewport={"width": 1280, "height": 800},
            args=["--no-remote"]
        )
        
        # Page 1: LinkedIn
        print("Opening LinkedIn feed...")
        page1 = context.new_page()
        try:
            page1.goto("https://www.linkedin.com/feed/", timeout=30000, wait_until="domcontentloaded")
            time.sleep(3)
            page1.screenshot(path=os.path.join(ARTIFACTS_DIR, "login_check_linkedin.png"))
            print("✓ LinkedIn screenshot saved")
        except Exception as e:
            print(f"LinkedIn load error: {e}")

        # Page 2: Gmail
        print("Opening Gmail...")
        page2 = context.new_page()
        try:
            page2.goto("https://mail.google.com/", timeout=30000, wait_until="domcontentloaded")
            time.sleep(3)
            page2.screenshot(path=os.path.join(ARTIFACTS_DIR, "login_check_gmail.png"))
            print("✓ Gmail screenshot saved")
        except Exception as e:
            print(f"Gmail load error: {e}")

        # Page 3: ChatGPT
        print("Opening ChatGPT...")
        page3 = context.new_page()
        try:
            page3.goto("https://chatgpt.com/", timeout=30000, wait_until="domcontentloaded")
            time.sleep(3)
            page3.screenshot(path=os.path.join(ARTIFACTS_DIR, "login_check_chatgpt.png"))
            print("✓ ChatGPT screenshot saved")
        except Exception as e:
            print(f"ChatGPT load error: {e}")

        print("\nAll 3 tabs opened in headed Firefox on your screen.")
        print("Holding browser open for 120 seconds for your visual inspection...")
        time.sleep(120)
        context.close()
        print("Browser context closed.")

if __name__ == "__main__":
    main()
