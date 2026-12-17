"""Return the raw imported profile; fallbacks appear only in effective_thresholds."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from api.deps import get_database
from api.operational_state import build_operational_state
from data.database import Database
from data.data_processor import resolve_threshold_contexts
from models.threshold_drift import detect_threshold_drift

router = APIRouter(prefix="/api/athlete-profile", tags=["athlete-profile"])


def _threshold_payload(profile, ftp, auto, lthr):
    def pair(context):
        return {
            key: {"value": context[f"{key}_value"], "source": context[f"{key}_source"]}
            for key in ("tss", "planning")
        }

    return {
        "ftp": {
            "manual_value": ftp["manual_value"],
            "manual_at": ftp["manual_at"],
            "profile_value": ftp["profile_value"],
            "profile_synced_at": (profile or {}).get("synced_at"),
            **pair(ftp),
            "after_reset": pair(auto),
        },
        "lthr": pair(lthr),
    }


def effective_ftp(db):
    """Resolve the same FTP response as GET from one read snapshot."""
    conn = db._connect()
    try:
        conn.execute("BEGIN")
        profile = db._get_athlete_profile(conn)
        manual = db._get_manual_threshold_state(conn, "ftp", "bike")
        ftp = resolve_threshold_contexts(db, "ftp", profile=profile, manual_state=manual)
        auto = resolve_threshold_contexts(db, "ftp", profile=profile, manual_state=None)
        lthr = resolve_threshold_contexts(db, "lthr", profile=profile, manual_state=None)
        return _threshold_payload(profile, ftp, auto, lthr)["ftp"]
    finally:
        conn.rollback()
        conn.close()


@router.get("")
def athlete_profile(demo: bool = False, db: Database = Depends(get_database)) -> dict[str, Any]:
    conn = db._connect()
    try:
        conn.execute("BEGIN")
        profile = db._get_athlete_profile(conn)
        manual = db._get_manual_threshold_state(conn, "ftp", "bike")
        ftp = resolve_threshold_contexts(db, "ftp", profile=profile, manual_state=manual)
        auto = resolve_threshold_contexts(db, "ftp", profile=profile, manual_state=None)
        lthr = resolve_threshold_contexts(db, "lthr", profile=profile, manual_state=None)
    finally:
        conn.rollback()
        conn.close()

    thresholds = _threshold_payload(profile, ftp, auto, lthr)
    if not profile:
        return {
            "has_data": False,
            "profile": None,
            # #887 D15: drift can fire on a manual FTP without a snapshot.
            "warnings": detect_threshold_drift(db, contexts=ftp),
            "effective_thresholds": thresholds,
            "operational_state": build_operational_state(db, demo=demo, has_data=False),
        }

    return {
        "has_data": True,
        "profile": {
            "ftp": profile.get("ftp"),
            "weight_kg": profile.get("weight_kg"),
            "lthr": profile.get("lthr"),
            "threshold_pace_seconds_per_km": profile.get(
                "threshold_pace_seconds_per_km"
            ),
            "threshold_pace_source": profile.get("threshold_pace_source"),
            "threshold_pace_synced_at": profile.get(
                "threshold_pace_synced_at"
            ),
            "swim_threshold_pace_seconds_per_100m": profile.get(
                "swim_threshold_pace_seconds_per_100m"
            ),
            "swim_threshold_pace_source": profile.get(
                "swim_threshold_pace_source"
            ),
            "swim_threshold_pace_synced_at": profile.get(
                "swim_threshold_pace_synced_at"
            ),
            "source": profile.get("source"),
            "synced_at": profile.get("synced_at"),
        },
        "warnings": detect_threshold_drift(db, contexts=ftp),
        "effective_thresholds": thresholds,
        "operational_state": build_operational_state(
            db,
            demo=demo,
            has_data=True,
            latest_data_at=profile.get("synced_at"),
        ),
    }
