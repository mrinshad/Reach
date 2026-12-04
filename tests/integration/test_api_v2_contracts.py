"""
Integration contract tests for all Reach API v2 endpoints (`/api/v2/*`).
Covers all 52 method endpoints across `jobs`, `outreach`, `apply`, `activity`,
and `settings`, ensuring stage-native contracts and OpenAPI grouping in `/docs`.
"""

import io
import uuid
from unittest.mock import MagicMock, patch
import pytest
from fastapi.testclient import TestClient

from reach.app import app
from reach.core.config import DEFAULT_DB_URL, get_setting, set_setting
from reach.core.db import get_connection
from reach.core.queue import new_queue

client = TestClient(app)


def _fake_enqueue(**kwargs):
    return {
        "queued": False,
        "position": 0,
        "task_id": f"test-{uuid.uuid4().hex[:8]}",
        "task_type": kwargs.get("task_type"),
        "metadata": kwargs.get("metadata", {}),
    }


def test_v2_openapi_docs_and_route_coverage():
    """Verify `/docs` renders and all 52 v2 method endpoints are grouped by 5 tags."""
    docs_resp = client.get("/docs")
    assert docs_resp.status_code == 200

    spec = app.openapi()
    v2_eps = []
    tags_seen = set()
    for path, methods in spec["paths"].items():
        if path.startswith("/api/v2"):
            for method, details in methods.items():
                v2_eps.append((method.upper(), path))
                for t in details.get("tags", []):
                    tags_seen.add(t)

    assert len(v2_eps) == 52
    assert tags_seen == {"Jobs v2", "Outreach v2", "Apply v2", "Activity v2", "Settings v2"}


def test_v2_jobs_read_and_write_routes():
    """Exercise all 12 `/api/v2/jobs` endpoints cleanly with rollback/cleanup."""
    r = client.get("/api/v2/jobs?stage=new&limit=5")
    assert r.status_code == 200
    body = r.json()
    assert "items" in body and "total" in body
    for item in body["items"]:
        assert "stage" in item
        assert "status" not in item

    assert client.get("/api/v2/jobs/locations").status_code == 200
    assert client.get("/api/v2/jobs/reasons").status_code == 200
    scrapers = client.get("/api/v2/jobs/scrapers")
    assert scrapers.status_code == 200
    assert isinstance(scrapers.json(), list)

    token = uuid.uuid4().hex[:10]
    created_id = None
    blacklisted_title = f"Reach Test Role {token}"
    try:
        # 1. Manual JD ingest
        m_resp = client.post(
            "/api/v2/jobs/manual",
            json={
                "author_name": "Contract Test Corp",
                "author_headline": blacklisted_title,
                "full_text": "Looking for Python dev with 2 years experience. Email: jobs@example-contract.dev",
                "location": "Kochi",
            },
        )
        assert m_resp.status_code == 200
        created_id = m_resp.json()["id"]
        assert m_resp.json()["job"]["stage"] == "new"

        # 2. Single GET & PUT
        g_resp = client.get(f"/api/v2/jobs/{created_id}")
        assert g_resp.status_code == 200
        assert g_resp.json()["stage"] == "new"

        u_resp = client.put(
            f"/api/v2/jobs/{created_id}",
            json={"generated_subject": "Hello", "generated_body": "Interested in role."},
        )
        assert u_resp.status_code == 200
        assert u_resp.json()["job"]["generated_subject"] == "Hello"

        # 3. Stage update -> dismissed + revert restores drafted (since generated_body exists)
        st_resp = client.post("/api/v2/jobs/stage", json={"ids": [created_id], "stage": "dismissed", "reason": "Later"})
        assert st_resp.status_code == 200
        assert client.get(f"/api/v2/jobs/{created_id}").json()["stage"] == "dismissed"

        rev_resp = client.post("/api/v2/jobs/revert", json={"ids": [created_id]})
        assert rev_resp.status_code == 200
        assert rev_resp.json()["reverted_to_drafted"] == 1
        assert client.get(f"/api/v2/jobs/{created_id}").json()["stage"] == "drafted"

        # Clear draft body -> revert from dismissed restores `new` (discovered)
        client.put(f"/api/v2/jobs/{created_id}", json={"generated_body": ""})
        client.post(
            "/api/v2/jobs/dismiss",
            json={"ids": [created_id], "reason": "Not matching", "add_to_dismissed_roles": True},
        )
        rev2 = client.post("/api/v2/jobs/revert", json={"ids": [created_id]})
        assert rev2.status_code == 200
        assert rev2.json()["reverted_to_new"] == 1
        assert client.get(f"/api/v2/jobs/{created_id}").json()["stage"] == "new"

        # 4. Spam mark
        sp = client.post("/api/v2/jobs/spam", json={"ids": [created_id], "reason": "Potential Scam"})
        assert sp.status_code == 200
        assert client.get(f"/api/v2/jobs/{created_id}").json()["stage"] == "dismissed"

        # 5. Crawl dispatch (single + batch items, all params preserved)
        with patch.object(new_queue, "enqueue_task", side_effect=_fake_enqueue) as m_enq:
            cr = client.post(
                "/api/v2/jobs/crawl",
                json={
                    "source": "linkedin_jobs",
                    "location": "Kochi",
                    "time_filter": "7d",
                    "cycles": 3,
                    "max_jobs": 25,
                    "pacing": "safe",
                    "items": [{"query": "Python"}, {"query": "FastAPI"}],
                },
            )
            assert cr.status_code == 200
            assert cr.json()["count"] == 2
            assert m_enq.call_count == 2
    finally:
        if created_id:
            with get_connection(DEFAULT_DB_URL) as conn:
                with conn.cursor() as cur:
                    cur.execute("DELETE FROM posts WHERE id = %s;", (created_id,))
                    cur.execute("DELETE FROM dismissed_roles WHERE role_title = %s;", (blacklisted_title,))
                conn.commit()


