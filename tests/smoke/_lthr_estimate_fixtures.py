"""Synthetic, independent observations shared by HTTP and contract scenarios (#953)."""
from datetime import date, timedelta

from data.database import Database
from services.intervals_icu import normalize_athlete_profile
from utils.athlete_time import athlete_local_date

EXPECTED = {"bike": 153, "run": 164, "swim": 141}


def profile(run: int = 170) -> dict:
    imported = normalize_athlete_profile({"sportSettings": [
        {"types": ["Ride"], "eFTPSupported": True, "ftp": 240, "lthr": 158},
        {"types": ["Run"], "lthr": run},
        {"types": ["Swim"], "lthr": 145},
    ]})
    return {
        **imported, "source": "intervals_icu",
        "threshold_pace_seconds_per_km": 300, "threshold_pace_source": "intervals_icu",
        "swim_threshold_pace_seconds_per_100m": 120, "swim_threshold_pace_source": "intervals_icu",
    }


def efforts(today: date) -> list[dict]:
    rows = []
    for sport, minutes, km, pair in (
        ("cycling", 50, 25, [151, 155]),
        ("running", 50, 10, [162, 165]),
        ("swimming", 40, 2, [139, 143]),
    ):
        for index, bpm in enumerate(pair):
            day = today - timedelta(days=2 + 7 * index)
            rows.append({
                "activity_id": f"private-{sport}-{index}",
                "activity_name": "secret-activity-name",
                "description": "private-comments",
                "date": day.isoformat(), "started_at_utc": f"{day}T08:10:00Z",
                "started_at_proven": 1, "sport": sport, "duration_minutes": minutes,
                "moving_duration_minutes": minutes, "distance_km": km,
                "avg_hr": bpm, "max_hr": bpm + 9,
                "avg_power": 240 if sport == "cycling" else None,
            })
    return rows


def seed_estimates(db: Database, today: date | None = None) -> None:
    db.save_athlete_profile(profile())
    db.save_activities(efforts(today or athlete_local_date()))
