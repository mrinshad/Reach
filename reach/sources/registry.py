"""Reach Sources: Central Crawler Registry.

Registers and coordinates all 4 job discovery sources:
- Infopark Kochi (infopark)
- LinkedIn Hiring Posts (linkedin_posts / linkedin)
- LinkedIn Easy Apply Jobs (linkedin_jobs / easy_apply)
- Indeed Job Portal (indeed / indeed_jobs / indeed_apply)
"""

from typing import Any, Callable, Dict, List, Optional

from reach.sources.indeed import scrape_indeed_jobs
from reach.sources.infopark import scrape_infopark_jobs
from reach.sources.linkedin_jobs import scrape_linkedin_jobs
from reach.sources.linkedin_posts import scrape_linkedin_posts

CRAWLER_REGISTRY: Dict[str, Dict[str, Any]] = {
    "infopark": {
        "id": "infopark",
        "name": "Infopark Kochi",
        "icon": "🏢",
        "description": "Scrapes active IT company openings and recruiter emails from infopark.in",
        "handler": scrape_infopark_jobs,
        "aliases": ["infopark_kochi"],
    },
    "linkedin_posts": {
        "id": "linkedin_posts",
        "name": "LinkedIn Posts",
        "icon": "📝",
        "description": "Scrapes hiring posts via search query in persistent browser context",
        "handler": scrape_linkedin_posts,
        "aliases": ["linkedin", "posts"],
    },
    "linkedin_jobs": {
        "id": "linkedin_jobs",
        "name": "LinkedIn Easy Apply",
        "icon": "⚡",
        "description": "Scrapes linkedin.com/jobs with Easy Apply (f_AL=true) filter",
        "handler": scrape_linkedin_jobs,
        "aliases": ["easy_apply", "linkedin_apply"],
    },
    "indeed": {
        "id": "indeed",
        "name": "Indeed Apply",
        "icon": "🎯",
        "description": "Scrapes indeed.com with Easily apply filter & harvests recruiter emails",
        "handler": scrape_indeed_jobs,
        "aliases": ["indeed_jobs", "indeed_apply"],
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
        for s in CRAWLER_REGISTRY.values()
    ]


def get_crawler(source_id: str) -> Optional[Callable]:
    """Retrieve the crawler handler callable by source id or alias."""
    norm = (source_id or "").strip().lower()
    if norm in CRAWLER_REGISTRY:
        return CRAWLER_REGISTRY[norm]["handler"]
    for s in CRAWLER_REGISTRY.values():
        if norm in s.get("aliases", []):
            return s["handler"]
    return None


def run_crawler(source_id: str, **kwargs) -> Dict[str, Any]:
    """Dispatch and execute a crawler by source ID with arbitrary keyword arguments."""
    crawler = get_crawler(source_id)
    if not crawler:
        valid_sources = list(CRAWLER_REGISTRY.keys())
        raise ValueError(f"Unknown crawler source '{source_id}'. Supported sources: {valid_sources}")
    return crawler(**kwargs)


__all__ = [
    "CRAWLER_REGISTRY",
    "get_registered_scrapers",
    "get_crawler",
    "run_crawler",
]
