"""Reach Core Configuration & Settings Engine.

The database `settings` table is the single source of truth.
On first run, settings are seeded from config.json and settings.seeded is marked true.
Subsequent edits to config.json have no effect.
`headless` and `headless_mode` are merged into a single `headless` key.
"""

import json
import os
from pathlib import Path
from typing import Any, Dict, Optional

from reach.core.db import get_connection, DEFAULT_DB_URL

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
CONFIG_FILE = PROJECT_ROOT / "config.json"

DEFAULT_SETTINGS: Dict[str, Any] = {
    "resume_path": "resumes/Test_Resume.pdf",
    "search_query": "Full stack developer",
    "search_location": "",
    "headless": "false",
    "chatgpt_url": "https://chatgpt.com/g/g-p-example/c/example-chat-id",
    "chatgpt_question_url": "https://chatgpt.com/g/g-p-6a6af7de9a388191ba79d3cb135d6bc6-important/c/6a8fb276-b04c-83ee-92e1-89ef66d86bcd",
    "pacing_min_seconds": "6",
    "pacing_max_seconds": "12",
    "easy_apply_cycles": "8",
    "crawler_cycles": "8",
    "status_sync_interval": "3",
}


def get_setting(key: str, default: Optional[str] = None, db_url: Optional[str] = None) -> Optional[str]:
    """Retrieve a setting value from the database. Maps headless_mode to headless."""
    effective_key = "headless" if key == "headless_mode" else key
    try:
        with get_connection(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT value FROM settings WHERE key = %s LIMIT 1;", (effective_key,))
                row = cur.fetchone()
                if row and row[0] is not None:
                    return str(row[0])
    except Exception as e:
        print(f"Warning: Could not get db setting '{effective_key}': {e}")
    return default


def set_setting(key: str, value: Any, db_url: Optional[str] = None) -> None:
    """Persist a setting into the database settings table. Normalizes headless_mode to headless."""
    effective_key = "headless" if key == "headless_mode" else key
    str_value = "true" if value is True else ("false" if value is False else str(value))

    with get_connection(db_url) as conn:
        with conn.cursor() as cur:
            cur.execute("""
                INSERT INTO settings (key, value, updated_at)
                VALUES (%s, %s, CURRENT_TIMESTAMP)
                ON CONFLICT (key) DO UPDATE SET
                    value = EXCLUDED.value,
                    updated_at = CURRENT_TIMESTAMP;
            """, (effective_key, str_value))
        conn.commit()


def get_all_settings(db_url: Optional[str] = None) -> Dict[str, str]:
    """Retrieve all settings from the database, ensuring headless compatibility."""
    results = {}
    try:
        with get_connection(db_url) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT key, value FROM settings;")
                for k, v in cur.fetchall():
                    results[k] = v
    except Exception as e:
        print(f"Warning: Could not fetch all db settings: {e}")

    # Ensure headless and headless_mode are consistent
    headless_val = results.get("headless", results.get("headless_mode", "false"))
    results["headless"] = headless_val
    results["headless_mode"] = headless_val
    return results


def seed_settings_if_needed(db_url: Optional[str] = None) -> None:
    """
    Seed settings into the database if settings.seeded != 'true'.
    Reads initial values from config.json (or DEFAULT_SETTINGS), then sets settings.seeded = true.
    Once seeded, config.json is completely ignored.
    """
    if get_setting("settings.seeded", db_url=db_url) == "true":
        return

    # Gather seed values starting from defaults
    seed_data = DEFAULT_SETTINGS.copy()
    if CONFIG_FILE.exists():
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                disk_cfg = json.load(f)
                for k, v in disk_cfg.items():
                    if k in ("headless", "headless_mode"):
                        val_bool = v is True or str(v).lower() in ("true", "1", "yes")
                        seed_data["headless"] = "true" if val_bool else "false"
                    else:
                        seed_data[k] = str(v)
        except Exception as e:
            print(f"Warning: Failed reading config.json during seed: {e}")

    # Write each default to database only if key is not already present
    existing = get_all_settings(db_url)
    for k, v in seed_data.items():
        if k not in existing:
            set_setting(k, v, db_url=db_url)

    # Mark as seeded
    set_setting("settings.seeded", "true", db_url=db_url)
    print("✓ Database settings seeded successfully. Database is now the single source of truth.")


def is_headless(db_url: Optional[str] = None) -> bool:
    """Return whether browser automation should run in headless mode."""
    val = get_setting("headless", default="false", db_url=db_url)
    return str(val).lower() in ("true", "1", "yes")


def load_config() -> Dict[str, Any]:
    """Compatibility wrapper returning merged dictionary for legacy callers."""
    all_s = get_all_settings()
    config_keys = [
        "chatgpt_question_url",
        "chatgpt_url",
        "crawler_cycles",
        "easy_apply_cycles",
        "headless",
        "headless_mode",
        "pacing_max_seconds",
        "pacing_min_seconds",
        "resume_path",
        "search_location",
        "search_query",
        "status_sync_interval",
    ]
    res = {}
    for k in config_keys:
        val = all_s.get(k, DEFAULT_SETTINGS.get(k))
        if k in ("headless", "headless_mode"):
            res[k] = str(val).lower() in ("true", "1", "yes")
        elif k in ("pacing_min_seconds", "pacing_max_seconds", "easy_apply_cycles", "crawler_cycles", "status_sync_interval"):
            try:
                res[k] = int(val)
            except (ValueError, TypeError):
                res[k] = int(DEFAULT_SETTINGS.get(k, 1))
        else:
            res[k] = str(val) if val is not None else ""
    return res


def save_config(new_config: Dict[str, Any]) -> Dict[str, Any]:
    """Compatibility wrapper saving into database settings table."""
    for k, v in new_config.items():
        set_setting(k, v)
    return load_config()
