"""Per-sport manual LTHR reaches local HR consumers without rewriting history."""
from __future__ import annotations

from contextlib import closing

import pytest

from data.database import Database
from services.bike_hr_pairs import record_bike_hr_pair
from services import sync
from utils.product_semantics import normalize_sport_key

pytestmark = pytest.mark.smoke


def _slot(status: str, bpm: int | None):
    return {"status": status, "bpm": bpm}


def _profile(db: Database, *, bike=155, run=175, swim=145, scalar=155):
    slots = {
        sport: _slot("valid", bpm) if bpm is not None else _slot("missing", None)
        for sport, bpm in (("bike", bike), ("run", run), ("swim", swim))
    }
    db.save_athlete_profile(
        {"lthr": scalar, "lthr_by_sport": slots, "source": "intervals_icu"}
    )


def _manual_event(db, sport: str, action: str, value, effective_at: str):
    with closing(db._connect()) as conn, conn:
        conn.execute(
            "INSERT INTO manual_threshold_events "
            "(field, discipline, action, value, unit, effective_at) "
            "VALUES ('lthr', ?, ?, ?, 'bpm', ?)",
            (sport, action, value, effective_at),
        )


def _save_hr_activity(db: Database, activity_id: str, sport: str, *, start: str, tss: float | None):
    db.save_activities(
        [
            {
                "activity_id": activity_id,
                "date": start[:10],
                "started_at_utc": start,
                "started_at_proven": 1,
                "sport": sport,
                "duration_minutes": 60,
                "moving_duration_minutes": 60,
                "avg_hr": 140,
                "avg_power": None,
                "normalized_power": None,
                "distance_km": None,
                "tss": tss,
                "tss_method": f"hr_tss_{normalize_sport_key(sport)}",
                "source_tss": None,
            }
        ]
    )


def _activity_load(db: Database, activity_id: str):
    with closing(db._connect()) as conn, conn:
        row = conn.execute(
            "SELECT tss, tss_method FROM activities WHERE activity_id = ?",
            (activity_id,),
        ).fetchone()
    return tuple(row)


def test_garmin_batch_uses_historical_manual_then_own_sport_profile(tmp_path):
    db = Database(str(tmp_path / "lthr-batch.db"))
    _profile(db)
    _manual_event(db, "run", "set", 185, "2026-07-09 08:00:00")
    _manual_event(db, "run", "reset", None, "2026-07-12 08:00:00")

    def activity(sport: str, start: str):
        return {"sport": sport, "started_at_utc": start, "started_at_proven": 1}

    assert sync._resolve_batch_activity_lthr(
        db, activity("run", "2026-07-10T10:00:00Z"), db.get_athlete_profile()
    ) == 185
    assert sync._resolve_batch_activity_lthr(
        db, activity("run", "2026-07-13T10:00:00Z"), db.get_athlete_profile()
    ) == 175
    assert sync._resolve_batch_activity_lthr(
        db, activity("swim", "2026-07-10T10:00:00Z"), db.get_athlete_profile()
    ) == 145


def test_reopen_applies_manual_only_inside_proven_hr_window_and_stays_stable(tmp_path):
    path = str(tmp_path / "lthr-repair.db")
    db = Database(path)
    _profile(db)
    # 60 min at 140 bpm with LTHR 155: the pre-M7 saved bike HR TSS.
    _save_hr_activity(db, "bike", "cycling", start="2026-07-10T10:00:00Z", tss=81.6)
    # 60 min at 140 bpm with LTHR 175: a previously calculated run TSS.
    _save_hr_activity(db, "run", "running", start="2026-07-10T10:00:00Z", tss=64.0)
    _manual_event(db, "bike", "set", 165, "2026-07-09 08:00:00")
    _manual_event(db, "run", "set", 185, "2026-07-09 08:00:00")
    _manual_event(db, "run", "reset", None, "2026-07-11 08:00:00")
    del db

    reopened = Database(path)
    bike = _activity_load(reopened, "bike")
    run = _activity_load(reopened, "run")
    assert bike == (pytest.approx(72.0), "hr_tss_bike")
    assert run == (pytest.approx(57.3), "hr_tss_run")
    assert _activity_load(Database(path), "bike") == bike
    assert _activity_load(Database(path), "run") == run


