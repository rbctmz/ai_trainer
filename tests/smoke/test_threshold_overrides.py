"""Manual threshold journal + resolver (issue #887, M1).

Pins the domain slice before any write API exists: append-only
``manual_threshold_events`` journal, current-state derivation, the three
resolver regimes (current / historical / unknown_start), same-value
idempotency against the *manual* value only, and legacy TSS numbers with an
empty journal.
"""
from __future__ import annotations

import os
import sqlite3

import pytest

from config.settings import Settings
from data.data_processor import (
    parse_proven_start_instant,
    resolve_athlete_tss_profile,
    resolve_historical_manual_threshold,
    resolve_threshold_contexts,
)
from data.database import Database
from data.threshold_override_store import (
    ThresholdOverrideStore,
    create_manual_threshold_events_table,
)


pytestmark = pytest.mark.smoke


def _db(tmp_path, name="thresholds.db"):
    return Database(str(tmp_path / name))


def _save_profile(db, **overrides):
    profile = {"ftp": 240.0, "lthr": 160.0, "source": "intervals_icu"}
    profile.update(overrides)
    db.save_athlete_profile(profile)
    return profile


def _insert_event(db, field, discipline, action, value, effective_at, unit):
    conn = db._connect()
    try:
        conn.execute(
            "INSERT INTO manual_threshold_events "
            "(field, discipline, action, value, unit, effective_at) "
            "VALUES (?, ?, ?, ?, ?, ?)",
            (field, discipline, action, value, unit, effective_at),
        )
        conn.commit()
    finally:
        conn.close()


# --- store basics -----------------------------------------------------------


def test_create_table_is_idempotent_and_empty_on_old_database(tmp_path):
    legacy = tmp_path / "legacy.db"
    conn = sqlite3.connect(str(legacy))
    conn.execute(
        "CREATE TABLE athlete_profile (id INTEGER PRIMARY KEY AUTOINCREMENT, ftp REAL)"
    )
    conn.commit()
    conn.close()

    db = _db(tmp_path, "legacy.db")

    assert db.get_manual_threshold_history("ftp", "bike") == []
    conn = sqlite3.connect(str(legacy))
    create_manual_threshold_events_table(conn)
    create_manual_threshold_events_table(conn)
    names = {
        row[0]
        for row in conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        )
    }
    conn.close()
    assert "manual_threshold_events" in names


def test_sequence_profile_manual_import_reset(tmp_path):
    db = _db(tmp_path)
    _save_profile(db, ftp=240.0)
    assert resolve_threshold_contexts(db, "ftp")["tss_value"] == 240.0

    assert db.record_manual_threshold("ftp", "bike", 255) is True
    ctx = resolve_threshold_contexts(db, "ftp")
    assert ctx["manual_value"] == 255.0
    assert ctx["tss_value"] == 255.0 and ctx["tss_source"] == "manual"
    assert ctx["planning_value"] == 255.0 and ctx["planning_source"] == "manual"

    # A later provider import updates the profile but not the journal.
    _save_profile(db, ftp=245.0)
    ctx = resolve_threshold_contexts(db, "ftp")
    assert ctx["profile_value"] == 245.0
    assert ctx["tss_value"] == 255.0 and ctx["tss_source"] == "manual"

    assert db.reset_manual_threshold("ftp", "bike") is True
    ctx = resolve_threshold_contexts(db, "ftp")
    assert ctx["manual_value"] is None
    assert ctx["tss_value"] == 245.0 and ctx["tss_source"] == "profile"
    assert ctx["planning_value"] == 245.0 and ctx["planning_source"] == "profile"


def test_same_value_as_profile_is_a_real_manual_set(tmp_path):
    db = _db(tmp_path)
    _save_profile(db, ftp=240.0)

    assert db.record_manual_threshold("ftp", "bike", 240) is True
    assert db.record_manual_threshold("ftp", "bike", 240) is False

    _save_profile(db, ftp=245.0)
    assert resolve_threshold_contexts(db, "ftp")["tss_value"] == 240.0

    assert db.reset_manual_threshold("ftp", "bike") is True
    assert db.reset_manual_threshold("ftp", "bike") is False
    assert resolve_threshold_contexts(db, "ftp")["tss_value"] == 245.0

    history = db.get_manual_threshold_history("ftp", "bike")
    assert [row["action"] for row in history] == ["set", "reset"]


def test_invalid_store_value_writes_nothing(tmp_path):
    db = _db(tmp_path)
    for bad in (0, -5, float("nan"), float("inf")):
        with pytest.raises(ValueError):
            db.record_manual_threshold("ftp", "bike", bad)
    assert db.get_manual_threshold_history("ftp", "bike") == []


