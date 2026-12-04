"""
Apply Task Runners (reach/apply/runners.py).
Dispatches single and batch LinkedIn Easy Apply and Indeed Apply tasks within TaskQueue.
"""

from typing import List, Optional

from reach.apply.easy_apply import (
    apply_to_batch_easy_apply_posts,
    apply_to_single_easy_apply_post,
)
from reach.apply.indeed_apply import (
    apply_to_batch_indeed_posts,
    apply_to_single_indeed_post,
)
from reach.apply.question_bank import answer_pending_questions
from reach.core.queue import new_queue as task_manager, register_runner
from reach.core.posts import get_post_by_id


def run_single_easy_apply(post_id: str):
    """Run Easy Apply submission for a single job post in Firefox."""
    post = get_post_by_id(post_id)
    title = (post.get("author_headline") if post else None) or f"Job #{post_id[:8]}"
    company = (post.get("author_name") if post else None) or "Company"
    task_manager.start_task(f"Easy Apply — {title} @ {company}", total_items=1, short_name="Easy Apply", snippet=company)
    try:
        result = apply_to_single_easy_apply_post(post_id, task_manager=task_manager)
        status = (result or {}).get("status")
        detail = (result or {}).get("detail", "")
        if status == "APPLIED":
            task_manager.finish_task(f"Application successfully submitted for {title} @ {company}!")
        elif status == "NOT_FOUND":
            task_manager.finish_task(f"Position closed ({detail}). Marked as Closed / Not Found.")
        elif status == "REQUIRES_QUESTIONNAIRE":
            task_manager.finish_task(f"Custom questionnaire detected for {title}. Saved for screening.")
        elif status == "RATE_LIMITED":
            task_manager.fail_task(f"LinkedIn safeguard pause: {detail}")
        else:
            task_manager.finish_task(f"Easy Apply completed for {title}: {detail}")
    except Exception as e:
        task_manager.fail_task(str(e))


def run_batch_easy_apply(post_ids: List[str], pacing: str = "safe"):
    """Run sequential batch Easy Apply submissions in Firefox using Question Bank answers."""
    return apply_to_batch_easy_apply_posts(post_ids, pacing=pacing, task_manager=task_manager)


def run_single_indeed_apply(post_id: str):
    """Run Indeed Apply submission for a single job post in Firefox."""
    post = get_post_by_id(post_id)
    title = (post.get("author_headline") if post else None) or f"Job #{post_id[:8]}"
    company = (post.get("author_name") if post else None) or "Company"
    task_manager.start_task(f"Indeed Apply — {title} @ {company}", total_items=1, short_name="Indeed Apply", snippet=company)
    try:
        result = apply_to_single_indeed_post(post_id, task_manager=task_manager)
        status = (result or {}).get("status")
        detail = (result or {}).get("detail", "")
        if status == "APPLIED":
            task_manager.finish_task(f"Indeed application successfully submitted for {title} @ {company}!")
        elif status == "NOT_FOUND":
            task_manager.finish_task(f"Position closed or not eligible ({detail}).")
        elif status == "REQUIRES_QUESTIONNAIRE":
            task_manager.finish_task(f"Custom screening questions encountered for {title}. Saved to Question Bank.")
        else:
            task_manager.finish_task(f"Indeed Apply completed for {title}: {detail}")
    except Exception as e:
        task_manager.fail_task(str(e))


def run_batch_indeed_apply(post_ids: List[str], pacing: str = "safe"):
    """Run sequential batch Indeed Apply submissions in Firefox using Question Bank answers."""
    try:
        return apply_to_batch_indeed_posts(post_ids, pacing=pacing, task_manager=task_manager)
    except Exception as e:
        task_manager.fail_task(str(e))
        raise


def run_answer_pending_questions(
    limit: Optional[int] = None,
    delay: float = 2.0,
    headless: Optional[bool] = None,
    feed_then_answer: bool = False,
):
    """Run DB-first ChatGPT answering for PENDING screening questions."""
    return answer_pending_questions(
        limit=limit,
        headless=headless,
        delay=delay,
        feed_then_answer=feed_then_answer,
        task_manager=task_manager,
    )


register_runner("run_single_easy_apply", run_single_easy_apply)
register_runner("run_batch_easy_apply", run_batch_easy_apply)
register_runner("run_single_indeed_apply", run_single_indeed_apply)
register_runner("run_batch_indeed_apply", run_batch_indeed_apply)
register_runner("run_answer_pending_questions", run_answer_pending_questions)
