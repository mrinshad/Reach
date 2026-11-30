import platform
from pathlib import Path
import pytest
from playwright.sync_api import sync_playwright

from reach.core.browser import (
    get_base_app_data_dir,
    get_profile_dir,
    clean_profile_locks,
    launch_browser_context,
    extract_post_url_from_card,
)

def test_base_app_data_dir_resolution():
    base = get_base_app_data_dir()
    assert isinstance(base, Path)
    sys_name = platform.system()
    if sys_name == "Darwin":
        assert "Library/Application Support/Reach" in str(base)
    elif sys_name == "Windows":
        assert "Reach" in str(base)
    else:
        assert "reach" in str(base)

def test_clean_profile_locks(tmp_path):
    # Create fake lock files
    for lock in [".parentlock", "lock", "parent.lock"]:
        (tmp_path / lock).touch()
        assert (tmp_path / lock).exists()
        
    clean_profile_locks(tmp_path)
    for lock in [".parentlock", "lock", "parent.lock"]:
        assert not (tmp_path / lock).exists()

def test_extract_post_url_from_card_dom():
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        page = browser.new_page()
        
        # Test 1: data-urn
        page.set_content('<div class="card" data-urn="urn:li:activity:7123456789012345678"></div>')
        card1 = page.locator(".card").first
        url1 = extract_post_url_from_card(card1)
        assert url1 == "https://www.linkedin.com/feed/update/urn:li:activity:7123456789012345678/"
        
        # Test 2: activity anchor link
        page.set_content('<div class="card"><a href="https://www.linkedin.com/feed/update/urn:li:activity:8888888888888888888/?ref=feed">Link</a></div>')
        card2 = page.locator(".card").first
        url2 = extract_post_url_from_card(card2)
        assert url2 == "https://www.linkedin.com/feed/update/urn:li:activity:8888888888888888888/"
        
        browser.close()

def test_launch_browser_context_headless():
    with sync_playwright() as p:
        ctx = launch_browser_context(p, headless=True)
        page = ctx.new_page()
        page.set_content("<html><body><h1>Reach Core Browser Test</h1></body></html>")
        h1 = page.locator("h1").inner_text()
        assert h1 == "Reach Core Browser Test"
        ctx.close()
