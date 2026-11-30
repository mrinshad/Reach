"""
PostgreSQL Connection & Database Initialization Module.
"""

import os
import psycopg2

def _load_env_file():
    root_dir = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    env_file = os.path.join(root_dir, ".env")
    if os.path.exists(env_file):
        try:
            with open(env_file, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line and not line.startswith("#") and "=" in line:
                        k, v = line.split("=", 1)
                        k = k.strip()
                        v = v.strip().strip("'\"")
                        if k not in os.environ:
                            os.environ[k] = v
        except Exception:
            pass

_load_env_file()

_current_user = os.getenv("USER", "postgres")
DEFAULT_DB_URL = os.getenv("DATABASE_URL", f"postgresql://{_current_user}@localhost:5432/linkedin_scrapper")


def get_connection(db_url: str = DEFAULT_DB_URL):
    """Return a psycopg2 connection to PostgreSQL."""
    return psycopg2.connect(db_url)


# Alias for backward compatibility
get_db_connection = get_connection


def init_db(db_url: str = DEFAULT_DB_URL):
    """Run migrations and seed default data."""
    from reach.core.db import run_migrations
    run_migrations(db_url)

    from src.db.settings import seed_default_settings
    seed_default_settings(db_url)
    from src.db.question_bank import init_question_bank
    init_question_bank(db_url)
    from src.db.dismissed_roles import init_dismissed_roles
    init_dismissed_roles(db_url)
    print("✓ PostgreSQL database initialized (tables: posts, settings, activity_logs, screening_questions, dismissed_roles).")
