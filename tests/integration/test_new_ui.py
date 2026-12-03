"""
Stage 6 integration tests for the rebuilt 5-tab UI at `/new`.
Verifies HTML rendering, zero legacy API calls, zero console errors,
and responsive layout across 1440, 1024, 768, and 390px viewports.
"""

import socket
import threading
import time
from pathlib import Path
import pytest
import uvicorn
from fastapi.testclient import TestClient
from playwright.sync_api import sync_playwright

from src.app import app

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
    """Confirm /new, /new-assets/*, /, and /sw.js all return 200 OK."""
    r_new = client.get("/new")
    assert r_new.status_code == 200
    assert "Reach" in r_new.text
    assert "/new-assets/core.js" in r_new.text
    assert "<!-- @partial" not in r_new.text

    assert client.get("/new-assets/core.css").status_code == 200
    assert client.get("/new-assets/jobs.js").status_code == 200
    assert client.get("/").status_code == 200
    assert client.get("/sw.js").status_code == 200


def test_new_ui_all_tabs_and_responsive_viewports(live_server_url):
    """Render /new in Firefox across 1440, 1024, 768, 390px with 0 page errors and 0 legacy calls."""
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

            page.goto(f"{live_server_url}/new", wait_until="networkidle")
            page.wait_for_selector("#jobsTableBody tr")

            # Walk all 5 tabs cleanly at 1440px
            for tab in ["jobs", "outreach", "apply", "activity", "settings"]:
                page.click(f".nav-tab[data-tab='{tab}']")
                page.wait_for_timeout(350)
                assert page.locator(f"#tab-{tab}.active").count() == 1

            # Verify Apply > Questions UI has "Answer with AI" button & Experimental Indeed toggle
            page.click(".nav-tab[data-tab='apply']")
            page.click("#applySubTabs .sub-tab[data-sub='questions']")
            assert page.locator("#btnQbAnswerAi").is_visible()
            page.click("#chkExperimentalApply")
            assert page.locator("#btnSubTabIndeed").is_visible()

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
