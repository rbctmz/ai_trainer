"""Shared validation for sport-specific LTHR values."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any, Mapping

# Bound to preview freshness independently of unrelated session identities.
SPORT_LTHR_RULE_VERSION = "sport_lthr_v1"


def valid_lthr_bpm(value: object) -> bool:
    """Return whether value is a finite JSON number in the supported range."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    if isinstance(value, int):
        return 1 <= value <= 250
    return math.isfinite(value) and 1 <= value <= 250


def valid_lthr_evidence(bpm: object, source: object, observed_at: object) -> bool:
    """Require the original source and observation instant as well as a value."""
    if not valid_lthr_bpm(bpm) or not isinstance(source, str) or not source.strip():
        return False
    if not isinstance(observed_at, str) or observed_at[10:11] not in (" ", "T"):
        return False
    try:
        datetime.fromisoformat(observed_at)
    except ValueError:
        return False
    return True


def sport_lthr(snapshot: Mapping[str, Any], sport: str) -> Mapping[str, Any]:
    """Fail closed on a malformed slot, including missing provenance."""
    slots = snapshot.get("lthr_by_sport")
    if slots is None:
        return {"status": "legacy" if snapshot.get("lthr") is not None else "missing"}
    slot = slots.get(sport) if isinstance(slots, Mapping) else None
    if slot is None:
        return {"status": "missing"}
    if isinstance(slot, Mapping):
        status = slot.get("status")
        if status in ("missing", "ambiguous", "invalid") and slot.get("bpm") is None:
            return slot
        if status == "valid" and valid_lthr_evidence(
            slot.get("bpm"), slot.get("source"), slot.get("observed_at")
        ):
            return slot
    return {"status": "invalid"}


def matches_lthr_target(proof: Mapping[str, Any], sport: object) -> bool:
    """Check that the frozen source, discipline and threshold agree."""
    return (
        sport in ("bike", "run", "swim")
        and proof.get("sport") == sport
        and proof.get("source") == f"athlete_profile.lthr_by_sport.{sport}"
        and not proof.get("fallback")
        and valid_lthr_evidence(
            proof.get("value"), proof.get("profile_source"), proof.get("observed_at")
        )
    )
