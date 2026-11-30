"""Backward compatibility shim for experience extractor.

Redirects directly to canonical implementation in reach.screening.experience.
"""

from reach.screening.experience import (
    extract_experience,
    extract_phone_numbers,
    _classify,
    _build_result,
)

__all__ = [
    "extract_experience",
    "extract_phone_numbers",
    "_classify",
    "_build_result",
]