def test_v2_outreach_routes():
    """Exercise all 5 `/api/v2/outreach` endpoints safely."""
    r = client.get("/api/v2/jobs?stage=drafted&limit=1")
    sample_id = r.json()["items"][0]["id"] if r.json()["items"] else "nonexistent-id"

    with patch.object(new_queue, "enqueue_task", side_effect=_fake_enqueue):
        assert client.post("/api/v2/outreach/generate", json={"ids": [sample_id], "force": True}).status_code == 200
        assert client.post("/api/v2/outreach/preflight", json={"ids": [sample_id]}).status_code == 200

        with patch("reach.api.outreach.check_send_cooldown", return_value={"cooldown_days": 30, "allowed": [sample_id], "blocked": []}):
            assert client.post("/api/v2/outreach/send", json={"ids": [sample_id]}).status_code == 200

        if r.json()["items"]:
            assert client.post(f"/api/v2/outreach/{sample_id}/open-gmail").status_code == 200

        # Direct outreach creates a post row -> clean it up in finally
        d_id = None
        try:
            dr = client.post(
                "/api/v2/outreach/direct",
                json={
                    "recipient_email": "hr-contract-test@example.com",
                    "company_name": "ContractDirect",
                    "mode": "draft",
                },
            )
            assert dr.status_code == 200
            d_id = dr.json()["id"]
        finally:
            if d_id:
                with get_connection(DEFAULT_DB_URL) as conn:
                    with conn.cursor() as cur:
                        cur.execute("DELETE FROM posts WHERE id = %s;", (d_id,))
                    conn.commit()


def test_v2_apply_routes():
    """Exercise all 9 `/api/v2/apply` endpoints cleanly."""
    assert client.get("/api/v2/apply/rate-limit").status_code == 200
    assert client.get("/api/v2/apply/questions").status_code == 200

    with patch("reach.api.apply.reset_rate_limit_safeguard", return_value={"is_paused": False}):
        assert client.post("/api/v2/apply/rate-limit/resume").status_code == 200

    with patch.object(new_queue, "enqueue_task", side_effect=_fake_enqueue):
        ea = client.post("/api/v2/apply/easy-apply", json={"ids": ["job1", "job2"], "all_screened": False, "pacing": "safe"})
        assert ea.status_code == 200
        ia = client.post("/api/v2/apply/indeed", json={"ids": ["ind1"], "pacing": "slow"})
        assert ia.status_code == 200
        ans = client.post(
            "/api/v2/apply/questions/answer",
            json={"limit": 10, "delay": 1.5, "feed_then_answer": True},
        )
        assert ans.status_code == 200
        assert ans.json()["metadata"]["feed_then_answer"] is True

    with patch("reach.api.apply.create_or_update_question", return_value={"question": "Q"}):
        assert client.post("/api/v2/apply/questions", json={"question": "Test Q?", "answer": "Yes"}).status_code == 200
    with patch("reach.api.apply.save_stored_answers", return_value={"saved": 1}):
        assert client.post("/api/v2/apply/questions/answers", json={"answers": {"k": "v"}}).status_code == 200
    with patch("reach.api.apply.delete_questions_batch", return_value=1):
        assert client.post("/api/v2/apply/questions/delete", json={"keys": ["k"]}).status_code == 200


