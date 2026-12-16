"""Manual FTP in historical consumers + drift (#887 M2).

Pins D7/D15/R6 behavior: on database reopen the repair path applies the
manual value only inside its proven window (never today's manual to older
rows), provider-link load survives local recalculation, the Garmin batch
resolves per-activity, bike HR pairs see the manual-at-start value, and the
drift detector compares against effective FTP with its 10%/30-day filter
intact.
"""
from __future__ import annotations

import pytest

from data.database import Database
from models.threshold_drift import detect_threshold_drift
from services.bike_hr_pairs import record_bike_hr_pair
from services.sync import _resolve_batch_activity_ftp


pytestmark = pytest.mark.smoke


def _insert_event(db, action, value, effective_at):
    conn = db._connect()
    try:
        conn.execute(
            "INSERT INTO manual_threshold_events "
            "(field, discipline, action, value, unit, effective_at) "
            "VALUES ('ftp', 'bike', ?, ?, 'W', ?)",
            (action, value, effective_at),
        )
        conn.commit()
    finally:
        conn.close()


def _seed_bike_activity(db, activity_id="act-1", *, started_at_utc, tss=90.0,
                        method="intervals_icu_provider_fallback",
                        provider_tss=90.0):
    db.save_activities(
        [
            {
                "activity_id": activity_id,
                "date": str(started_at_utc)[:10],
                "started_at_utc": started_at_utc,
                "sport": "cycling",
                "duration_minutes": 60,
                "moving_duration_minutes": 60,
                "normalized_power": 200.0,
                "avg_power": 200.0,
                "tss": tss,
                "tss_method": method,
                "source_tss": provider_tss,
                "tss_ftp_used": None,
            }
        ]
    )
    if provider_tss is not None:
        conn = db._connect()
        try:
            conn.execute(
                "INSERT INTO activity_provider_links "
                "(canonical_activity_id, provider, provider_activity_id, "
                "provider_tss, match_status) VALUES (?, 'intervals', ?, ?, 'matched')",
                (activity_id, f"ext-{activity_id}", provider_tss),
            )
            conn.commit()
        finally:
            conn.close()


def _activity_row(db, activity_id="act-1"):
    conn = db._connect()
    conn.row_factory = __import__("sqlite3").Row
    try:
        row = conn.execute(
            "SELECT tss, tss_method, tss_ftp_used FROM activities "
            "WHERE activity_id = ?",
            (activity_id,),
        ).fetchone()
        return dict(row)
    finally:
        conn.close()


def _provider_load(db, activity_id="act-1"):
    conn = db._connect()
    try:
        row = conn.execute(
            "SELECT provider_tss FROM activity_provider_links "
            "WHERE canonical_activity_id = ?",
            (activity_id,),
        ).fetchone()
        return row[0] if row else None
    finally:
        conn.close()


def _profile(db, ftp=240.0):
    db.save_athlete_profile({"ftp": ftp, "lthr": 160.0, "source": "intervals_icu"})


def test_reopen_after_manual_set_does_not_rewrite_older_activity(tmp_path):
    path = str(tmp_path / "repair.db")
    db = Database(path)
    _profile(db, ftp=240.0)
    _seed_bike_activity(db, started_at_utc="2026-07-10T10:00:00Z")
    _insert_event(db, "set", 255, "2026-07-11 08:00:00")
    del db

    reopened = Database(path)
    row = _activity_row(reopened)
    assert row["tss_ftp_used"] == 240.0
    assert row["tss"] == pytest.approx(69.4)  # 60 min @200W with FTP 240


def test_reopen_applies_manual_inside_window_and_is_stable(tmp_path):
    path = str(tmp_path / "repair2.db")
    db = Database(path)
    _profile(db, ftp=240.0)
    _seed_bike_activity(db, started_at_utc="2026-07-10T10:00:00Z")
    _insert_event(db, "set", 255, "2026-07-09 08:00:00")
    _insert_event(db, "reset", None, "2026-07-12 08:00:00")
    del db

    reopened = Database(path)
    row = _activity_row(reopened)
    assert row["tss_ftp_used"] == 255.0
    assert row["tss"] == pytest.approx(61.5)
    assert _provider_load(reopened) == 90.0

    again = Database(path)
    assert _activity_row(again) == row


