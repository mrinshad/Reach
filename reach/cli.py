"""
Reach Unified Command-Line Interface (reach/cli.py).

Subcommands:
  reach crawl <source>          Run or dry-run Infopark, LinkedIn Posts, LinkedIn Jobs, or Indeed crawler
  reach apply                   Run batch/single Easy Apply or Indeed SmartApply submissions
  reach pipeline                Run continuous ChatGPT generate -> validate -> Gmail send loop
  reach login <service>         Open headed shared Firefox profile to sign in (linkedin/gmail/chatgpt/indeed/all)
  reach answer-questions        Answer PENDING screening questions via DB-first ChatGPT workflow
  reach maintenance <task>      Run DB checks, stuck-task cleanup, question backfill, dismissed sync, or spam sync
"""

import argparse
import os
import re
import sys
from typing import Any, Dict, List, Optional

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if PROJECT_ROOT not in sys.path:
    sys.path.insert(0, PROJECT_ROOT)


def _normalize_crawl_source(raw: str) -> str:
    s = (raw or "").strip().lower()
    aliases = {
        "linkedin": "linkedin_posts",
        "linkedin_posts": "linkedin_posts",
        "easy_apply": "linkedin_jobs",
        "linkedin_jobs": "linkedin_jobs",
        "indeed": "indeed",
        "indeed_apply": "indeed",
        "indeed_jobs": "indeed",
        "infopark": "infopark",
    }
    return aliases.get(s, s)


def _env_int(name: str) -> Optional[int]:
    val = os.environ.get(name, "").strip()
    if not val:
        return None
    try:
        return int(val)
    except ValueError:
        return None


def cmd_crawl(args: argparse.Namespace) -> int:
    source = _normalize_crawl_source(args.source)
    if args.dry_run:
        os.environ["REACH_DRY_RUN"] = "1"

    query = args.query or os.environ.get("SCRAPER_QUERY") or os.environ.get("SCRAPER_SEARCH_QUERY")
    location = args.location or os.environ.get("SCRAPER_LOCATION")
    time_filter = args.time_filter or os.environ.get("SCRAPER_TIME_FILTER") or "24h"
    cycles = args.cycles if args.cycles is not None else _env_int("SCRAPER_CYCLES")
    max_jobs = args.max_jobs if args.max_jobs is not None else _env_int("SCRAPER_LIMIT")
    pacing = args.pacing or os.environ.get("SCRAPER_PACING") or "safe"

    if args.headless:
        headless: Optional[bool] = True
    elif args.headed:
        headless = False
    elif "HEADLESS" in os.environ:
        headless = os.environ["HEADLESS"].lower() in ("1", "true", "yes")
    else:
        headless = None

    if source not in ("infopark", "linkedin_posts", "linkedin_jobs", "indeed"):
        print(f"Unknown crawl source '{args.source}'. Expected: infopark, linkedin_posts, linkedin_jobs, indeed.")
        return 2

    if args.dry_run:
        print(
            f"[DRY RUN] Would crawl source='{source}' query={query!r} location={location!r} "
            f"time_filter={time_filter!r} cycles={cycles} max_jobs={max_jobs} pacing={pacing!r}"
        )
        return 0

    if source == "infopark":
        from reach.sources.infopark import scrape_infopark_jobs
        scrape_infopark_jobs(
            target_date=None if args.all_dates else args.date,
            max_pages=args.max_pages,
            stop_on_older_date=not args.all_dates,
        )
    elif source == "linkedin_posts":
        from reach.sources.linkedin_posts import scrape_linkedin_posts
        scrape_linkedin_posts(
            query=query,
            location=location,
            time_filter=time_filter,
            cycles=cycles,
            headless=headless,
        )
    elif source == "linkedin_jobs":
        from reach.sources.linkedin_jobs import scrape_linkedin_jobs
        scrape_linkedin_jobs(
            query=query,
            location=location,
            time_filter=time_filter,
            max_jobs=max_jobs,
            cycles=cycles,
            headless=headless,
            auto_apply=bool(args.auto_apply),
        )
    elif source == "indeed":
        from reach.sources.indeed import scrape_indeed_jobs
        scrape_indeed_jobs(
            keywords=query or "Full Stack Developer",
            location=location or "India",
            time_filter=time_filter,
            cycles=cycles or 8,
            max_jobs=max_jobs or 50,
            pacing=pacing,
            auto_apply=bool(args.auto_apply),
        )
    return 0