def test_manual_write_leaves_other_profile_fields_intact(tmp_path):
    db = _db(tmp_path)
    _save_profile(
        db,
        ftp=240.0,
        weight_kg=80.0,
        threshold_pace_seconds_per_km=300.0,
        swim_threshold_pace_seconds_per_100m=120.0,
    )
    db.record_manual_threshold("ftp", "bike", 255)

    profile = db.get_athlete_profile()
    assert profile["ftp"] == 240.0
    assert profile["weight_kg"] == 80.0
    assert profile["threshold_pace_seconds_per_km"] == 300.0
    assert profile["swim_threshold_pace_seconds_per_100m"] == 120.0


def test_lthr_manual_event_does_not_change_release1_lthr(tmp_path):
    db = _db(tmp_path)
    _save_profile(db, lthr=160.0)
    db.record_manual_threshold("lthr", "bike", 170)

    _ftp, lthr, _css = resolve_athlete_tss_profile(db)
    assert lthr == 160.0


def test_full_reset_clears_journal(tmp_path):
    db = _db(tmp_path)
    db.record_manual_threshold("ftp", "bike", 255)
    db.clear_all_data()
    assert db.get_manual_threshold_history("ftp", "bike") == []


def test_reopen_preserves_journal(tmp_path):
    path = str(tmp_path / "reopen.db")
    db = Database(path)
    db.record_manual_threshold("ftp", "bike", 255)
    del db

    reopened = Database(path)
    assert reopened.get_manual_threshold_state("ftp", "bike")["value"] == 255.0


def test_equal_timestamps_order_by_id(tmp_path):
    db = _db(tmp_path)
    _insert_event(db, "ftp", "bike", "set", 300, "2026-07-10 00:00:00", "W")
    _insert_event(db, "ftp", "bike", "set", 301, "2026-07-10 00:00:00", "W")

    assert db.get_manual_threshold_state("ftp", "bike")["value"] == 301.0
    at = db.get_manual_threshold_at("ftp", "bike", "2026-07-10T00:00:00Z")
    assert at == 301.0


# --- resolver regimes -------------------------------------------------------


def test_no_profile_no_manual_legacy_numbers_and_sources(tmp_path):
    db = _db(tmp_path)
    ctx = resolve_threshold_contexts(db, "ftp")
    assert ctx["profile_value"] is None and ctx["manual_value"] is None
    assert ctx["tss_value"] == float(Settings.USER_FTP)
    assert ctx["tss_source"] == (
        "env" if Settings.USER_FTP_EXPLICIT else "builtin_default"
    )
    # Planning never inherits env/builtin.
    assert ctx["planning_value"] is None and ctx["planning_source"] is None

    ftp, _lthr, _css = resolve_athlete_tss_profile(db)
    assert ftp == Settings.USER_FTP


def test_env_explicit_flag_matches_environment():
    assert Settings.USER_FTP_EXPLICIT == ("USER_FTP" in os.environ)
    assert Settings.USER_LTHR_EXPLICIT == ("USER_LTHR" in os.environ)


def test_historical_boundaries_set_inclusive_reset_exclusive(tmp_path):
    db = _db(tmp_path)
    _insert_event(db, "ftp", "bike", "set", 255, "2026-07-10 08:00:00", "W")
    _insert_event(db, "ftp", "bike", "reset", None, "2026-07-12 08:00:00", "W")

    cases = [
        ("2026-07-10T07:59:59Z", None, True),
        ("2026-07-10T08:00:00Z", 255.0, True),
        ("2026-07-11T12:00:00Z", 255.0, True),
        ("2026-07-12T08:00:00Z", None, True),
        ("2026-07-13T00:00:00Z", None, True),
    ]
    for raw, expected, proven in cases:
        got = resolve_historical_manual_threshold(
            db, "ftp", "bike", started_at_raw=raw
        )
        assert got["manual_value"] == expected, raw
        assert got["proven"] is proven, raw
        assert got["verified"] is proven, raw


def test_date_only_start_is_unknown_not_midnight(tmp_path):
    db = _db(tmp_path)
    _insert_event(db, "ftp", "bike", "set", 255, "2026-07-09 08:00:00", "W")

    assert parse_proven_start_instant("2026-07-10") is None
    assert parse_proven_start_instant("2026-07-10T00:00:00Z") is not None
    assert parse_proven_start_instant("") is None
    assert parse_proven_start_instant(None) is None

    got = resolve_historical_manual_threshold(
        db, "ftp", "bike", started_at_raw="2026-07-10"
    )
    assert got == {"manual_value": None, "proven": False, "verified": False}


def test_historical_without_manual_event_is_none_but_proven(tmp_path):
    db = _db(tmp_path)
    got = resolve_historical_manual_threshold(
        db, "ftp", "bike", started_at_raw="2026-07-10T09:00:00Z"
    )
    assert got == {"manual_value": None, "proven": True, "verified": True}


