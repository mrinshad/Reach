"""Backward-compatibility shim for reach.core.browser."""

from reach.core.browser import (
    DEFAULT_PROFILE_DIR,
    DESKTOP_FIREFOX_PROFILES_DIR,
    get_default_firefox_profile_dir,
    find_desktop_firefox_profile,
    extract_desktop_cookies,
    cleanup_stale_profile_locks,
    launch_firefox_context,
    open_or_get_tab,
)
from reach.core.config import is_headless as get_headless_mode

__all__ = [
    "DEFAULT_PROFILE_DIR",
    "DESKTOP_FIREFOX_PROFILES_DIR",
    "get_default_firefox_profile_dir",
    "find_desktop_firefox_profile",
    "extract_desktop_cookies",
    "cleanup_stale_profile_locks",
    "get_headless_mode",
    "launch_firefox_context",
    "open_or_get_tab",
]
