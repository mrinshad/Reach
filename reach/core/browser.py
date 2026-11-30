"""Reach Core Browser Management.

Provides unified Playwright Firefox persistent context lifecycle:
- OS-standard app-data profile storage (macOS, Windows, Linux)
- Automatic initial profile seeding from existing profiles
- Cross-platform stale lock cleaning (.parentlock, lock, parent.lock)
- Direct DOM URL extraction without clipboard / pbpaste dependencies
"""

import os
import platform
import shutil
import sys
from pathlib import Path
from typing import Optional
from playwright.sync_api import Playwright, BrowserContext

from reach.core.config import is_headless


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
        # Attempt initial seeding from existing legacy profiles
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


def clean_profile_locks(profile_dir: Path) -> None:
    """Clean stale Firefox profile lock files (.parentlock, lock, parent.lock)."""
    for lock_name in (".parentlock", "lock", "parent.lock"):
        lock_file = profile_dir / lock_name
        if lock_file.exists():
            try:
                lock_file.unlink()
            except Exception:
                pass


def launch_browser_context(
    playwright: Playwright,
    headless: Optional[bool] = None,
    profile_dir: Optional[Path] = None,
    **kwargs
) -> BrowserContext:
    """Launch persistent Firefox context using unified profile and headless settings."""
    p_dir = profile_dir or get_profile_dir()
    clean_profile_locks(p_dir)
    h_mode = is_headless() if headless is None else bool(headless)

    context = playwright.firefox.launch_persistent_context(
        user_data_dir=str(p_dir),
        headless=h_mode,
        **kwargs
    )
    return context


def extract_post_url_from_card(card_element) -> Optional[str]:
    """
    Extract direct LinkedIn post URL from a card element directly via DOM.
    Replaces pbpaste / clipboard dependencies with reliable DOM attribute queries.
    """
    try:
        # 1. Direct data-urn on card
        urn = card_element.get_attribute("data-urn")
        if urn and "activity:" in urn:
            act_id = urn.split("activity:")[-1].strip(":/")
            if act_id.isdigit():
                return f"https://www.linkedin.com/feed/update/urn:li:activity:{act_id}/"

        # 2. Activity links in card
        act_link = card_element.locator('a[href*="/feed/update/urn:li:activity:"]').first
        if act_link.count() > 0:
            href = act_link.get_attribute("href")
            if href:
                return href.split("?")[0].rstrip("/") + "/"

        # 3. Post links in card
        post_link = card_element.locator('a[href*="/posts/"]').first
        if post_link.count() > 0:
            href = post_link.get_attribute("href")
            if href:
                return href.split("?")[0].rstrip("/") + "/"
    except Exception:
        pass

    return None
