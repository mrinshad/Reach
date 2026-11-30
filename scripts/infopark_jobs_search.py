#!/usr/bin/env python3
"""Backward compatibility shim for Infopark crawler.

Redirects directly to canonical implementation in reach.sources.infopark.
"""

import os
import sys

WORKSPACE_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if WORKSPACE_ROOT not in sys.path:
    sys.path.insert(0, WORKSPACE_ROOT)

from reach.sources.infopark import (
    INFOPARK_JOBS_URL,
    clean_html_to_text,
    fetch_html,
    main,
    parse_job_detail_page,
    parse_job_listings_page,
    scrape_infopark_jobs,
)

if __name__ == "__main__":
    main()