def test_reopen_does_not_revalue_saved_hr_load_outside_manual_window(tmp_path):
    path = str(tmp_path / "lthr-frozen-history.db")
    db = Database(path)
    _profile(db, run=175, scalar=155)
    _save_hr_activity(db, "run", "running", start="2026-07-10T10:00:00Z", tss=64.0)
    _profile(db, run=185, scalar=155)
    del db

    reopened = Database(path)
    assert _activity_load(reopened, "run") == (64.0, "hr_tss_run")


def test_bike_hr_pair_uses_manual_lthr_at_proven_start(tmp_path):
    db = Database(str(tmp_path / "lthr-bike-pair.db"))
    _profile(db)
    _manual_event(db, "bike", "set", 165, "2026-07-09 08:00:00")
    row = {
        "activity_id": "bike-pair",
        "date": "2026-07-10",
        "started_at_utc": "2026-07-10T10:00:00Z",
        "started_at_proven": 1,
        "sport": "cycling",
        "moving_duration_minutes": 60,
        "avg_hr": 140,
        "avg_power": 200,
        "normalized_power": 200,
    }
    assert record_bike_hr_pair(db, row)
    pair = next(pair for pair in db.get_bike_hr_pairs() if pair["activity_id"] == "bike-pair")
    assert pair["lthr"] == 165


@pytest.mark.parametrize("sport,raw_sport,auto,manual", [
    ("bike", "indoor_cycling", 155, 165),
    ("run", "trail_running", 175, 185),
    ("swim", "lap_swimming", 145, 150),
])
def test_garmin_batch_and_repair_agree_at_both_boundaries(
    tmp_path, monkeypatch, sport, raw_sport, auto, manual
):
    path = str(tmp_path / "import.db")
    db = Database(path)
    _profile(db)
    _manual_event(db, sport, "set", manual, "2026-07-10 00:00:00")
    _manual_event(db, sport, "reset", None, "2026-07-11 00:00:00")
    _manual_event(db, sport, "set", 200, "2026-07-12 00:00:00")
    cases = [
        ("2026-07-09T23:59:59Z", auto),
        ("2026-07-10T00:00:00Z", manual),
        ("2026-07-10T23:59:59Z", manual),
        ("2026-07-11T00:00:00Z", auto),
        ("2026-07-10", auto),
        (None, auto),
    ]
    payload = [
        {
            "activityId": f"act-{i}",
            "activityType": {"typeKey": raw_sport},
            "startTimeGMT": raw,
            "startTimeLocal": "2026-07-10T10:00:00",
            "duration": 3600, "movingDuration": 3600,
            "averageHR": 140, "activityTrainingLoad": 90,
        }
        for i, (raw, _) in enumerate(cases)
    ]
    warnings = []
    assert sync._sync_activities(db, payload, warnings=warnings)["new"] == len(cases), warnings
    assert not warnings
    for attempt in range(3):
        if attempt:
            db = Database(path)
        for i, (raw, bpm) in enumerate(cases):
            expected = round((140 / bpm) ** 2 * 100, 1)
            assert _activity_load(db, f"act-{i}") == (expected, f"hr_tss_{sport}"), (attempt, raw)
        with closing(db._connect()) as conn:
            assert conn.execute(
                "SELECT COUNT(*) FROM activity_provider_links WHERE provider_tss = 90"
            ).fetchone()[0] == len(cases)
        if not attempt:
            # A fresh import may affect future calculations only.
            _profile(db, bike=190, run=195, swim=192, scalar=190)
            monkeypatch.setattr(Database, "get_manual_threshold_at", lambda *args: pytest.fail("row lookup"))


