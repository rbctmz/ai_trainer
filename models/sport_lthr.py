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


def _valid_manual_event(value: object, event_id: object) -> bool:
    # Called after the evidence check, which also bounds very large integers.
    return type(event_id) is int and event_id > 0 and float(value).is_integer()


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
        if status in ("missing", "ambiguous", "invalid", "legacy") and slot.get("bpm") is None:
            return slot
        if status == "valid" and valid_lthr_evidence(
            slot.get("bpm"), slot.get("source"), slot.get("observed_at")
        ):
            if "manual_event_id" in slot or slot["source"].startswith("manual.lthr."):
                if slot["source"] != f"manual.lthr.{sport}" or not _valid_manual_event(
                    slot["bpm"], slot.get("manual_event_id")
                ):
                    return {"status": "invalid"}
            return slot
    return {"status": "invalid"}


def matches_lthr_target(proof: Mapping[str, Any], sport: object) -> bool:
    """Check that the frozen source, discipline and threshold agree."""
    if sport not in ("bike", "run", "swim") or proof.get("sport") != sport or proof.get("fallback"):
        return False
    if proof.get("source") == f"manual.lthr.{sport}":
        return (
            proof.get("policy_version") == SPORT_LTHR_RULE_VERSION
            and "profile_source" not in proof
            and valid_lthr_evidence(proof.get("value"), proof["source"], proof.get("observed_at"))
            and _valid_manual_event(proof["value"], proof.get("manual_event_id"))
        )
    return (
        proof.get("source") == f"athlete_profile.lthr_by_sport.{sport}"
        and "manual_event_id" not in proof
        and valid_lthr_evidence(
            proof.get("value"), proof.get("profile_source"), proof.get("observed_at")
        )
    )
