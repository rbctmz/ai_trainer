"""One-snapshot LTHR previews and conditional adoption via the #887 journal."""
from __future__ import annotations

from contextlib import closing
from datetime import timedelta
from hashlib import sha256
import json
from math import isfinite
import sqlite3
from typing import Any

from api.thresholds import change_threshold_in_transaction, read_thresholds, reject_threshold
from data.database import Database
from data.lthr_estimate_store import read_lthr_efforts
from data.threshold_override_store import DISCIPLINES, ThresholdOverrideStore
from models.lthr_history import HISTORY_DAYS, estimate_lthr
from services.snapshot_runtime import backup_boundary
from utils.athlete_time import athlete_local_date


def _snapshot(db: Database, conn: sqlite3.Connection, *, demo: bool) -> dict[str, Any]:
    today = athlete_local_date()
    first, last = today - timedelta(days=HISTORY_DAYS), today - timedelta(days=1)
    window = {"method": "history_v1", "from_date": first.isoformat(), "to_date": last.isoformat()}
    profile, ftp, thresholds = read_thresholds(db, conn)
    profile = profile or {}
    # The FTP planning context already excludes environment and built-in defaults.
    references = {
        "bike": (ftp["planning_value"], ftp["planning_source"]),
        "run": (profile.get("threshold_pace_seconds_per_km"), profile.get("threshold_pace_source")),
        "swim": (profile.get("swim_threshold_pace_seconds_per_100m"), profile.get("swim_threshold_pace_source")),
    }
    by_sport = read_lthr_efforts(conn, first, last)
    journal = ThresholdOverrideStore(conn)
    response: dict[str, Any] = dict(window)
    for sport in DISCIPLINES:
        reference, source = references[sport]
        if type(reference) not in (int, float) or not isfinite(reference) or reference <= 0:
            reference = None
        slot, observations = estimate_lthr(by_sport[sport], sport, as_of=today, reference=reference)
        threshold = thresholds["lthr_by_sport"][sport]
        slot["current"] = threshold["tss"]
        slot["token"] = None
        if slot["value"] is not None:
            if slot["value"] == threshold["manual_value"]:
                slot["reason"] = "already_manual"
            else:
                # A freshness check, not a credential. Include the last reset to
                # detect set/reset cycles even when the displayed number agrees.
                decision = {
                    **window, "demo": demo, "sport": sport, "preview": slot,
                    "reference": reference, "source": source if isinstance(source, str) else None,
                    "evidence": observations, "revision": journal.current("lthr", sport),
                    "ftp_revision": journal.current("ftp", "bike") if sport == "bike" else None,
                }
                encoded = json.dumps(decision, sort_keys=True, separators=(",", ":"), allow_nan=False)
                slot["token"] = sha256(encoded.encode()).hexdigest()
        response[sport] = slot
    return response


def read_lthr_estimates(db: Database, *, demo: bool) -> dict[str, Any]:
    """Read from local history without opening providers or persisting estimates."""
    with closing(db._connect()) as conn, conn:
        conn.execute("BEGIN")
        return _snapshot(db, conn, demo=demo)


@backup_boundary("user_command")
def apply_lthr_estimate(
    db: Database, sport: str, token: str, *, demo: bool,
) -> dict[str, Any] | None:
    """Recompute under the write lock. Only the server chooses the value."""
    with closing(db._connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        slot = _snapshot(db, conn, demo=demo)[sport]
        if not slot["token"] or slot["token"] != token:
            reject_threshold(db, "lthr", sport, "estimate", transaction=conn)
            return None
        return change_threshold_in_transaction(
            db, conn, "lthr", sport, value=slot["value"], from_estimate=True
        )
