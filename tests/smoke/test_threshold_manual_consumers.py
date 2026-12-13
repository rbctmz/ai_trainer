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

    # No raw start: stored form applies, midnight-normalized stays unproven.
    stored_midnight = _resolve_batch_activity_ftp(
        db, {"started_at_utc": "2026-07-10T00:00:00Z"}, auto_ftp=240.0
    )
    assert stored_midnight == 240.0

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
