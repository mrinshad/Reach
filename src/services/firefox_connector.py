"""
Firefox connector module using Playwright's persistent context.

This module provides a clean interface to launch Firefox with a persistent user
data directory so cookies, local storage, and login sessions (ChatGPT, LinkedIn)
are preserved across runs without handling credentials in code.
"""

import os
import glob
import time
import shutil
import sqlite3
import signal
import tempfile
import threading
import subprocess
from typing import Optional, List, Dict, Any
from playwright.sync_api import Playwright, BrowserContext, Page

DEFAULT_PROFILE_DIR = os.path.expanduser("~/.playwright_firefox_profile")
DESKTOP_FIREFOX_PROFILES_DIR = os.path.expanduser("~/Library/Application Support/Firefox/Profiles")


def get_default_firefox_profile_dir() -> str:
    """Return the default path to the persistent Firefox profile directory."""
    os.makedirs(DEFAULT_PROFILE_DIR, exist_ok=True)
    return DEFAULT_PROFILE_DIR


def get_lane_profile_dir(lane: Optional[str] = None) -> str:
    """Return dedicated persistent profile directory based on execution lane."""
    if not lane or lane == "linkedin":
        return get_default_firefox_profile_dir()
    lane_dir = os.path.expanduser(f"~/.playwright_firefox_profile_{lane}")
    os.makedirs(lane_dir, exist_ok=True)
    # Seed credentials/cookies from primary profile if lane profile is empty
    src_cookies = os.path.join(get_default_firefox_profile_dir(), "cookies.sqlite")
    dst_cookies = os.path.join(lane_dir, "cookies.sqlite")
    if os.path.exists(src_cookies) and not os.path.exists(dst_cookies):
        try:
            for fname in ["cookies.sqlite", "key4.db", "logins.db", "cert9.db"]:
                s = os.path.join(get_default_firefox_profile_dir(), fname)
                d = os.path.join(lane_dir, fname)
                if os.path.exists(s) and not os.path.exists(d):
                    shutil.copy2(s, d)
        except Exception:
            pass
    return lane_dir


