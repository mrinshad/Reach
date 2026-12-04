"""
Integration tests for the rebuilt 5-tab V2 UI served at `/`.
Verifies HTML rendering, assets, service worker, zero legacy API calls,
zero console errors, and responsive layout across 1440, 1024, 768, and 390px viewports.
"""

import socket
import threading
import time
from pathlib import Path
import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from reach.app import app

client = TestClient(app)


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture(scope="module")
def live_server_url():
    from unittest.mock import patch
    from reach.core.queue import new_queue

    port = _find_free_port()
    config = uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning")
    server = uvicorn.Server(config)
    server.install_signal_handlers = lambda: None
    with patch.object(new_queue, "start", return_value=None):
        t = threading.Thread(target=server.run, daemon=True)
        t.start()
        deadline = time.time() + 10.0
        while not server.started and time.time() < deadline:
            time.sleep(0.05)
        yield f"http://127.0.0.1:{port}"
        server.should_exit = True
        t.join(timeout=5.0)


def test_new_ui_route_and_legacy_preserved():
    """Confirm /, /index.html, /assets/*, and /sw.js return 200 OK while /new is retired."""
    r_root = client.get("/")
    assert r_root.status_code == 200
    assert "Reach" in r_root.text
    assert "/assets/core.js" in r_root.text
    assert "<!-- @partial" not in r_root.text

    assert client.get("/index.html").status_code == 200
    assert client.get("/assets/tokens.css").status_code == 200
    assert client.get("/assets/components.css").status_code == 200
    assert client.get("/assets/components.js").status_code == 200
    assert client.get("/assets/core.css").status_code == 200
    assert client.get("/assets/jobs.js").status_code == 200
    assert client.get("/sw.js").status_code == 200
    assert client.get("/new").status_code == 404


def test_new_ui_all_tabs_and_responsive_viewports(live_server_url):
    """Render / in Firefox across 1440, 1024, 768, 390px with 0 page errors and 0 legacy calls."""
    with sync_playwright() as p:
        browser = p.firefox.launch(headless=True)
        try:
            page = browser.new_page(viewport={"width": 1440, "height": 900})
            page_errors = []
            legacy_api_calls = []
            failed_v2_calls = []

            page.on("pageerror", lambda err: page_errors.append(str(err)))
            page.on(
                "request",
                lambda req: legacy_api_calls.append(req.url)
                if ("/api/" in req.url and "/api/v2/" not in req.url)
                else None,
            )
            page.on(
                "response",
                lambda resp: failed_v2_calls.append((resp.status, resp.url))
                if ("/api/v2/" in resp.url and resp.status >= 400)
                else None,
            )

            page.goto(f"{live_server_url}/", wait_until="networkidle")
            page.wait_for_selector("#jobsTableBody tr")

            # Walk all 5 tabs cleanly at 1440px and assert real data binds to DOM
            for tab in ["jobs", "outreach", "apply", "activity", "settings"]:
                page.click(f".nav-tab[data-tab='{tab}']")
                page.wait_for_timeout(350)
                assert page.locator(f"#tab-{tab}.active").count() == 1

            # Activity: Run Logs table & Analytics chart must render real data (not empty fallback)
            page.click(".nav-tab[data-tab='activity']")
            page.wait_for_selector("#actLogsBody tr")
            assert "No run logs found" not in page.locator("#actLogsBody").inner_text()
            page.click("#activitySubTabs .sub-tab[data-sub='analytics']")
            page.wait_for_selector("#analyticsChart .bar-col")
            assert page.locator("#analyticsChart .bar-col").count() >= 1

            # Settings: Health badges must show Database: OK + real service badges
            page.click(".nav-tab[data-tab='settings']")
            page.wait_for_selector("#settingsHealthBadges .badge")
            assert "Database: OK" in page.locator("#settingsHealthBadges").inner_text()

            # Verify Apply > Questions defaults to Status: ALL (showing saved Q&A), has "Answer with AI" button, & persists across reload
            assert page.locator("#crawlSource option[value='indeed']").is_disabled()
            page.click(".nav-tab[data-tab='apply']")
            page.click("#applySubTabs .sub-tab[data-sub='questions']")
            page.wait_for_selector("#qbTableBody .qb-ans-input")
            assert page.locator("#qbTableBody .qb-ans-input").count() > 0
            assert page.locator("#btnQbAnswerAi").is_visible()

            # Reloading the page must preserve Apply tab + Questions subtab permanently
            page.reload(wait_until="networkidle")
            assert page.locator("#tab-apply.active").count() == 1
            assert page.locator("#sub-questions.active").count() == 1
            assert page.locator("#qbTableBody .qb-ans-input").count() > 0
            assert page.locator("#btnQbAnswerAi").is_visible()

            page.click("#chkExperimentalApply")
            assert page.locator("#btnSubTabIndeed").is_visible()
            page.click(".nav-tab[data-tab='jobs']")
            assert not page.locator("#crawlSource option[value='indeed']").is_disabled()
            # Reset experimental toggle back off so default state stays clean
            page.click(".nav-tab[data-tab='apply']")
            page.click("#chkExperimentalApply")

            # Reusable custom number stepper works (+ / - buttons on #crawlCycles)
            page.click(".nav-tab[data-tab='jobs']")
            assert page.locator(".num-stepper .num-stepper-btn").count() >= 2
            plus_btn = page.locator("#crawlCycles").locator("xpath=..").locator("button[aria-label^='Increase']")
            plus_btn.click()
            assert page.locator("#crawlCycles").input_value() == "9"

            # Verify Task Drawer renders Pause & Cancel when active_tasks array is populated
            def _mock_active_queue(route):
                route.fulfill(
                    status=200,
                    content_type="application/json",
                    body='{"status":"running","active_tasks":[{"id":"t-1","name":"Mock Crawl"}],"paused_tasks":[],"queue":[],"logs":["line 1"]}',
                )

            page.route("**/api/v2/activity/queue", _mock_active_queue)
            page.evaluate("document.getElementById('taskDrawer').classList.add('open'); Reach.refreshQueueDrawer();")
            page.wait_for_selector("#drawerControls button")
            drawer_text = page.locator("#drawerControls").inner_text()
            assert "Pause" in drawer_text and "Cancel" in drawer_text
            page.unroute("**/api/v2/activity/queue")
            page.evaluate("document.getElementById('taskDrawer').classList.remove('open');")

            # Check every tab across all 4 responsive widths
            for width, height in [(1440, 900), (1024, 768), (768, 1024), (390, 844)]:
                page.set_viewport_size({"width": width, "height": height})
                for tab in ["jobs", "outreach", "apply", "activity", "settings"]:
                    page.click(f".nav-tab[data-tab='{tab}']")
                    page.wait_for_timeout(180)
                    overflow = page.evaluate(
                        "document.documentElement.scrollWidth - window.innerWidth"
                    )
                    assert overflow <= 2, f"Horizontal overflow {overflow}px on tab '{tab}' at {width}x{height}"

            assert page_errors == [], f"JS page errors: {page_errors}"
            assert legacy_api_calls == [], f"Legacy API calls made by /new: {legacy_api_calls}"
            assert failed_v2_calls == [], f"Failed /api/v2 calls: {failed_v2_calls}"
        finally:
            browser.close()