def cmd_apply(args: argparse.Namespace) -> int:
    if args.dry_run:
        os.environ["REACH_DRY_RUN"] = "1"

    from reach.core.db import get_connection
    route = "easy_apply" if args.platform == "easy_apply" else "indeed_apply"
    target_ids: List[str] = list(args.ids or [])

    if args.all_ready or args.all_screened:
        target_stage = "needs_answers" if args.all_screened else "new"
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id FROM posts WHERE route = %s AND COALESCE(stage, 'new') = %s ORDER BY created_at DESC LIMIT %s;",
                    (route, target_stage, args.limit or 50),
                )
                target_ids = [r[0] for r in cur.fetchall()]

    if args.dry_run:
        print(
            f"[DRY RUN] Would run '{args.platform}' apply for {len(target_ids)} job(s) "
            f"(pacing={args.pacing}, REACH_DRY_RUN={os.environ.get('REACH_DRY_RUN', '0')})."
        )
        return 0

    if not target_ids:
        print("No target jobs selected (pass --ids, --all-ready, or --all-screened).")
        return 0

    if args.platform == "easy_apply":
        from reach.apply.easy_apply import apply_to_batch_easy_apply_posts
        apply_to_batch_easy_apply_posts(target_ids, pacing=args.pacing)
    else:
        from reach.apply.indeed_apply import apply_to_batch_indeed_posts
        apply_to_batch_indeed_posts(target_ids, pacing=args.pacing)
    return 0