def is_profile_in_use(profile_dir: str) -> bool:
    """Check if any active process is currently running with this profile directory."""
    current_pid = os.getpid()
    parent_pid = os.getppid()
    try:
        res = subprocess.run(
            ["pgrep", "-f", profile_dir],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0 and res.stdout:
            pids = [int(p) for p in res.stdout.strip().split() if p.isdigit()]
            stale_pids = [p for p in pids if p != current_pid and p != parent_pid]
            return len(stale_pids) > 0
    except Exception:
        pass
    return False


def create_cloned_profile_dir(source_profile_dir: str) -> str:
    """Create an isolated temporary profile directory with copied cookies and credentials."""
    tmp_dir = tempfile.mkdtemp(prefix="ff_parallel_profile_")
    for fname in ["cookies.sqlite", "key4.db", "logins.db", "cert9.db"]:
        src_path = os.path.join(source_profile_dir, fname)
        if os.path.exists(src_path):
            try:
                shutil.copy2(src_path, os.path.join(tmp_dir, fname))
            except Exception:
                pass
    return tmp_dir


def find_desktop_firefox_profile() -> Optional[str]:
    """Locate the user's primary desktop Firefox profile directory."""
    if not os.path.exists(DESKTOP_FIREFOX_PROFILES_DIR):
        return None

    # Check for release profiles first
    candidates = glob.glob(os.path.join(DESKTOP_FIREFOX_PROFILES_DIR, "*.default-release*"))
    if not candidates:
        candidates = glob.glob(os.path.join(DESKTOP_FIREFOX_PROFILES_DIR, "*.default*"))

    # Return the most recently modified profile that contains cookies.sqlite
    valid = [p for p in candidates if os.path.exists(os.path.join(p, "cookies.sqlite"))]
    if valid:
        valid.sort(key=lambda p: os.path.getmtime(os.path.join(p, "cookies.sqlite")), reverse=True)
        return valid[0]

    return None


def extract_desktop_cookies(domains: List[str]) -> List[Dict[str, Any]]:
    """
    Safely extract cookies for specified domains from the desktop Firefox profile.
    Uses a temporary copy to avoid database locks.
    """
    profile_path = find_desktop_firefox_profile()
    if not profile_path:
        return []

    src_db = os.path.join(profile_path, "cookies.sqlite")
    if not os.path.exists(src_db):
        return []

    tmp_db = f"/tmp/moz_cookies_sync_{os.getpid()}.sqlite"
    try:
        shutil.copy2(src_db, tmp_db)
        con = sqlite3.connect(tmp_db)
        cur = con.cursor()

        where_clauses = " OR ".join(["host LIKE ?" for _ in domains])
        params = [f"%{d}%" for d in domains]
        query = f"""
            SELECT name, value, host, path, expiry, isSecure, isHttpOnly, sameSite
            FROM moz_cookies
            WHERE {where_clauses}
        """
        cur.execute(query, params)

        cookies = []
        now = int(time.time())
        for row in cur.fetchall():
            name, value, host, path, expiry, is_secure, is_httponly, same_site = row

            # Convert millisecond expiry to seconds
            if expiry and expiry > 1e11:
                expiry_sec = int(expiry / 1000)
            elif expiry and expiry > 0:
                expiry_sec = int(expiry)
            else:
                expiry_sec = -1

            if expiry_sec != -1 and expiry_sec < now:
                continue

            same_site_str = "None"
            if same_site == 1:
                same_site_str = "Lax"
            elif same_site == 2:
                same_site_str = "Strict"

            cookies.append({
                "name": name,
                "value": value,
                "domain": host,
                "path": path,
                "secure": bool(is_secure),
                "httpOnly": bool(is_httponly),
                "sameSite": same_site_str,
                "expires": expiry_sec,
            })

        con.close()
        return cookies
    except Exception as e:
        print(f"Warning: Could not read desktop Firefox cookies: {e}")
        return []
    finally:
        if os.path.exists(tmp_db):
            try:
                os.remove(tmp_db)
            except OSError:
                pass


def cleanup_stale_profile_locks(profile_dir: str, force: bool = False):
    """
    Safely terminate any lingering or orphaned Firefox processes bound to profile_dir
    and remove stale lock files so persistent context launches cleanly.
    """
    current_pid = os.getpid()
    parent_pid = os.getppid()

    # 1. Terminate lingering processes using this profile
    try:
        res = subprocess.run(
            ["pgrep", "-f", profile_dir],
            capture_output=True,
            text=True,
            timeout=3,
        )
        if res.returncode == 0 and res.stdout:
            pids = [int(p) for p in res.stdout.strip().split() if p.isdigit()]
            stale_pids = [p for p in pids if p != current_pid and p != parent_pid]
            if stale_pids:
                print(f"Cleaning up {len(stale_pids)} lingering Firefox process(es) for profile: {stale_pids}")
                for pid in stale_pids:
                    try:
                        os.kill(pid, signal.SIGKILL if force else signal.SIGTERM)
                    except OSError:
                        pass

                # Allow processes up to 1 second to release lock and exit
                time.sleep(1.0)

                # Check and force kill any remaining
                for pid in stale_pids:
                    try:
                        os.kill(pid, 0)
                        os.kill(pid, signal.SIGKILL)
                    except OSError:
                        pass
                time.sleep(0.3)
    except Exception as e:
        print(f"Note: Error during process cleanup for profile: {e}")

    # 2. Remove stale lock files
    for lock_name in [".parentlock", "parent.lock", "lock"]:
        lock_path = os.path.join(profile_dir, lock_name)
        if os.path.exists(lock_path) or os.path.islink(lock_path):
            try:
                os.remove(lock_path)
            except OSError:
                pass


def get_desktop_firefox_user_agent() -> str:
    """Retrieve or construct the matching User-Agent string for desktop Firefox."""
    profile_path = find_desktop_firefox_profile()
    version = "157.0"
    if profile_path:
        compat_file = os.path.join(profile_path, "compatibility.ini")
        if os.path.exists(compat_file):
            try:
                with open(compat_file, "r", encoding="utf-8") as f:
                    for line in f:
                        if line.startswith("LastVersion="):
                            raw_ver = line.split("=")[1].strip().split("_")[0]
                            if raw_ver:
                                version = raw_ver
                            break
            except Exception:
                pass
    return f"Mozilla/5.0 (Macintosh; Intel Mac OS X 10.15; rv:{version}) Gecko/20100101 Firefox/{version}"


def get_headless_mode() -> bool:
    """Return whether headless mode is enabled in user configuration."""
    try:
        from src.config import is_headless
        return is_headless()
    except Exception:
        return False


def launch_firefox_context(
    playwright: Playwright,
    profile_dir: Optional[str] = None,
    headless: Optional[bool] = None,
    sync_cookies_domains: Optional[List[str]] = None,
) -> BrowserContext:
    """
    Launch a persistent Firefox browser context.

    All session cookies, local storage, and credentials entered manually
    by the user remain saved in profile_dir.

    Args:
        playwright: Active Playwright instance.
        profile_dir: Path to Firefox persistent profile directory.
        headless: Whether to run in headless mode (defaults to user configuration).
        sync_cookies_domains: Optional list of domains (e.g. ['chatgpt.com', 'openai.com'])
                              to import cookies from desktop Firefox if available.

    Returns:
        BrowserContext instance.
    """
    if headless is None:
        try:
            from src.config import is_headless
            headless = is_headless()
        except Exception:
            headless = False

    is_temp_profile = False
    default_dir = get_default_firefox_profile_dir()

    if profile_dir is None:
        try:
            from src.services.automation_tasks import get_current_task_lane
            thread_lane = get_current_task_lane()
        except Exception:
            thread_lane = None

        target_dir = get_lane_profile_dir(thread_lane)
        if is_profile_in_use(target_dir):
            print(f"  ⚡ Profile {target_dir} is active/paused. Allocating isolated parallel profile...")
            profile_dir = create_cloned_profile_dir(target_dir)
            is_temp_profile = True
        else:
            profile_dir = target_dir
            cleanup_stale_profile_locks(profile_dir)
    else:
        os.makedirs(profile_dir, exist_ok=True)
        if not is_profile_in_use(profile_dir):
            cleanup_stale_profile_locks(profile_dir)

    ua = get_desktop_firefox_user_agent()
    firefox_prefs = {
        "dom.webdriver.enabled": False,
        "useAutomationExtension": False,
    }

    print(f"Launching Firefox persistent context...")
    print(f"  Profile directory: {profile_dir}")
    print(f"  Headless: {headless}")
    print(f"  User-Agent: {ua}")

    try:
        context = playwright.firefox.launch_persistent_context(
            user_data_dir=profile_dir,
            headless=headless,
            user_agent=ua,
            firefox_user_prefs=firefox_prefs,
            viewport={"width": 1280, "height": 800},
        )
    except Exception as e:
        err_msg = str(e)
        if ("Failed to launch the browser process" in err_msg or "exitCode=0" in err_msg) and not is_temp_profile:
            print(f"Warning: Persistent context launch failed ({err_msg}). Allocating isolated parallel profile...")
            profile_dir = create_cloned_profile_dir(default_dir)
            is_temp_profile = True
            context = playwright.firefox.launch_persistent_context(
                user_data_dir=profile_dir,
                headless=headless,
                user_agent=ua,
                firefox_user_prefs=firefox_prefs,
                viewport={"width": 1280, "height": 800},
            )
        else:
            raise

    if is_temp_profile:
        def _cleanup_profile():
            time.sleep(1.0)
            shutil.rmtree(profile_dir, ignore_errors=True)
        context.on("close", lambda: threading.Thread(target=_cleanup_profile, daemon=True).start())

    # Mask navigator.webdriver in all newly spawned pages and iframes
    try:
        context.add_init_script("""
            Object.defineProperty(navigator, 'webdriver', {
                get: () => undefined
            });
        """)
    except Exception:
        pass

    if sync_cookies_domains:
        desktop_cookies = extract_desktop_cookies(sync_cookies_domains)
        if desktop_cookies:
            print(f"  Syncing {len(desktop_cookies)} session cookies from desktop Firefox...")
            context.add_cookies(desktop_cookies)

    return context


def open_or_get_tab(context: BrowserContext, url_substr: str = "") -> Page:
    """
    Return an existing tab matching url_substr, or the first page, or create a new page.
    """
    for page in context.pages:
        if url_substr and url_substr in page.url:
            return page

    if context.pages:
        return context.pages[0]

    return context.new_page()
