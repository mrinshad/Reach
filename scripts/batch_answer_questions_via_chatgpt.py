#!/usr/bin/env python3
"""
Batch Screening Question Answering via ChatGPT
(scripts/batch_answer_questions_via_chatgpt.py)

Thin CLI wrapper delegating to reach.apply.question_bank.answer_pending_questions().
"""

import argparse
import os
import sys
from typing import Optional

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from reach.apply.question_bank import answer_pending_questions, fetch_pending_questions


def run_batch_answering(
    limit: Optional[int] = None,
    headless: bool = False,
    delay: float = 2.0,
    dry_run: bool = False,
):
    print("=" * 70)
    print("🤖 Batch Screening Question Answering via ChatGPT")
    print("=" * 70)
    res = answer_pending_questions(
        limit=limit,
        headless=headless,
        delay=delay,
        dry_run=dry_run,
    )
    print("\n" + "=" * 70)
    print("📊 Batch Answering Run Summary:")
    print(f"  • Total Processed:         {res.get('total', 0)}")
    print(f"  • Successfully Answered:   {res.get('answered', 0)}")
    print(f"  • Marked Unreasonable/WTF: {res.get('unreasonable', 0)}")
    print(f"  • ChatGPT Doesn't Know:    {res.get('dont_know', 0)} (left PENDING)")
    print(f"  • Failures / Timeouts:     {res.get('failed', 0)}")
    print("=" * 70)
    return res


def main():
    parser = argparse.ArgumentParser(description="Batch answer pending screening questions using custom ChatGPT.")
    parser.add_argument("--limit", type=int, default=None, help="Max number of pending questions to process")
    parser.add_argument("--headless", action="store_true", default=False, help="Run browser in headless mode")
    parser.add_argument("--delay", type=float, default=2.0, help="Delay in seconds between questions (default: 2.0)")
    parser.add_argument("--dry-run", action="store_true", default=False, help="List pending questions without running ChatGPT")
    args = parser.parse_args()

    run_batch_answering(
        limit=args.limit,
        headless=args.headless,
        delay=args.delay,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