def test_reopen_stored_midnight_start_is_unproven(tmp_path):
    path = str(tmp_path / "repair3.db")
    db = Database(path)
    _profile(db, ftp=240.0)
    _seed_bike_activity(db, started_at_utc="2026-07-10T00:00:00Z")
    _insert_event(db, "set", 255, "2026-07-09 08:00:00")
    del db

    reopened = Database(path)
    assert _activity_row(reopened)["tss_ftp_used"] == 240.0


def test_batch_ftp_raw_garmin_start_and_fallbacks(tmp_path):
    db = Database(str(tmp_path / "batch.db"))
    _profile(db, ftp=240.0)
    _insert_event(db, "set", 255, "2026-07-09 08:00:00")
    _insert_event(db, "reset", None, "2026-07-12 08:00:00")

    inside = _resolve_batch_activity_ftp(
        db, {"startTimeGMT": "2026-07-10T10:00:00Z"}, auto_ftp=240.0
    )
    assert inside == 255.0

    # Genuine raw midnight is proven (time present in the raw value).
    midnight = _resolve_batch_activity_ftp(
        db, {"startTimeGMT": "2026-07-10T00:00:00Z"}, auto_ftp=240.0
    )
    assert midnight == 255.0

    # Date-only raw start proves nothing.
    date_only = _resolve_batch_activity_ftp(
        db, {"startTimeGMT": "2026-07-10"}, auto_ftp=240.0
    )
    assert date_only == 240.0

    # No raw start in the dict: the batch value was normalized this run, so
    # a stored-form midnight here is a genuine proven midnight (date-only
    # starts became None in _started_at_utc). Stored semantics with the
    # midnight guard apply to repair/pairs reading old rows, not the batch.
    stored_midnight = _resolve_batch_activity_ftp(
        db, {"started_at_utc": "2026-07-10T00:00:00Z"}, auto_ftp=240.0
    )
    assert stored_midnight == 255.0

    after_reset = _resolve_batch_activity_ftp(
        db, {"startTimeGMT": "2026-07-13T10:00:00Z"}, auto_ftp=240.0
    )
    assert after_reset == 240.0


def test_bike_hr_pair_uses_manual_at_start(tmp_path):
    db = Database(str(tmp_path / "pairs.db"))
    _profile(db, ftp=240.0)
    _insert_event(db, "set", 255, "2026-07-09 08:00:00")
    row = {
        "activity_id": "pair-1",
        "date": "2026-07-10",
        "started_at_utc": "2026-07-10T10:00:00Z",
        "sport": "cycling",
        "moving_duration_minutes": 60,
        "avg_hr": 140,
        "normalized_power": 200,
        "avg_power": 190,
    }
    assert record_bike_hr_pair(db, row) is True

    conn = db._connect()
    try:
        got = conn.execute(
            "SELECT ftp_on_date, ftp_verified FROM bike_hr_quality_pairs "
            "WHERE activity_id = 'pair-1'"
        ).fetchone()
    finally:
        conn.close()
    assert got == (255.0, 1)


def _drift_db(tmp_path, name, used_values):
    db = Database(str(tmp_path / name))
    db.record_manual_threshold("ftp", "bike", 250)
    from datetime import datetime, timedelta

    activities = []
    for index, used in enumerate(used_values):
        day = (datetime.now() - timedelta(days=index + 1)).strftime("%Y-%m-%d")
        activities.append(
            {
                "activity_id": f"drift-{index}",
                "date": day,
                "sport": "cycling",
                "duration_minutes": 60,
                "tss": 60.0,
                "tss_ftp_used": used,
            }
        )
    if activities:
        db.save_activities(activities)
    return db