def test_v2_activity_routes():
    """Exercise all 16 `/api/v2/activity` endpoints."""
    st = client.get("/api/v2/activity/stats")
    assert st.status_code == 200
    assert {"sent_today", "drafts_ready", "needs_answers", "tasks_queued", "stage_counts"} <= set(st.json().keys())

    assert client.get("/api/v2/activity/analytics?days=7").status_code == 200
    assert client.get("/api/v2/activity/health").status_code == 200
    assert client.get("/api/v2/activity/queue").status_code == 200
    assert client.get("/api/v2/activity/recovery").status_code == 200
    assert client.get("/api/v2/activity/logs").status_code == 200
    assert client.get("/api/v2/activity/logs/counts").status_code == 200

    with patch.object(new_queue, "pause_active_task", return_value=False), \
         patch.object(new_queue, "resume_task", return_value=False), \
         patch.object(new_queue, "cancel_active_task", return_value=False), \
         patch.object(new_queue, "clear_task", return_value=None) as m_clear_act, \
         patch.object(new_queue, "clear_queue", return_value=0) as m_clear_pend, \
         patch.object(new_queue, "resume_recoverable_tasks", return_value=0), \
         patch.object(new_queue, "discard_recoverable_tasks", return_value=0):
        assert client.post("/api/v2/activity/queue/pause", json={}).status_code == 200
        assert client.post("/api/v2/activity/queue/resume", json={}).status_code == 200
        assert client.post("/api/v2/activity/queue/cancel", json={}).status_code == 200
        assert client.post("/api/v2/activity/queue/clear", json={"scope": "active"}).status_code == 200
        assert client.post("/api/v2/activity/queue/clear", json={"scope": "pending"}).status_code == 200
        assert m_clear_act.call_count == 1
        assert m_clear_pend.call_count == 1
        assert client.post("/api/v2/activity/recovery/resume").status_code == 200
        assert client.post("/api/v2/activity/recovery/discard").status_code == 200

    logs_payload = client.get("/api/v2/activity/logs?limit=1").json()
    assert "runs" in logs_payload and "total" in logs_payload
    logs = logs_payload["runs"]
    if logs:
        assert client.get(f"/api/v2/activity/logs/{logs[0]['id']}").status_code == 200
    assert client.get("/api/v2/activity/logs/nonexistent-id").status_code == 404

    with patch("reach.api.activity.clear_activity_logs", return_value=0), \
         patch("reach.api.activity.delete_activity_logs_batch", return_value=1):
        assert client.post("/api/v2/activity/logs/delete", json={"clear_all": True}).status_code == 200
        assert client.post("/api/v2/activity/logs/delete", json={"ids": ["fake-id"]}).status_code == 200

    with patch("reach.api.activity.get_activity_log_by_id", return_value={"id": "log1", "task_type": "crawler", "parameters": {"source": "infopark"}}), \
         patch("reach.api.activity._reconstruct_and_retry", return_value={"queued": False, "position": 0}):
        assert client.post("/api/v2/activity/logs/retry", json={"ids": ["log1"]}).status_code == 200


