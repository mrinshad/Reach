"""Reach Core Browser Management.

Provides unified Playwright Firefox persistent context lifecycle:
- OS-standard app-data profile storage (macOS, Windows, Linux)
- Automatic initial profile seeding from existing profiles
- Cross-platform stale lock cleaning (.parentlock, lock, parent.lock)
- Anti-webdriver masking and tab helpers
- Direct DOM URL extraction without clipboard / pbpaste dependencies
"""

import glob
import os
import platform
import shutil
import sqlite3
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional
from playwright.sync_api import Playwright, BrowserContext, Page

from reach.core.config import is_headless

DEFAULT_PROFILE_DIR = os.path.expanduser("~/.playwright_firefox_profile")
DESKTOP_FIREFOX_PROFILES_DIR = os.path.expanduser("~/Library/Application Support/Firefox/Profiles")


def get_base_app_data_dir() -> Path:
    """Return the platform-standard application data root for Reach."""
    system = platform.system()
    if system == "Darwin":
        base = Path.home() / "Library" / "Application Support" / "Reach"
    elif system == "Windows":
        app_data = os.environ.get("APPDATA")
        base = Path(app_data) / "Reach" if app_data else Path.home() / "AppData" / "Roaming" / "Reach"
    else:
        xdg = os.environ.get("XDG_DATA_HOME")
        base = Path(xdg) / "reach" if xdg else Path.home() / ".local" / "share" / "reach"
    return base


def clean_profile_locks(profile_dir: Path | str, force: bool = False) -> None:
    """Clean stale Firefox profile lock files (.parentlock, lock, parent.lock)."""
    p_dir = Path(profile_dir)
    for lock_name in (".parentlock", "lock", "parent.lock"):
        lock_file = p_dir / lock_name
        if lock_file.exists() or lock_file.is_symlink():
            try:
                lock_file.unlink()
            except Exception:
                pass


def get_profile_dir() -> Path:
    """
    Return the persistent Firefox profile directory.
    If REACH_DRY_RUN is active, uses a dev-namespaced profile to protect production data.
    On first run, copies from existing ~/.playwright_firefox_profile* directories.
    Cleans stale locks automatically.
    """
    base_dir = get_base_app_data_dir()
    is_dev = os.getenv("REACH_DRY_RUN", "0").lower() in ("1", "true", "yes")
    profile_name = "firefox_profile_dev" if is_dev else "firefox_profile"
    profile_dir = base_dir / profile_name

    if not profile_dir.exists():
        profile_dir.mkdir(parents=True, exist_ok=True)
        seed_candidates = [
            Path.home() / ".playwright_firefox_profile_dev",
            Path.home() / ".playwright_firefox_profile_ai_outreach",
            Path.home() / ".playwright_firefox_profile",
        ]
        for candidate in seed_candidates:
            if candidate.exists() and (candidate / "cookies.sqlite").exists():
                print(f"Seeding Firefox profile from {candidate} into {profile_dir}...")
                for item in candidate.iterdir():
                    if item.name in (".parentlock", "lock", "parent.lock"):
                        continue
                    dest = profile_dir / item.name
                    try:
                        if item.is_dir():
                            shutil.copytree(item, dest, dirs_exist_ok=True)
                        else:
                            shutil.copy2(item, dest)
                    except Exception:
                        pass
                break

    clean_profile_locks(profile_dir)
    return profile_dir


def get_default_firefox_profile_dir() -> str:
    """Return string path to the canonical persistent Firefox profile directory."""
    return str(get_profile_dir())


def find_desktop_firefox_profile() -> Optional[str]:
    """Locate desktop Firefox profile directory across OSes if present."""
    candidates: List[str] = []
    system = platform.system()
    if system == "Darwin":
        roots = [DESKTOP_FIREFOX_PROFILES_DIR]
    elif system == "Windows":
        app_data = os.environ.get("APPDATA", "")
        roots = [os.path.join(app_data, "Mozilla", "Firefox", "Profiles")] if app_data else []
    else:
        roots = [os.path.expanduser("~/.mozilla/firefox")]

    for root in roots:
        if root and os.path.exists(root):
            candidates.extend(glob.glob(os.path.join(root, "*.default-release*")))
            if not candidates:
                candidates.extend(glob.glob(os.path.join(root, "*.default*")))

    valid = [p for p in candidates if os.path.exists(os.path.join(p, "cookies.sqlite"))]
    if valid:
        valid.sort(key=lambda p: os.path.getmtime(os.path.join(p, "cookies.sqlite")), reverse=True)
        return valid[0]
    return None


