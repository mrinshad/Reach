"""
Shim for backward compatibility. Settings store is managed by reach.core.config.
"""

from reach.core.config import (
    get_setting,
    set_setting,
    get_all_settings,
    seed_settings_if_needed as seed_default_settings,
)

__all__ = [
    "get_setting",
    "set_setting",
    "get_all_settings",
    "seed_default_settings",
]