def test_simultaneous_repeats_insert_once(tmp_path):
    from concurrent.futures import ThreadPoolExecutor

    path = str(tmp_path / "concurrent.db")
    Database(path)

    def record(_index):
        db = Database(path)
        return db.record_manual_threshold("ftp", "bike", 255)

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(record, range(16)))

    assert results.count(True) == 1
    assert Database(path).get_manual_threshold_history("ftp", "bike") != []
    history = Database(path).get_manual_threshold_history("ftp", "bike")
    assert len(history) == 1 and history[0]["value"] == 255.0


def test_store_state_at_uses_parsed_instants(tmp_path):
    conn = sqlite3.connect(str(tmp_path / "store.db"))
    create_manual_threshold_events_table(conn)
    store = ThresholdOverrideStore(conn)
    conn.execute(
        "INSERT INTO manual_threshold_events "
        "(field, discipline, action, value, unit, effective_at) "
        "VALUES ('ftp', 'bike', 'set', 255, 'W', '2026-07-10 08:00:00')"
    )
    conn.commit()

    assert store.manual_value_at("ftp", "bike", "2026-07-10T07:00:00Z") is None
    assert store.manual_value_at("ftp", "bike", "2026-07-10T09:00:00+00:00") == 255.0
    conn.close()


# --- review #888 round 1 regressions ----------------------------------------


def test_store_rejects_non_integer_and_out_of_range_values(tmp_path):
    db = _db(tmp_path)
    for bad in (1e-160, 0.5, 255.0, "255", True, None, 0, 1001):
        with pytest.raises(ValueError):
            db.record_manual_threshold("ftp", "bike", bad)
    with pytest.raises(ValueError):
        db.record_manual_threshold("lthr", "bike", 251)
    assert db.get_manual_threshold_history("ftp", "bike") == []

    # Boundary values are accepted.
    assert db.record_manual_threshold("ftp", "bike", 1) is True
    assert db.record_manual_threshold("ftp", "bike", 1000) is True


def test_reopen_after_refused_tiny_ftp_succeeds(tmp_path):
    path = str(tmp_path / "reopen_refused.db")
    db = Database(path)
    _save_profile(db, ftp=240.0)
    with pytest.raises(ValueError) as excinfo:
        db.record_manual_threshold("ftp", "bike", 1e-160)
    # Error text must not echo the submitted value.
    assert "1e-160" not in str(excinfo.value)

    reopened = Database(path)
    assert reopened.get_manual_threshold_history("ftp", "bike") == []


def test_nat_start_is_unknown_not_proven(tmp_path):
    import pandas as pd

    db = _db(tmp_path)
    db.record_manual_threshold("ftp", "bike", 255)

    assert parse_proven_start_instant(pd.NaT) is None
    got = resolve_historical_manual_threshold(
        db, "ftp", "bike", started_at_raw=pd.NaT
    )
    assert got == {"manual_value": None, "proven": False, "verified": False}
    assert db.get_manual_threshold_at("ftp", "bike", pd.NaT) is None


def test_naive_datetime_agrees_with_utc_text(tmp_path):
    from datetime import datetime

    db = _db(tmp_path)
    _insert_event(db, "ftp", "bike", "set", 255, "2026-07-10 08:00:00", "W")

    naive = datetime(2026, 7, 10, 9, 0, 0)
    assert db.get_manual_threshold_at("ftp", "bike", naive) == 255.0
    assert db.get_manual_threshold_at(
        "ftp", "bike", "2026-07-10T09:00:00Z"
    ) == 255.0


def test_tss_profile_uses_single_snapshot(tmp_path):
    db = _db(tmp_path)
    first = {
        "ftp": 240.0,
        "lthr": 160.0,
        "swim_threshold_pace_seconds_per_100m": 120.0,
        "source": "intervals_icu",
    }
    second = {
        "ftp": 245.0,
        "lthr": 165.0,
        "swim_threshold_pace_seconds_per_100m": 110.0,
        "source": "intervals_icu",
    }
    snapshots = [first, second]
    db.get_athlete_profile = lambda: snapshots.pop(0) if snapshots else second

    ftp, lthr, css = resolve_athlete_tss_profile(db)
    assert (ftp, lthr, css) == (240.0, 160.0, 120.0)


def test_resolver_rejects_invalid_keys(tmp_path):
    db = _db(tmp_path)
    _save_profile(db, ftp=240.0)
    for field, discipline in (
        ("ftp", "run"),
        ("ftp", "swim"),
        ("ftp", "row"),
        ("power", "bike"),
        ("max_hr", "bike"),
        ("lthr", "row"),
    ):
        with pytest.raises(ValueError):
            resolve_threshold_contexts(db, field, discipline)
        with pytest.raises(ValueError):
            resolve_historical_manual_threshold(
                db, field, discipline, started_at_raw="2026-07-10T09:00:00Z"
            )

    empty = _db(tmp_path, "empty_keys.db")
    with pytest.raises(ValueError):
        resolve_threshold_contexts(empty, "ftp", "run")
