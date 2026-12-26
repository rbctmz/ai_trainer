"""Shared validation for sport-specific LTHR values."""
from __future__ import annotations

import math


def valid_lthr_bpm(value: object) -> bool:
    """Return whether value is a finite JSON number in the supported range."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, int):
        return 1 <= value <= 250
    return math.isfinite(value) and 1 <= value <= 250
