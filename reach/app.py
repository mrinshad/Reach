"""
Reach V2 FastAPI Application Root.

Serves the simplified 5-tab workspace at `/`, static web assets at `/assets`,
Web Push service worker at `/sw.js`, and `/api/v2/*` REST routers.
"""

import os
import re
from contextlib import asynccontextmanager
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from reach.api.activity import router as v2_activity_router
from reach.api.apply import router as v2_apply_router
from reach.api.jobs import router as v2_jobs_router
from reach.api.outreach import router as v2_outreach_router
from reach.api.settings import router as v2_settings_router

REACH_WEB_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "web")


def _run_startup_lifecycle() -> None:
    """Run startup recovery checks and start the single-worker sequential queue."""
    try:
        from reach.core.posts import cleanup_stuck_generating_posts

        recovered = cleanup_stuck_generating_posts()
        if recovered > 0:
            print(f"✓ Recovered {recovered} post(s) stuck in GENERATING_EMAIL status on startup.")
    except Exception as e:
        print(f"Notice: startup post cleanup check: {e}")

    try:
        from reach.track.activity import cleanup_orphaned_running_logs

        cleaned_logs = cleanup_orphaned_running_logs(older_than_minutes=5)
        if cleaned_logs > 0:
            print(f"✓ Cleaned up {cleaned_logs} orphaned running activity log(s) on startup.")
    except Exception as e:
        print(f"Notice: startup activity log cleanup: {e}")

    try:
        from reach.core.queue import new_queue

        new_queue.start()
        print("✓ Reach sequential database queue started.")
    except Exception as e:
        print(f"Notice: startup queue: {e}")

    try:
        from reach.core.db import check_stage_consistency

        mismatches = check_stage_consistency()
        if mismatches == 0:
            print("✓ Posts stage/status consistency verified: 0 mismatches.")
        else:
            print(f"⚠ Warning: {mismatches} post(s) have stage/status mismatches.")
    except Exception as e:
        print(f"Notice: startup stage consistency check: {e}")


@asynccontextmanager
async def lifespan(_app: FastAPI):
    _run_startup_lifecycle()
    yield


app = FastAPI(title="Reach Automation Hub", version="2.0.0", lifespan=lifespan)

if os.path.isdir(REACH_WEB_DIR):
    app.mount("/assets", StaticFiles(directory=REACH_WEB_DIR), name="assets")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_no_cache_headers(request: Request, call_next):
    """Prevent aggressive browser caching during active workflow runs."""
    response = await call_next(request)
    if (
        request.url.path.endswith((".js", ".css", ".html"))
        or request.url.path in ("/", "/index.html", "/sw.js")
        or request.url.path.startswith("/api/")
    ):
        response.headers["Cache-Control"] = "no-cache, no-store, must-revalidate, max-age=0"
        response.headers["Pragma"] = "no-cache"
        response.headers["Expires"] = "0"
    return response


def get_rendered_ui_html() -> str:
    """Assemble reach/web/index.html with tab partials under reach/web/partials/."""
    index_path = os.path.join(REACH_WEB_DIR, "index.html")
    if not os.path.exists(index_path):
        return "<html><body><h3>Reach UI missing</h3></body></html>"
    with open(index_path, "r", encoding="utf-8") as f:
        html = f.read()

    def _replace_partial(match):
        name = match.group(1).strip()
        p_path = os.path.join(REACH_WEB_DIR, "partials", name)
        if os.path.exists(p_path):
            with open(p_path, "r", encoding="utf-8") as pf:
                return pf.read()
        return f"<!-- Missing partial: {name} -->"

    return re.compile(r"<!--\s*@partial\s+([^\s]+)\s*-->").sub(_replace_partial, html)


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
def serve_index():
    """Serve the 5-tab Reach workspace at `/`."""
    return HTMLResponse(content=get_rendered_ui_html(), media_type="text/html")


@app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
def serve_index_html():
    """Serve index.html explicitly."""
    return HTMLResponse(content=get_rendered_ui_html(), media_type="text/html")


@app.api_route("/sw.js", methods=["GET", "HEAD"], include_in_schema=False)
def serve_service_worker():
    """Serve service worker from root scope with Service-Worker-Allowed header."""
    sw_file = os.path.join(REACH_WEB_DIR, "sw.js")
    if os.path.exists(sw_file):
        return FileResponse(
            sw_file,
            media_type="application/javascript",
            headers={"Service-Worker-Allowed": "/"},
        )
    raise HTTPException(status_code=404, detail="Service worker not found")


app.include_router(v2_jobs_router)
app.include_router(v2_outreach_router)
app.include_router(v2_apply_router)
app.include_router(v2_activity_router)
app.include_router(v2_settings_router)

__all__ = ["app", "get_rendered_ui_html"]
