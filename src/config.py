"""
Shim for backward compatibility. All configuration is managed by reach.core.config.
"""

from reach.core.config import (
    CONFIG_FILE,
    DEFAULT_SETTINGS as DEFAULT_CONFIG,
    load_config,
    save_config,
    is_headless,
    get_setting,
    set_setting,
)

__all__ = [
    "CONFIG_FILE",
    "DEFAULT_CONFIG",
    "load_config",
    "save_config",
    "is_headless",
    "get_setting",
    "set_setting",
]
