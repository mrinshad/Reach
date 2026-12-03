"""
Reach API v2: Settings, Authentication & Dismissed Roles Router (/api/v2/settings).
DB-first settings (`reach.core.config`), interactive Firefox logins, resume upload,
and dismissed role blacklisting management.
"""

import os
from pathlib import Path
from typing import Any, Dict, List, Optional
from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from pydantic import BaseModel

from reach.core.config import DEFAULT_DB_URL, is_headless, load_config, save_config
from reach.core.queue import new_queue as task_manager
from reach.screening.dismissed import (
    add_dismissed_role,
    delete_dismissed_roles_batch,
    get_dismissed_roles,
    get_dismissed_roles_stats,
    sync_dismissed_roles_from_posts,
)
import reach.track.health  # noqa: F401 - ensures run_interactive_login runner is registered

router = APIRouter(prefix="/api/v2/settings", tags=["Settings v2"])

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
ALLOWED_LOGIN_SERVICES = {"linkedin", "chatgpt", "gmail", "indeed", "all"}


class SettingsV2Payload(BaseModel):
    resume_path: Optional[str] = None
    search_query: Optional[str] = None
    search_location: Optional[str] = None
    chatgpt_url: Optional[str] = None
    chatgpt_question_url: Optional[str] = None
    pacing_min_seconds: Optional[float] = None
    pacing_max_seconds: Optional[float] = None
    headless: Optional[bool] = None
    headless_mode: Optional[bool] = None
    easy_apply_cycles: Optional[int] = None
    crawler_cycles: Optional[int] = None
    status_sync_interval: Optional[int] = None


class HeadlessV2Payload(BaseModel):
    headless: bool


class DismissedRoleCreateV2Payload(BaseModel):
    title: str
    source: str = "manual"
    reason: Optional[str] = None


class DismissedRolesDeleteV2Payload(BaseModel):
    ids: List[str]


@router.get("")
def get_settings_v2():
    """Return DB-first application settings."""
    cfg = load_config()
    cfg["headless"] = is_headless()
    return cfg


@router.post("")
def update_settings_v2(payload: SettingsV2Payload):
    """Update persistent settings in PostgreSQL."""
    data: Dict[str, Any] = {k: v for k, v in payload.model_dump().items() if v is not None}
    if "headless_mode" in data and "headless" not in data:
        data["headless"] = data.pop("headless_mode")
    else:
        data.pop("headless_mode", None)
    updated = save_config(data)
    return {"success": True, "config": updated}


@router.post("/headless")
def toggle_headless_v2(payload: Optional[HeadlessV2Payload] = None):
    """Toggle single DB `headless` setting."""
    target = payload.headless if payload is not None else (not is_headless())
    updated = save_config({"headless": target, "headless_mode": target})
    return {"success": True, "headless": target, "config": updated}


@router.post("/resume")
async def upload_resume_v2(file: UploadFile = File(...)):
    """Upload PDF/Word resume and store path in DB settings."""
    filename = os.path.basename(file.filename or "resume.pdf")
    if not filename.lower().endswith((".pdf", ".docx", ".doc")):
        raise HTTPException(status_code=400, detail="Only .pdf, .docx, and .doc files are supported.")

    resumes_dir = PROJECT_ROOT / "resumes"
    resumes_dir.mkdir(parents=True, exist_ok=True)
    dest_path = str(resumes_dir / filename)

    content = await file.read()
    with open(dest_path, "wb") as fh:
        fh.write(content)

    updated = save_config({"resume_path": dest_path})
    return {"success": True, "filename": filename, "resume_path": dest_path, "config": updated}


@router.post("/login/{service}")
def trigger_login_v2(service: str):
    """Launch headed shared Firefox profile to sign in to a service."""
    svc = (service or "").strip().lower()
    if svc not in ALLOWED_LOGIN_SERVICES:
        raise HTTPException(
            status_code=400,
            detail=f"Unsupported service '{service}'. Valid: {sorted(ALLOWED_LOGIN_SERVICES)}",
        )
    label = svc.capitalize() if svc != "chatgpt" else "ChatGPT"
    res = task_manager.enqueue_task(
        task_type="service_login",
        task_name=f"Interactive Login — {label}",
        parameters={"service": svc},
        runner="run_interactive_login",
        short_name=f"{label} Login",
        snippet="Browser Authentication",
        metadata={"service": svc, "service_name": label},
    )
    return {"success": True, "service": svc, **res}


@router.get("/dismissed-roles")
def list_dismissed_roles_v2(
    search: Optional[str] = Query(None),
    source: Optional[str] = Query(None),
    order_by: str = Query("name_asc"),
    sort_by: Optional[str] = Query(None),
    limit: int = Query(500, ge=1, le=2000),
    offset: int = Query(0, ge=0),
):
    """List blacklisted job titles from `dismissed_roles`."""
    return get_dismissed_roles(
        search=search,
        source=source,
        order_by=sort_by or order_by,
        limit=limit,
        offset=offset,
        db_url=DEFAULT_DB_URL,
    )


@router.post("/dismissed-roles")
def add_dismissed_role_v2(payload: DismissedRoleCreateV2Payload):
    """Add a job title to `dismissed_roles`."""
    if not payload.title or not payload.title.strip():
        raise HTTPException(status_code=400, detail="title cannot be empty.")
    entry = add_dismissed_role(
        role_title=payload.title.strip(),
        source=payload.source,
        reason=payload.reason,
        force=True,
        db_url=DEFAULT_DB_URL,
    )
    return {"success": True, "role": entry}


@router.get("/dismissed-roles/stats")
def dismissed_roles_stats_v2():
    """Return `dismissed_roles` counts grouped by source."""
    return get_dismissed_roles_stats(db_url=DEFAULT_DB_URL)


@router.post("/dismissed-roles/sync")
def sync_dismissed_roles_v2():
    """Sync historical rejected job titles into `dismissed_roles`."""
    added = sync_dismissed_roles_from_posts(db_url=DEFAULT_DB_URL)
    return {"success": True, "added_count": added}


@router.post("/dismissed-roles/delete")
def delete_dismissed_roles_v2(payload: DismissedRolesDeleteV2Payload):
    """Remove one or more titles from `dismissed_roles`."""
    ids = [rid.strip() for rid in payload.ids if rid and rid.strip()]
    if not ids:
        raise HTTPException(status_code=400, detail="No dismissed role IDs provided.")
    deleted = delete_dismissed_roles_batch(ids, db_url=DEFAULT_DB_URL)
    return {"success": True, "deleted_count": deleted}
