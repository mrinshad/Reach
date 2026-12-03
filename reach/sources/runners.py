"""
Source Crawler Task Runners & Registry Dispatch (reach/sources/runners.py).
Manages subprocess execution with inactivity watchdog and routes crawl triggers
for Infopark, LinkedIn Posts, LinkedIn Easy Apply, and Indeed Apply.
"""

import json
import os
import subprocess
import sys
import threading
import time
from typing import Any, Dict, List, Optional

from reach.core.config import is_headless
from reach.core.queue import new_queue as task_manager, register_runner

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def run_scraper_subprocess_with_timeout(
    task_name: str,
    script_path: str,
    inactivity_timeout_seconds: float = 90.0,
    finish_message: str = "Scraping finished successfully.",
    extra_env: Optional[Dict[str, str]] = None,
    cwd: Optional[str] = None,
):
    """Execute a scraping script in a subprocess monitored with an inactivity watchdog."""
    task_manager.start_task(task_name, total_items=1)
    try:
        task_manager.log(f"Starting {task_name} (inactivity timeout: {int(inactivity_timeout_seconds)}s)...")

        env = os.environ.copy()
        if extra_env:
            env.update({k: str(v) for k, v in extra_env.items() if v is not None})

        proc = subprocess.Popen(
            [sys.executable, "-u", script_path],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            env=env,
            cwd=cwd or PROJECT_ROOT,
        )
        task_manager.set_active_proc(proc)

        last_activity = [time.time()]
        timed_out = [False]
        completed = threading.Event()

        def inactivity_watchdog():
            while not completed.is_set():
                time.sleep(1.0)
                if completed.is_set():
                    break
                if task_manager.is_paused():
                    last_activity[0] = time.time()
                    continue
                elapsed = time.time() - last_activity[0]
                if elapsed >= inactivity_timeout_seconds:
                    timed_out[0] = True
                    task_manager.log(
                        f"⏱️ [Inactivity Timeout] No scraping progress for {int(elapsed)}s "
                        f"(limit: {int(inactivity_timeout_seconds)}s)."
                    )
                    try:
                        proc.terminate()
                        time.sleep(1.5)
                        if proc.poll() is None:
                            proc.kill()
                    except Exception:
                        pass
                    break

        watchdog_thread = threading.Thread(target=inactivity_watchdog, daemon=True)
        watchdog_thread.start()

        parsed_stats = None
        for line in proc.stdout:
            task_manager.check_pause()
            if task_manager.is_cancel_requested():
                break
            last_activity[0] = time.time()
            cleaned = line.rstrip()
            if cleaned:
                if "__CRAWL_STATS__:" in cleaned:
                    try:
                        raw_json = cleaned.split("__CRAWL_STATS__:", 1)[1].strip()
                        parsed_stats = json.loads(raw_json)
                    except Exception:
                        pass
                else:
                    task_manager.log(cleaned)

        completed.set()
        proc.wait()
        task_manager.clear_active_proc()

        if task_manager.is_cancel_requested():
            task_manager.log(f"🛑 {task_name} was stopped upon user request.")
            return

        if timed_out[0]:
            task_manager.finish_task(
                f"{task_name} closed after 90s inactivity timeout. Scraped posts saved.",
                crawl_stats=parsed_stats,
            )
        elif proc.returncode == 0:
            if parsed_stats:
                if parsed_stats.get("applied", 0) > 0:
                    custom_msg = (
                        f"Finished: {parsed_stats.get('total_crawled', 0)} jobs found — "
                        f"{parsed_stats.get('applied', 0)} applied, "
                        f"{parsed_stats.get('requires_questionnaire', 0)} screening questions, "
                        f"{parsed_stats.get('ready_in_queue', 0)} ready in queue."
                    )
                elif "ready_in_queue" in parsed_stats:
                    custom_msg = f"Collection complete: {parsed_stats.get('ready_in_queue', 0)} jobs collected & ready to apply."
                else:
                    custom_msg = (
                        f"Crawling complete: {parsed_stats.get('total_crawled', 0)} crawled, "
                        f"{parsed_stats.get('newly_added', 0)} newly added, "
                        f"{parsed_stats.get('skipped_already_added', 0)} skipped (already in DB)."
                    )
                task_manager.finish_task(custom_msg, crawl_stats=parsed_stats)
            else:
                task_manager.finish_task(finish_message)
        else:
            task_manager.fail_task(f"{task_name} exited with code {proc.returncode}")
    except Exception as e:
        task_manager.clear_active_proc()
        if not task_manager.is_cancel_requested():
            task_manager.fail_task(str(e))


def run_infopark_scraper():
    """Run the Infopark Jobs Scraper via subprocess with 90-second inactivity timeout."""
    script_path = os.path.join(PROJECT_ROOT, "scripts", "infopark_jobs_search.py")
    run_scraper_subprocess_with_timeout(
        task_name="Infopark Jobs Scraper",
        script_path=script_path,
        inactivity_timeout_seconds=90.0,
        finish_message="Infopark jobs scraping finished successfully.",
    )


def run_linkedin_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
):
    """Run the LinkedIn Posts Scraper via subprocess with 90-second inactivity timeout."""
    script_path = os.path.join(PROJECT_ROOT, "scripts", "linkedin_posts_search.py")
    task_label = f"LinkedIn Posts Scraper ({location.strip()})" if (location and location.strip()) else "LinkedIn Posts Scraper"

    extra_env: Dict[str, str] = {"HEADLESS": "true" if is_headless() else "false"}
    if query:
        extra_env["SCRAPER_QUERY"] = query.strip()
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=90.0,
        finish_message="LinkedIn scraping finished successfully.",
        extra_env=extra_env,
    )


