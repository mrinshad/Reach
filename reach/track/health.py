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

from reach.core.browser import get_profile_dir
from reach.core.db import get_connection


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


__all__ = [
    "check_firefox_session_cookies",
    "check_database_health",
    "get_system_health",
]