def test_drift_filter_intact_with_manual_without_profile(tmp_path):
    # Manual 250, no profile snapshot: <10% stays silent, >=10% warns.
    assert detect_threshold_drift(_drift_db(tmp_path, "d1.db", [250.0])) == []
    assert detect_threshold_drift(_drift_db(tmp_path, "d2.db", [260.0])) == []
    warnings = detect_threshold_drift(_drift_db(tmp_path, "d3.db", [275.0]))
    assert len(warnings) == 1 and warnings[0]["source_value"] == 250.0
    warnings = detect_threshold_drift(_drift_db(tmp_path, "d4.db", [300.0]))
    assert len(warnings) == 1 and warnings[0]["used_value"] == 300.0
    assert detect_threshold_drift(_drift_db(tmp_path, "d5.db", [])) == []


# --- review #889 round 1 regressions ----------------------------------------


def test_started_at_utc_preserves_time_presence():
    from data.data_processor import ActivityProcessor

    assert ActivityProcessor._started_at_utc({"startTimeGMT": "2026-07-10"}) is None
    assert ActivityProcessor._started_at_utc(
        {"startTimeGMT": "2026-07-10T00:00:00Z"}
    ) == "2026-07-10T00:00:00Z"
    assert ActivityProcessor._started_at_utc(
        {"startTimeGMT": "2026-07-10T08:30:00Z"}
    ) == "2026-07-10T08:30:00Z"


def test_garmin_full_path_start_forms_through_reopens(tmp_path):
    from services.sync import _sync_activities

    cases = [
        # (raw start, expected ftp, expected tss, pair ftp, pair verified)
        ("2026-07-10T00:00:00Z", 255.0, 61.5, 255.0, 1),
        ("2026-07-10", 240.0, 69.4, 240.0, 0),
        ("2026-07-10T08:30:00Z", 255.0, 61.5, 255.0, 1),
    ]
    for index, (raw_start, exp_ftp, exp_tss, pair_ftp, pair_verified) in enumerate(cases):
        path = str(tmp_path / f"full{index}.db")
        db = Database(path)
        _profile(db, ftp=240.0)
        conn = db._connect()
        conn.execute(
            "UPDATE athlete_profile SET synced_at = '2026-07-01 08:00:00'"
        )
        conn.commit()
        conn.close()
        _insert_event(db, "set", 255, "2026-07-09 08:00:00")
        _insert_event(db, "reset", None, "2026-07-12 08:00:00")

        result = _sync_activities(
            db,
            [
                {
                    "activityId": f"full-{index}",
                    "startTimeLocal": raw_start,
                    "startTimeGMT": raw_start,
                    "activityType": {"typeKey": "cycling"},
                    "duration": 3600,
                    "movingDuration": 3600,
                    "distance": 30000,
                    "averageHR": 140,
                    "normPower": 200,
                    "avgPower": 190,
                }
            ],
        )
        assert result["new"] == 1, raw_start

        for _round in range(3):  # import + two reopens must agree
            row = _activity_row(db, f"full-{index}")
            assert row["tss_ftp_used"] == exp_ftp, (raw_start, _round)
            assert row["tss"] == pytest.approx(exp_tss), (raw_start, _round)
            conn = db._connect()
            try:
                pair = conn.execute(
                    "SELECT ftp_on_date, ftp_verified FROM bike_hr_quality_pairs "
                    "WHERE activity_id = ?",
                    (f"full-{index}",),
                ).fetchone()
            finally:
                conn.close()
            assert pair == (pair_ftp, pair_verified), (raw_start, _round)
            db = Database(path)