def test_reopen_repairs_unknown_starts_and_missing_tss_from_automatic_sport(tmp_path):
    path = str(tmp_path / "missing.db")
    db = Database(path)
    _profile(db)
    _manual_event(db, "run", "set", 185, "2026-07-09 08:00:00")
    for key in ("legacy", "unknown", "proven"):
        _save_hr_activity(db, key, "running", start="2026-07-10T00:00:00Z", tss=None)
    with closing(db._connect()) as conn, conn:
        conn.execute("UPDATE activities SET started_at_proven = NULL WHERE activity_id = 'legacy'")
        conn.execute("UPDATE activities SET started_at_proven = 0 WHERE activity_id = 'unknown'")
    for _ in range(2):
        reopened = Database(path)
        assert _activity_load(reopened, "legacy") == (64.0, "hr_tss_run")
        assert _activity_load(reopened, "unknown") == (64.0, "hr_tss_run")
        assert _activity_load(reopened, "proven") == (57.3, "hr_tss_run")


def test_lthr_does_not_displace_power_zones_css_or_provider_and_repairs_pairs(tmp_path):
    path = str(tmp_path / "priority.db")
    db = Database(path)
    db.save_athlete_profile({
        "lthr": 155, "ftp": 250, "source": "intervals_icu",
        "swim_threshold_pace_seconds_per_100m": 100,
    })
    for sport in ("bike", "run", "swim"):
        _manual_event(db, sport, "set", 165, "2026-07-09 08:00:00")
    cases = [
        ("cycling", {"avgPower": 200}, "power_tss_bike"),
        ("running", {"hrTimeInZone_3": 3600}, "hr_zone_tss_run"),
        ("lap_swimming", {"distance": 3000}, "pace_tss_swim"),
    ]
    activities = [
        {
            "activityId": sport, "activityType": {"typeKey": sport},
            "startTimeGMT": "2026-07-10T00:00:00Z",
            "duration": 3600, "averageHR": 140, "trainingLoad": 90, **payload,
        } for sport, payload, _ in cases
    ]
    assert sync._sync_activities(db, activities)["new"] == 3
    assert db.get_bike_hr_pairs()[0]["lthr"] == 165
    with closing(db._connect()) as conn, conn:
        conn.execute("UPDATE bike_hr_quality_pairs SET lthr = 155")
    for _ in range(2):
        reopened = Database(path)
        assert reopened.get_bike_hr_pairs()[0]["lthr"] == 165
        for sport, _, method in cases:
            assert _activity_load(reopened, sport)[1] == method
        assert _activity_load(reopened, "cycling")[0] == 64.0


@pytest.mark.parametrize("start, expected", [
    ("2026-07-10T00:00:00Z", 57.3), ("2026-07-10", 64.0), (None, 64.0),
])
def test_intervals_provider_value_survives_local_lthr_repair(tmp_path, start, expected):
    from services.activity_ingest import ingest_provider_activity, normalize_provider_activity

    path = str(tmp_path / "intervals.db")
    db = Database(path)
    _profile(db)
    _manual_event(db, "run", "set", 185, "2026-07-10 00:00:00")
    _manual_event(db, "run", "reset", None, "2026-07-11 00:00:00")
    candidate = normalize_provider_activity({
        "id": "i770", "type": "Run", "start_date": start,
        "start_date_local": "2026-07-10T11:00:00", "moving_time": 3600,
        "average_heartrate": 140, "icu_training_load": 90,
    }, "intervals")
    key = ingest_provider_activity(db, candidate, primary_source="intervals")["canonical_activity_id"]
    assert _activity_load(db, key) == (90, "intervals_icu_provider_fallback")
    for _ in range(2):
        reopened = Database(path)
        assert _activity_load(reopened, key) == (expected, "hr_tss_run")
        with closing(reopened._connect()) as conn:
            assert conn.execute(
                "SELECT provider_tss FROM activity_provider_links WHERE canonical_activity_id = ?",
                (key,),
            ).fetchone() == (90,)