def cmd_pipeline(args: argparse.Namespace) -> int:
    if args.dry_run:
        os.environ["REACH_DRY_RUN"] = "1"

    from reach.core.db import get_connection
    from reach.outreach.limits import MAX_DAILY_SEND_LIMIT, get_emails_sent_today
    from reach.outreach.runners import run_chatgpt_batch, run_send_batch_drafts
    from reach.outreach.writer import is_valid_email_draft

    sent_today = get_emails_sent_today()
    remaining_quota = MAX_DAILY_SEND_LIMIT - sent_today

    def _fetch_chunk(limit: int):
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT id, generated_subject, generated_body
                    FROM posts
                    WHERE route = 'email' AND stage = 'drafted'
                      AND generated_body IS NOT NULL AND trim(generated_body) != ''
                    ORDER BY created_at DESC LIMIT %s;
                    """,
                    (limit,),
                )
                drafted = cur.fetchall()
                ready_ids = [
                    pid for pid, subj, body in drafted
                    if is_valid_email_draft(subj or "", body or "")[0]
                ]
                need_gen = max(0, limit - len(ready_ids))
                gen_ids: List[str] = []
                if need_gen > 0:
                    cur.execute(
                        """
                        SELECT id FROM posts
                        WHERE route = 'email' AND COALESCE(stage, 'new') = 'new'
                          AND (generated_body IS NULL OR trim(generated_body) = '')
                        ORDER BY created_at DESC LIMIT %s;
                        """,
                        (need_gen,),
                    )
                    gen_ids = [r[0] for r in cur.fetchall()]
                return ready_ids, gen_ids

    if args.dry_run:
        limit = min(args.chunk_size, max(1, remaining_quota))
        ready_ids, gen_ids = _fetch_chunk(limit)
        print(
            f"[DRY RUN] Pipeline quota={sent_today}/{MAX_DAILY_SEND_LIMIT} | "
            f"chunk_size={args.chunk_size} | ready_drafts={len(ready_ids)} | pending_generation={len(gen_ids)}"
        )
        return 0

    chunks_done = 0
    while True:
        sent_today = get_emails_sent_today()
        remaining = MAX_DAILY_SEND_LIMIT - sent_today
        if remaining <= 0:
            print(f"Daily Gmail limit reached ({sent_today}/{MAX_DAILY_SEND_LIMIT}).")
            break
        if args.max_chunks and chunks_done >= args.max_chunks:
            break

        ready_ids, gen_ids = _fetch_chunk(min(args.chunk_size, remaining))
        chunk_ids = ready_ids + gen_ids
        if not chunk_ids:
            print("Pipeline complete: no more email jobs waiting.")
            break

        if gen_ids:
            run_chatgpt_batch(gen_ids, force=False)

        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT id, generated_subject, generated_body FROM posts WHERE id = ANY(%s) AND stage = 'drafted';",
                    (chunk_ids,),
                )
                valid_ids = [
                    pid for pid, subj, body in cur.fetchall()
                    if is_valid_email_draft(subj or "", body or "")[0]
                ]
        if valid_ids:
            run_send_batch_drafts(valid_ids)
        chunks_done += 1
    return 0


def cmd_login(args: argparse.Namespace) -> int:
    from reach.track.health import run_interactive_login
    run_interactive_login(args.service)
    return 0


def cmd_answer_questions(args: argparse.Namespace) -> int:
    if args.dry_run:
        os.environ["REACH_DRY_RUN"] = "1"
    from reach.apply.question_bank import answer_pending_questions
    res = answer_pending_questions(
        limit=args.limit,
        headless=args.headless if args.headless else None,
        delay=args.delay,
        dry_run=args.dry_run,
        feed_then_answer=bool(args.feed_first),
    )
    print(f"Summary: total={res.get('total', 0)} answered={res.get('answered', 0)} "
          f"unreasonable={res.get('unreasonable', 0)} dont_know={res.get('dont_know', 0)}")
    return 0


def cmd_maintenance(args: argparse.Namespace) -> int:
    task = args.task
    if task == "db-check":
        from reach.core.db import check_stage_consistency, run_migrations
        applied = run_migrations()
        mismatches = check_stage_consistency()
        print(f"Migrations applied: {len(applied)} | Stage mismatches: {mismatches}")
        return 0 if mismatches == 0 else 1

    if task == "cleanup-stuck":
        from reach.track.activity import cleanup_orphaned_running_logs
        from reach.core.db import get_connection
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("UPDATE posts SET stage = 'new', status = 'DISCOVERED' WHERE status = 'GENERATING_EMAIL';")
                posts_fixed = cur.rowcount
            conn.commit()
        logs_fixed = cleanup_orphaned_running_logs(older_than_minutes=5)
        print(f"Cleaned stuck posts: {posts_fixed} | Orphaned running logs: {logs_fixed}")
        return 0

    if task == "sync-dismissed":
        from reach.screening.dismissed import sync_dismissed_roles_from_posts
        added = sync_dismissed_roles_from_posts()
        print(f"Dismissed roles synced: {added} new title(s).")
        return 0

    if task == "sync-spam":
        from reach.screening.spam import backfill_comment_bait_spam
        marked = backfill_comment_bait_spam()
        print(f"Comment-bait spam marked: {marked} post(s).")
        return 0

    if task == "backfill-questions":
        from reach.core.db import get_connection
        updated = 0
        with get_connection() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT logs FROM tasks WHERE logs IS NOT NULL ORDER BY created_at ASC;")
                q_map: Dict[str, str] = {}
                for (lines,) in cur.fetchall():
                    cur_url = None
                    for line in lines or []:
                        m_url = re.search(r"URL:\s*(https?://[^\s]+)", str(line))
                        if m_url:
                            cur_url = m_url.group(1).split("?")[0].rstrip("/")
                        m_q = re.search(r"Saved for Screening.*?:\s*(Questions:\s*.+)", str(line))
                        if m_q and cur_url:
                            q_map[cur_url] = m_q.group(1).strip()
                if not args.dry_run and q_map:
                    cur.execute("SELECT id, post_url FROM posts WHERE stage = 'needs_answers' AND (rejection_reason IS NULL OR rejection_reason NOT LIKE 'Questions:%');")
                    for pid, purl in cur.fetchall():
                        clean = (purl or "").split("?")[0].rstrip("/")
                        if clean in q_map:
                            cur.execute("UPDATE posts SET rejection_reason = %s WHERE id = %s;", (q_map[clean], pid))
                            updated += 1
                    conn.commit()
        print(f"Backfill screening questions complete: updated={updated} (dry_run={args.dry_run}).")
        return 0

    print(f"Unknown maintenance task: {task}")
    return 2


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="reach", description="Reach Automation CLI")
    sub = parser.add_subparsers(dest="command", required=True)

    # reach crawl
    p_crawl = sub.add_parser("crawl", help="Run a job crawler source")
    p_crawl.add_argument("source", help="infopark | linkedin_posts | linkedin_jobs | indeed")
    p_crawl.add_argument("--query", "-q", default=None)
    p_crawl.add_argument("--location", "-l", default=None)
    p_crawl.add_argument("--time-filter", "-t", default=None)
    p_crawl.add_argument("--cycles", "-c", type=int, default=None)
    p_crawl.add_argument("--max-jobs", "-m", type=int, default=None)
    p_crawl.add_argument("--pacing", default=None)
    p_crawl.add_argument("--headless", action="store_true")
    p_crawl.add_argument("--headed", action="store_true")
    p_crawl.add_argument("--auto-apply", action="store_true")
    p_crawl.add_argument("--date", default=None)
    p_crawl.add_argument("--max-pages", type=int, default=15)
    p_crawl.add_argument("--all-dates", action="store_true")
    p_crawl.add_argument("--dry-run", action="store_true")
    p_crawl.set_defaults(func=cmd_crawl)

    # reach apply
    p_apply = sub.add_parser("apply", help="Apply to queued Easy Apply or Indeed jobs")
    p_apply.add_argument("--platform", choices=["easy_apply", "indeed"], default="easy_apply")
    p_apply.add_argument("--ids", nargs="*", default=[])
    p_apply.add_argument("--all-ready", action="store_true")
    p_apply.add_argument("--all-screened", action="store_true")
    p_apply.add_argument("--limit", type=int, default=50)
    p_apply.add_argument("--pacing", choices=["safe", "slow", "normal"], default="safe")
    p_apply.add_argument("--dry-run", action="store_true")
    p_apply.set_defaults(func=cmd_apply)

    # reach pipeline
    p_pipe = sub.add_parser("pipeline", help="Run continuous ChatGPT -> Gmail outreach pipeline")
    p_pipe.add_argument("--chunk-size", type=int, default=10)
    p_pipe.add_argument("--max-chunks", type=int, default=None)
    p_pipe.add_argument("--dry-run", action="store_true")
    p_pipe.set_defaults(func=cmd_pipeline)

    # reach login
    p_login = sub.add_parser("login", help="Launch headed shared Firefox profile to sign in")
    p_login.add_argument("service", choices=["linkedin", "gmail", "chatgpt", "indeed", "all"])
    p_login.set_defaults(func=cmd_login)

    # reach answer-questions
    p_aq = sub.add_parser("answer-questions", help="Answer PENDING screening questions via ChatGPT")
    p_aq.add_argument("--limit", type=int, default=None)
    p_aq.add_argument("--delay", type=float, default=2.0)
    p_aq.add_argument("--headless", action="store_true")
    p_aq.add_argument("--feed-first", action="store_true")
    p_aq.add_argument("--dry-run", action="store_true")
    p_aq.set_defaults(func=cmd_answer_questions)

    # reach maintenance
    p_maint = sub.add_parser("maintenance", help="Run DB/maintenance utilities")
    p_maint.add_argument(
        "task",
        choices=["db-check", "cleanup-stuck", "backfill-questions", "sync-dismissed", "sync-spam"],
    )
    p_maint.add_argument("--dry-run", action="store_true")
    p_maint.set_defaults(func=cmd_maintenance)

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
