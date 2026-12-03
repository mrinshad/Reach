#!/usr/bin/env python3
"""Backward compatibility shim for LinkedIn posts search crawler.

Redirects directly to canonical implementation in reach.sources.linkedin_posts.
"""

import os
import sys

WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, WORKSPACE_ROOT)

from reach.screening.job_seeker import is_job_seeker_post
from reach.sources.linkedin_posts import (
    LINKEDIN_BASE,
    build_posts_search_url,
    expand_see_more_button,
    extract_post_from_card,
    get_max_cutoff_hours,
    is_posted_since_midnight,
    main,
    parse_post_hours_ago,
    scrape_linkedin_posts,
)

if __name__ == "__main__":
    main()