def run_linkedin_easy_apply_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    pacing: Optional[str] = None,
    max_jobs: Optional[int] = None,
):
    """Run the LinkedIn Job Portal & Easy Apply crawler via subprocess with 180s inactivity watchdog."""
    script_path = os.path.join(PROJECT_ROOT, "scripts", "linkedin_job_search.py")
    task_label = f"LinkedIn Easy Apply Collector ({location.strip()})" if (location and location.strip()) else "LinkedIn Easy Apply Collector"
    limit_val = max_jobs if (max_jobs and max_jobs > 0) else 50
    extra_env = {
        "SCRAPER_SOURCE": "dashboard",
        "SCRAPER_LIMIT": str(limit_val),
        "HEADLESS": "true" if is_headless() else "false",
        "SCRAPER_SEARCH_QUERY": query.strip() if (query and query.strip()) else "",
    }
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)
    if pacing:
        extra_env["SCRAPER_PACING"] = str(pacing)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=180.0,
        finish_message="LinkedIn Easy Apply crawling finished successfully.",
        extra_env=extra_env,
    )


def run_indeed_apply_scraper(
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    pacing: Optional[str] = None,
    max_jobs: Optional[int] = None,
):
    """Run Indeed Job Search & Indeed Apply crawler via subprocess with 180s inactivity watchdog."""
    script_path = os.path.join(PROJECT_ROOT, "scripts", "indeed_job_search.py")
    task_label = f"Indeed Apply Collector ({location.strip()})" if (location and location.strip()) else "Indeed Apply Collector"
    limit_val = max_jobs if (max_jobs and max_jobs > 0) else 50
    extra_env = {
        "SCRAPER_SOURCE": "dashboard",
        "SCRAPER_LIMIT": str(limit_val),
        "HEADLESS": "true" if is_headless() else "false",
        "SCRAPER_SEARCH_QUERY": query.strip() if (query and query.strip()) else "",
    }
    if location:
        extra_env["SCRAPER_LOCATION"] = location.strip()
    if time_filter:
        extra_env["SCRAPER_TIME_FILTER"] = time_filter.strip()
    if cycles:
        extra_env["SCRAPER_CYCLES"] = str(cycles)
    if pacing:
        extra_env["SCRAPER_PACING"] = str(pacing)

    run_scraper_subprocess_with_timeout(
        task_name=task_label,
        script_path=script_path,
        inactivity_timeout_seconds=180.0,
        finish_message="Indeed Apply crawling and in-stream JD harvesting finished successfully.",
        extra_env=extra_env,
    )


SCRAPER_REGISTRY: Dict[str, Dict[str, Any]] = {
    "linkedin": {
        "id": "linkedin",
        "name": "LinkedIn Posts",
        "icon": "💼",
        "description": "Scrapes hiring posts via search query in headed Firefox",
        "runner": run_linkedin_scraper,
    },
    "linkedin_jobs": {
        "id": "linkedin_jobs",
        "name": "LinkedIn Easy Apply",
        "icon": "⚡",
        "description": "Scrapes linkedin.com/jobs with Easy Apply (f_AL=true) and submits applications",
        "runner": run_linkedin_easy_apply_scraper,
    },
    "indeed_jobs": {
        "id": "indeed_jobs",
        "name": "Indeed Apply",
        "icon": "🎯",
        "description": "Scrapes indeed.com with Easily apply filter, harvests JD recruiter emails & submits applications",
        "runner": run_indeed_apply_scraper,
    },
    "infopark": {
        "id": "infopark",
        "name": "Infopark Kochi",
        "icon": "🏢",
        "description": "Scrapes active IT company openings and recruiter emails from infopark.in",
        "runner": run_infopark_scraper,
    },
}


def get_registered_scrapers() -> List[Dict[str, str]]:
    """Return public metadata of all registered website scrapers."""
    return [
        {
            "id": s["id"],
            "name": s["name"],
            "icon": s["icon"],
            "description": s["description"],
        }
        for s in SCRAPER_REGISTRY.values()
    ]


def run_scraper_by_source(
    source_id: str,
    query: Optional[str] = None,
    location: Optional[str] = None,
    time_filter: Optional[str] = None,
    cycles: Optional[int] = None,
    max_jobs: Optional[int] = None,
):
    """Dispatch and run a scraper background task by source ID."""
    source_lower = (source_id or "linkedin").strip().lower()
    scraper = SCRAPER_REGISTRY.get(source_lower)
    if not scraper:
        valid_sources = list(SCRAPER_REGISTRY.keys())
        raise ValueError(f"Unknown scraper source '{source_id}'. Supported sources: {valid_sources}")

    if source_lower == "linkedin":
        run_linkedin_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles)
    elif source_lower in ("linkedin_jobs", "easy_apply"):
        run_linkedin_easy_apply_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles, max_jobs=max_jobs)
    elif source_lower in ("indeed_jobs", "indeed", "indeed_apply"):
        run_indeed_apply_scraper(query=query, location=location, time_filter=time_filter, cycles=cycles, max_jobs=max_jobs)
    else:
        scraper["runner"]()


register_runner("run_linkedin_scraper", run_linkedin_scraper)
register_runner("run_infopark_scraper", run_infopark_scraper)
register_runner("run_linkedin_easy_apply_scraper", run_linkedin_easy_apply_scraper)
register_runner("run_indeed_apply_scraper", run_indeed_apply_scraper)
