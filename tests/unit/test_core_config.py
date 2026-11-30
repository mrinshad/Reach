import json
import pytest
from reach.core.config import (
    CONFIG_FILE,
    get_setting,
    set_setting,
    get_all_settings,
    seed_settings_if_needed,
    is_headless,
    load_config,
    save_config,
)

def test_seed_and_ignore_config_json():
    # 1. Ensure settings are seeded
    seed_settings_if_needed()
    assert get_setting("settings.seeded") == "true"
    
    # 2. Set an explicit value in DB
    original_db_val = get_setting("search_query")
    set_setting("search_query", "Unique DB Query 999")
    assert get_setting("search_query") == "Unique DB Query 999"
    
    # 3. Simulate editing config.json on disk
    original_content = None
    if CONFIG_FILE.exists():
        original_content = CONFIG_FILE.read_text(encoding="utf-8")
        
    try:
        dummy_data = {"search_query": "Disk Query Ignored"}
        with open(CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(dummy_data, f)
            
        # Verify DB is the only store: get_setting and load_config still return DB value
        assert get_setting("search_query") == "Unique DB Query 999"
        cfg = load_config()
        assert cfg.get("search_query") == "Unique DB Query 999"
    finally:
        # Restore config.json and restore original DB setting
        if original_content is not None:
            CONFIG_FILE.write_text(original_content, encoding="utf-8")
        if original_db_val is not None:
            set_setting("search_query", original_db_val)

def test_headless_mode_merging():
    # Setting headless updates both headless and headless_mode views
    set_setting("headless", "true")
    assert is_headless() is True
    assert get_setting("headless") == "true"
    assert get_setting("headless_mode") == "true"
    
    # Setting headless_mode writes into headless
    set_setting("headless_mode", "false")
    assert is_headless() is False
    assert get_setting("headless") == "false"
    assert get_setting("headless_mode") == "false"

def test_settings_modal_save_contract():
    saved = save_config({"search_query": "Staff Python Engineer", "headless": False})
    assert saved["search_query"] == "Staff Python Engineer"
    assert saved["headless"] is False
    assert get_setting("search_query") == "Staff Python Engineer"
    assert get_setting("headless") == "false"
