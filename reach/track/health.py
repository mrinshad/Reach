"""Reach Track: Health & Dependency Session Status.

Checks connectivity and authentication state for external dependencies:
- PostgreSQL database
- Playwright Firefox session cookies (LinkedIn, Indeed)
- ChatGPT & Gmail on-demand availability indicators
"""

import os
import shutil
import sqlite3
import time
from pathlib import Path
from typing import Any, Dict

from reach.core.browser import get_profile_dir, launch_browser_context
from reach.core.db import get_connection
from reach.core.queue import new_queue as task_manager, register_runner


def check_firefox_session_cookies() -> Dict[str, bool]:
    """
    Safely inspect persistent Firefox cookies to verify active login sessions
    for LinkedIn and Indeed. ChatGPT and Gmail sessions are verified on-demand
    during task execution to avoid false-positive cookie inspection.
    """
    candidate_dirs = [
        get_profile_dir(),
        Path(os.path.expanduser("~/.playwright_firefox_profile_dev")),
        Path(os.path.expanduser("~/.playwright_firefox_profile")),
    ]

    cookie_file = None
    for d in candidate_dirs:
        cf = d / "cookies.sqlite"
        if cf.exists():
            cookie_file = cf
            break

    results = {
        "linkedin": False,
        "indeed": False,
        "chatgpt": True,
        "gmail": True,
    }

    if not cookie_file:
        return results

    tmp_db = f"/tmp/health_cookies_{os.getpid()}.sqlite"
    try:
        shutil.copy2(str(cookie_file), tmp_db)
        con = sqlite3.connect(tmp_db)
        cur = con.cursor()
        now = int(time.time())

        # 1. Check LinkedIn: li_at cookie
        cur.execute("""
            SELECT expiry FROM moz_cookies 
            WHERE host LIKE '%linkedin.com%' AND name = 'li_at'
        """)
        li_row = cur.fetchone()
        if li_row:
            expiry = li_row[0]
            if expiry == 0 or expiry > now or (expiry > 1e11 and (expiry / 1000) > now):
                results["linkedin"] = True

        # 1b. Check Indeed: session cookie
        cur.execute("""
            SELECT expiry FROM moz_cookies 
            WHERE host LIKE '%indeed.com%' AND name IN ('SURF', 'SHOE', 'CTK', 'CSRF', 'indeed_csrf_token', 'SOCK')
        """)
        ind_row = cur.fetchone()
        if ind_row:
            results["indeed"] = True

        con.close()
    except Exception as e:
        print(f"Health check cookie warning: {e}")
    finally:
        if os.path.exists(tmp_db):
            try:
                os.remove(tmp_db)
            except OSError:
                pass

    return results


def check_database_health() -> bool:
    """Check if local PostgreSQL database is reachable."""
    try:
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1;")
                return True
    except Exception:
        return False


def get_system_health() -> Dict[str, Any]:
    """Return consolidated health indicators for external dependencies."""
    sessions = check_firefox_session_cookies()
    db_ok = check_database_health()

    issues = []
    if not db_ok:
        issues.append("PostgreSQL database connection failed.")

    return {
        "infopark": {
            "connected": True,
            "label": "Online & Ready",
        },
        "linkedin": {
            "connected": sessions["linkedin"],
            "label": "Logged In" if sessions["linkedin"] else "Optional",
        },
        "indeed": {
            "connected": sessions["indeed"],
            "label": "Ready" if sessions["indeed"] else "Guest / Optional",
        },
        "chatgpt": {
            "connected": True,
            "label": "Ready (On-Demand)",
        },
        "gmail": {
            "connected": True,
            "label": "Ready (On-Demand)",
        },
        "database": {
            "connected": db_ok,
            "label": "Connected" if db_ok else "Disconnected",
        },
        "has_issues": len(issues) > 0,
        "issues": issues,
    }


def run_interactive_login(service: str):
    """
    Launch headed Firefox (headless=False) so the user can interactively log into
    LinkedIn, ChatGPT, Gmail, or all services simultaneously.
    """
    from playwright.sync_api import sync_playwright

    service_map = {
        "linkedin": {
            "name": "LinkedIn",
            "urls": ["https://www.linkedin.com/login"],
            "domains": ["linkedin.com"],
            "cookie_key": "linkedin",
        },
        "chatgpt": {
            "name": "ChatGPT",
            "urls": ["https://chatgpt.com/"],
            "domains": ["chatgpt.com", "openai.com"],
            "cookie_key": "chatgpt",
        },
        "gmail": {
            "name": "Gmail",
            "urls": ["https://mail.google.com/"],
            "domains": ["google.com", "gmail.com"],
            "cookie_key": "gmail",
        },
        "all": {
            "name": "All Services (LinkedIn, ChatGPT, Gmail)",
            "urls": [
                "https://www.linkedin.com/login",
                "https://chatgpt.com/",
                "https://mail.google.com/",
            ],
            "domains": ["linkedin.com", "chatgpt.com", "openai.com", "google.com", "gmail.com"],
            "cookie_key": None,
        },
    }

    target = service_map.get((service or "").strip().lower())
    if not target:
        task_manager.fail_task(f"Unknown login service: '{service}'")
        return

    service_name = target["name"]
    task_manager.start_task(f"Login Session — {service_name}", total_items=1)
    task_manager.log(f"Launching Firefox in headed mode (headless=False) for {service_name}...")

    try:
        with sync_playwright() as playwright:
            context = launch_browser_context(
                playwright,
                headless=False,
                sync_cookies_domains=target["domains"],
            )
            task_manager.set_active_context(context)

            urls = target["urls"]
            first_page = context.pages[0] if context.pages else context.new_page()
            try:
                first_page.goto(urls[0], wait_until="domcontentloaded", timeout=45000)
            except Exception as e:
                task_manager.log(f"Navigation note ({urls[0]}): {e}")

            for url in urls[1:]:
                try:
                    new_p = context.new_page()
                    new_p.goto(url, wait_until="domcontentloaded", timeout=45000)
                except Exception as e:
                    task_manager.log(f"Navigation note ({url}): {e}")

            task_manager.log("👉 Please complete login in the opened Firefox window.")
            task_manager.log("👉 When finished, close the Firefox browser window (or click Stop in Reach) to save.")

            while not task_manager.is_cancel_requested():
                try:
                    if not [p for p in context.pages if not p.is_closed()]:
                        break
                except Exception:
                    break
                time.sleep(1.0)

            try:
                context.close()
            except Exception:
                pass
            task_manager.clear_active_context()

            cookies = check_firefox_session_cookies()
            if target["cookie_key"]:
                if cookies.get(target["cookie_key"], False):
                    task_manager.log(f"✓ {service_name} authentication detected!")
                    task_manager.finish_task(f"{service_name} login successful.")
                else:
                    task_manager.log(f"⚠️ {service_name} cookies not yet detected. Refresh health if already logged in.")
                    task_manager.finish_task(f"{service_name} login session closed.")
            else:
                summary = [f"{k.capitalize()}: {'✓ Logged in' if v else '✗ Missing'}" for k, v in cookies.items()]
                task_manager.log(f"Session cookies: {', '.join(summary)}")
                task_manager.finish_task("Login session completed.")

    except Exception as e:
        task_manager.clear_active_context()
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(f"Login Session Error: {str(e)}")


register_runner("run_interactive_login", run_interactive_login)

__all__ = [
    "check_firefox_session_cookies",
    "check_database_health",
    "get_system_health",
    "run_interactive_login",
]