def test_v2_settings_routes():
    """Exercise all 10 `/api/v2/settings` endpoints safely."""
    orig_headless = get_setting("headless", "false")
    orig_hl_mode = get_setting("headless_mode", "false")
    orig_resume = get_setting("resume_path", "")
    test_resume = None
    try:
        s_resp = client.get("/api/v2/settings")
        assert s_resp.status_code == 200
        assert "headless" in s_resp.json()

        assert client.post("/api/v2/settings", json={"search_location": s_resp.json().get("search_location", "India")}).status_code == 200
        hl = client.post("/api/v2/settings/headless", json={"headless": False})
        assert hl.status_code == 200 and hl.json()["headless"] is False

        up = client.post(
            "/api/v2/settings/resume",
            files={"file": ("_contract_test_resume.pdf", io.BytesIO(b"%PDF-1.4\n"), "application/pdf")},
        )
        assert up.status_code == 200
        test_resume = up.json()["resume_path"]

        with patch.object(new_queue, "enqueue_task", side_effect=_fake_enqueue):
            assert client.post("/api/v2/settings/login/linkedin").status_code == 200
            assert client.post("/api/v2/settings/login/invalid_service").status_code == 400

        assert client.get("/api/v2/settings/dismissed-roles").status_code == 200
        assert client.get("/api/v2/settings/dismissed-roles/stats").status_code == 200

        with patch("reach.api.settings.add_dismissed_role", return_value={"id": "r1", "title": "Sales"}):
            assert client.post("/api/v2/settings/dismissed-roles", json={"title": "Sales"}).status_code == 200
        with patch("reach.api.settings.sync_dismissed_roles_from_posts", return_value=0):
            assert client.post("/api/v2/settings/dismissed-roles/sync").status_code == 200
        with patch("reach.api.settings.delete_dismissed_roles_batch", return_value=1):
            assert client.post("/api/v2/settings/dismissed-roles/delete", json={"ids": ["r1"]}).status_code == 200
    finally:
        import os
        if test_resume and os.path.exists(test_resume):
            os.remove(test_resume)
        set_setting("headless", str(orig_headless))
        set_setting("headless_mode", str(orig_hl_mode))
        set_setting("resume_path", str(orig_resume))


def test_v2_unmocked_enqueue_and_runner_registry():
    """Verify real TaskQueue.enqueue_task works unmocked across v2 routes and all runners exist."""
    import os
    from urllib.parse import quote_plus
    from reach.core.db import _pools
    from reach.core.queue import get_runner

    expected_runners = [
        "run_infopark_scraper",
        "run_linkedin_scraper",
        "run_linkedin_easy_apply_scraper",
        "run_indeed_apply_scraper",
        "run_scraper_by_source",
        "run_chatgpt_batch",
        "run_open_gmail_draft",
        "run_send_single_draft",
        "run_send_batch_drafts",
        "run_single_easy_apply",
        "run_batch_easy_apply",
        "run_single_indeed_apply",
        "run_batch_indeed_apply",
        "run_answer_pending_questions",
        "run_interactive_login",
    ]
    for rname in expected_runners:
        assert get_runner(rname) is not None, f"Missing runner registration: {rname}"

    schema_name = f"reach_test_v2q_{uuid.uuid4().hex[:8]}"
    base_url = os.getenv("DATABASE_URL", DEFAULT_DB_URL)
    sep = "&" if "?" in base_url else "?"
    iso_url = f"{base_url}{sep}options={quote_plus(f'-csearch_path={schema_name},public')}"
    orig_db_url = new_queue.db_url

    with get_connection(DEFAULT_DB_URL) as conn:
        with conn.cursor() as cur:
            cur.execute(f"CREATE SCHEMA IF NOT EXISTS {schema_name};")
            cur.execute(f"CREATE TABLE IF NOT EXISTS {schema_name}.tasks (LIKE public.tasks INCLUDING ALL);")
        conn.commit()

    try:
        new_queue.db_url = iso_url

        r_login = client.post("/api/v2/settings/login/linkedin")
        assert r_login.status_code == 200
        assert r_login.json()["task_id"]

        r_crawl = client.post("/api/v2/jobs/crawl", json={"source": "infopark"})
        assert r_crawl.status_code == 200
        assert r_crawl.json()["task_id"]

        r_aq = client.post("/api/v2/apply/questions/answer", json={"limit": 5})
        assert r_aq.status_code == 200
        assert r_aq.json()["task_id"]
    finally:
        new_queue.db_url = orig_db_url
        pool_obj = _pools.pop(iso_url, None)
        if pool_obj is not None:
            pool_obj.closeall()
        with get_connection(DEFAULT_DB_URL) as conn:
            with conn.cursor() as cur:
                cur.execute(f"DROP SCHEMA IF EXISTS {schema_name} CASCADE;")
            conn.commit()
