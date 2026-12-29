"""Return the raw imported profile; fallbacks appear only in effective_thresholds."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends

from api.deps import get_database
from api.operational_state import build_operational_state
from api.thresholds import read_thresholds
from data.database import Database
from models.threshold_drift import detect_threshold_drift

router = APIRouter(prefix="/api/athlete-profile", tags=["athlete-profile"])


@router.get("")
def athlete_profile(demo: bool = False, db: Database = Depends(get_database)) -> dict[str, Any]:
    conn = db._connect()
    try:
        conn.execute("BEGIN")
        profile, ftp, thresholds = read_thresholds(db, conn)
    finally:
        conn.rollback()
        conn.close()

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
            "lthr_by_sport": profile.get("lthr_by_sport"),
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
