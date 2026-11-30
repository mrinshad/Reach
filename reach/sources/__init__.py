"""Reach Sources Subsystem.

Houses autonomous crawlers and central source registry:
- Infopark: infopark_jobs
- LinkedIn Posts: linkedin_posts
- LinkedIn Jobs: linkedin_jobs (Easy Apply discovery)
- Indeed: indeed_jobs
- Registry: central scraper registry and dispatch
"""

from reach.sources.indeed import (
    build_indeed_search_url,
    extract_indeed_job_card_metadata,
    scrape_indeed_jobs,
)
from reach.sources.infopark import (
    INFOPARK_JOBS_URL,
    clean_html_to_text,
    fetch_html,
    parse_job_detail_page,
    parse_job_listings_page,
    scrape_infopark_jobs,
)
from reach.sources.linkedin_jobs import (
    build_easy_apply_search_url,
    extract_all_search_job_cards,
    extract_job_card_metadata as extract_linkedin_job_metadata,
    scrape_linkedin_jobs,
)
from reach.sources.linkedin_posts import (
    build_posts_search_url,
    extract_post_from_card,
    scrape_linkedin_posts,
)
from reach.sources.registry import (
    CRAWLER_REGISTRY,
    get_crawler,
    get_registered_scrapers,
    run_crawler,
)

__all__ = [
    # Infopark
    "INFOPARK_JOBS_URL",
    "fetch_html",
    "clean_html_to_text",
    "parse_job_detail_page",
    "parse_job_listings_page",
    "scrape_infopark_jobs",
    # LinkedIn Posts
    "build_posts_search_url",
    "extract_post_from_card",
    "scrape_linkedin_posts",
    # LinkedIn Jobs
    "build_easy_apply_search_url",
    "extract_all_search_job_cards",
    "extract_linkedin_job_metadata",
    "scrape_linkedin_jobs",
    # Indeed
    "build_indeed_search_url",
    "extract_indeed_job_card_metadata",
    "scrape_indeed_jobs",
    # Registry
    "CRAWLER_REGISTRY",
    "get_registered_scrapers",
    "get_crawler",
    "run_crawler",
]