def test_drift_warns_for_env_or_builtin_source(tmp_path):
    from config.settings import Settings

    db = Database(str(tmp_path / "drift_env.db"))
    used = float(Settings.USER_FTP) * 1.2
    from datetime import datetime, timedelta

    recent = (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d")
    db.save_activities(
        [
            {
                "activity_id": "drift-env-1",
                "date": recent,
                "sport": "cycling",
                "duration_minutes": 60,
                "tss": 60.0,
                "tss_ftp_used": used,
            }
        ]
    )
    warnings = detect_threshold_drift(db)
    assert len(warnings) == 1
    assert warnings[0]["source_value"] == float(Settings.USER_FTP)


def test_legacy_pair_verified_flag_corrected_on_open(tmp_path):
    """Review #889 delta R2: pairs written by older code with an invented
    midnight keep ftp_verified=1 across reopen; opening the DB must fix the
    flag (legacy rows have started_at_proven=NULL) without any re-sync."""
    path = str(tmp_path / "legacy_pair.db")
    db = Database(path)
    _profile(db, ftp=240.0)
    conn = db._connect()
    conn.execute("UPDATE athlete_profile SET synced_at = '2026-07-01 08:00:00'")
    conn.commit()
    conn.close()

    # Legacy midnight activity (flag NULL) with a stale verified pair.
    _seed_bike_activity(
        db, "legacy-midnight", started_at_utc="2026-07-10T00:00:00Z"
    )
    # Legacy proven-time activity (flag NULL, real time) keeps verified=1.
    _seed_bike_activity(
        db, "legacy-timed", started_at_utc="2026-07-10T08:30:00Z"
    )
    conn = db._connect()
    try:
        for activity_id in ("legacy-midnight", "legacy-timed"):
            conn.execute(
                "INSERT INTO bike_hr_quality_pairs "
                "(activity_id, date, sport, moving_minutes, avg_hr, "
                "normalized_power, ftp_on_date, ftp_verified) "
                "VALUES (?, '2026-07-10', 'cycling', 60, 140, 200, 240, 1)",
                (activity_id,),
            )
        conn.commit()
    finally:
        conn.close()
    del db

    for _round in range(2):
        reopened = Database(path)
        pairs = {p["activity_id"]: p for p in reopened.get_bike_hr_pairs()}
        assert pairs["legacy-midnight"]["ftp_verified"] == 0
        assert pairs["legacy-midnight"]["ftp_on_date"] == 240.0
        assert pairs["legacy-timed"]["ftp_verified"] == 1
        assert pairs["legacy-timed"]["ftp_on_date"] == 240.0


def test_legacy_integer_activity_ids_repair_pairs_on_open(tmp_path):
    import sqlite3

    path = str(tmp_path / "legacy_integer_pairs.db")
    with sqlite3.connect(path) as conn:
        conn.execute(
            "CREATE TABLE activities(activity_id INTEGER, date TEXT, sport TEXT, tss REAL)"
        )
    db = Database(path)
    _profile(db, ftp=240.0)
    with db._connect() as conn:
        conn.execute("UPDATE athlete_profile SET synced_at = '2026-07-01 08:00:00'")
    for activity_id, start in ((0, "2026-07-10T00:00:00Z"),
                               (222, "2026-07-10T08:30:00Z")):
        _seed_bike_activity(db, activity_id, started_at_utc=start, provider_tss=None)
    # First repair establishes the expected TSS before simulating legacy pairs.
    db = Database(path)
    before = {activity_id: _activity_row(db, activity_id) for activity_id in (0, 222)}
    with db._connect() as conn:
        for activity_id in ("0", "222"):
            conn.execute(
                "INSERT INTO bike_hr_quality_pairs "
                "(activity_id, date, sport, moving_minutes, avg_hr, "
                "normalized_power, ftp_on_date, ftp_verified) "
                "VALUES (?, '2026-07-10', 'cycling', 60, 140, 200, 240, 1)",
                (activity_id,),
            )
    for _ in range(2):
        db = Database(path)
        pairs = {p["activity_id"]: p for p in db.get_bike_hr_pairs()}
        assert (pairs["0"]["ftp_on_date"], pairs["0"]["ftp_verified"]) == (240, 0)
        assert (pairs["222"]["ftp_on_date"], pairs["222"]["ftp_verified"]) == (240, 1)
        assert {activity_id: _activity_row(db, activity_id) for activity_id in (0, 222)} == before
        assert before[0]["tss_ftp_used"] == 240
        assert before[0]["tss"] == pytest.approx(69.4)