def extract_desktop_cookies(domains: List[str]) -> List[Dict[str, Any]]:
    """Safely extract cookies for specified domains from desktop Firefox profile if present."""
    profile_path = find_desktop_firefox_profile()
    if not profile_path:
        return []
    src_db = os.path.join(profile_path, "cookies.sqlite")
    if not os.path.exists(src_db):
        return []

    tmp_fd, tmp_db = tempfile.mkstemp(prefix="reach_moz_cookies_", suffix=".sqlite")
    os.close(tmp_fd)
    try:
        shutil.copy2(src_db, tmp_db)
        con = sqlite3.connect(tmp_db)
        cur = con.cursor()
        where_clauses = " OR ".join(["host LIKE ?" for _ in domains])
        params = [f"%{d}%" for d in domains]
        cur.execute(
            f"SELECT name, value, host, path, expiry, isSecure, isHttpOnly, sameSite FROM moz_cookies WHERE {where_clauses}",
            params,
        )
        cookies = []
        now = int(time.time())
        for name, value, host, path, expiry, is_secure, is_httponly, same_site in cur.fetchall():
            if expiry and expiry > 1e11:
                expiry_sec = int(expiry / 1000)
            elif expiry and expiry > 0:
                expiry_sec = int(expiry)
            else:
                expiry_sec = -1
            if expiry_sec != -1 and expiry_sec < now:
                continue
            same_site_str = "Lax" if same_site == 1 else ("Strict" if same_site == 2 else "None")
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
    except Exception:
        return []
    finally:
        if os.path.exists(tmp_db):
            try:
                os.remove(tmp_db)
            except OSError:
                pass


def launch_browser_context(
    playwright: Playwright,
    headless: Optional[bool] = None,
    profile_dir: Optional[Path | str] = None,
    sync_cookies_domains: Optional[List[str]] = None,
    **kwargs
) -> BrowserContext:
    """Launch persistent Firefox context using unified profile and headless settings."""
    p_dir = Path(profile_dir) if profile_dir else get_profile_dir()
    p_dir.mkdir(parents=True, exist_ok=True)
    clean_profile_locks(p_dir)
    h_mode = is_headless() if headless is None else bool(headless)

    launch_kwargs: Dict[str, Any] = {
        "user_data_dir": str(p_dir),
        "headless": h_mode,
        "viewport": {"width": 1280, "height": 800},
        "firefox_user_prefs": {
            "dom.webdriver.enabled": False,
            "useAutomationExtension": False,
        },
    }
    launch_kwargs.update(kwargs)

    context = playwright.firefox.launch_persistent_context(**launch_kwargs)
    try:
        context.add_init_script("Object.defineProperty(navigator, 'webdriver', { get: () => undefined });")
    except Exception:
        pass

    if sync_cookies_domains:
        desktop_cookies = extract_desktop_cookies(sync_cookies_domains)
        if desktop_cookies:
            try:
                context.add_cookies(desktop_cookies)
            except Exception:
                pass

    return context


# Compatibility aliases
launch_firefox_context = launch_browser_context
cleanup_stale_profile_locks = clean_profile_locks


def open_or_get_tab(context: BrowserContext, url_substr: str = "") -> Page:
    """Return an existing tab matching url_substr, or the first page, or create a new page."""
    for page in context.pages:
        if url_substr and url_substr in page.url:
            return page
    if context.pages:
        return context.pages[0]
    return context.new_page()


def extract_post_url_from_card(card_element) -> Optional[str]:
    """Extract direct LinkedIn post URL from a card element directly via DOM."""
    try:
        urn = card_element.get_attribute("data-urn")
        if urn and "activity:" in urn:
            act_id = urn.split("activity:")[-1].strip(":/")
            if act_id.isdigit():
                return f"https://www.linkedin.com/feed/update/urn:li:activity:{act_id}/"

        act_link = card_element.locator('a[href*="/feed/update/urn:li:activity:"]').first
        if act_link.count() > 0:
            href = act_link.get_attribute("href")
            if href:
                return href.split("?")[0].rstrip("/") + "/"

        post_link = card_element.locator('a[href*="/posts/"]').first
        if post_link.count() > 0:
            href = post_link.get_attribute("href")
            if href:
                return href.split("?")[0].rstrip("/") + "/"
    except Exception:
        pass

    return None
