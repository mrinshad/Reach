"""Reach Screening: Job-Seeker Detector.

Detects whether a post is written by a job seeker looking for work,
rather than an employer or recruiter hiring for a role.
"""

import re
from typing import List

# Patterns indicating a job seeker rather than a recruiter/hiring manager
JOB_SEEKER_PATTERNS: List[str] = [
    r"#opentowork",
    r"open\s+to\s+work",
    r"actively\s+looking\s+for\s+(a\s+)?(job|role|opportunity|opportunities)",
    r"looking\s+for\s+(a\s+)?new\s+(role|job|opportunity|position)",
    r"seeking\s+(a\s+)?(new\s+)?(job|role|opportunity|position)",
    r"immediate\s+joiner",
    r"hire\s+me",
    r"please\s+(refer|share|support)\s+my\s+resume",
    r"looking\s+for\s+referral",
]


def is_job_seeker_post(text: str) -> bool:
    """Detect if the post author is seeking a job."""
    if not text:
        return False
    lower_text = text.lower()
    return any(re.search(p, lower_text) for p in JOB_SEEKER_PATTERNS)


__all__ = [
    "JOB_SEEKER_PATTERNS",
    "is_job_seeker_post",
]
