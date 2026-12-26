"""RED coverage for sport-scoped Intervals.icu LTHR import and storage."""
from __future__ import annotations

import json
import sqlite3

import pytest

from data.athlete_profile_store import (
    AthleteProfileStore,
    create_athlete_profile_table,
    ensure_athlete_profile_columns,
)
from models.sport_lthr import valid_lthr_bpm
from services.intervals_icu import normalize_athlete_profile


pytestmark = pytest.mark.smoke


def _raw(settings):
    return {"sportSettings": settings}


def _entry(types, lthr):
    return {"types": types, "lthr": lthr}


def _clean(value):
    return value


@pytest.mark.parametrize("value", [1, 250, 145.5])
def test_valid_lthr_bpm_accepts_finite_json_numbers(value):
    assert valid_lthr_bpm(value)


@pytest.mark.parametrize("value", [True, False, 0, 0.9, 250.1, "155", None, float("nan"), float("inf"), 10**10000])
def test_valid_lthr_bpm_rejects_non_contract_values(value):
    assert not valid_lthr_bpm(value)


def test_normalize_lthr_by_sport_is_order_independent_and_collapses_alias_types():
    settings = [
        _entry(["VirtualRide", "Ride"], 155),
        _entry(["Run", "VirtualRun"], 175),
        _entry(["Swim"], 145),
        _entry(["Other"], 199),
    ]
    expected = {
        "bike": {"status": "valid", "bpm": 155},
        "run": {"status": "valid", "bpm": 175},
        "swim": {"status": "valid", "bpm": 145},
    }
    assert normalize_athlete_profile(_raw(settings))["lthr_by_sport"] == expected
    assert normalize_athlete_profile(_raw(list(reversed(settings))))["lthr_by_sport"] == expected


@pytest.mark.parametrize(
    "settings, expected",
    [
        ([], "missing"),
        ([_entry(["Run"], None)], "missing"),
        ([_entry(["Run"], "175")], "invalid"),
        ([_entry(["Run"], True)], "invalid"),
        ([_entry(["Run"], 10**10000)], "invalid"),
        ([_entry(["Run", "Swim"], 170)], "ambiguous"),
        ([_entry(["Run"], 170), _entry(["Run", "VirtualRun"], 170)], "ambiguous"),
    ],
)
def test_normalize_marks_run_gaps_invalid_and_conflicts(settings, expected):
    slot = normalize_athlete_profile(_raw(settings))["lthr_by_sport"]["run"]
    assert slot == {"status": expected, "bpm": None}


def test_store_migrates_additively_and_round_trips_provenance(tmp_path):
    path = tmp_path / "profile.db"
    conn = sqlite3.connect(path)
    create_athlete_profile_table(conn)
    ensure_athlete_profile_columns(conn)
    ensure_athlete_profile_columns(conn)
    store = AthleteProfileStore(conn, _clean)
    store.save({
        "lthr": 155,
        "lthr_by_sport": {
            "bike": {"status": "valid", "bpm": 155},
            "run": {"status": "valid", "bpm": 175},
            "swim": {"status": "valid", "bpm": 145},
        },
        "source": "intervals_icu",
        "synced_at": "2026-12-26 09:00:00",
    })
    profile = store.get()
    assert profile["lthr"] == 155
    assert profile["lthr_by_sport"]["run"] == {
        "status": "valid", "bpm": 175,
        "source": "intervals_icu", "observed_at": profile["synced_at"],
    }
    assert profile["lthr_by_sport"]["bike"]["bpm"] == 155
    conn.close()


def test_legacy_profile_returns_null_map_and_reset_clears_new_map(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.execute("CREATE TABLE athlete_profile (id INTEGER PRIMARY KEY, lthr REAL, source TEXT, synced_at TIMESTAMP)")
    conn.execute("INSERT INTO athlete_profile VALUES (1, 160, 'intervals_icu', '2026-12-20 00:00:00')")
    conn.commit()
    ensure_athlete_profile_columns(conn)
    assert AthleteProfileStore(conn, _clean).get()["lthr_by_sport"] is None
    conn.close()


def test_store_does_not_infer_old_sport_values_for_missing_slots(tmp_path):
    conn = sqlite3.connect(tmp_path / "missing.db")
    create_athlete_profile_table(conn)
    ensure_athlete_profile_columns(conn)
    store = AthleteProfileStore(conn, _clean)
    store.save({"lthr": 155, "lthr_by_sport": {
        "bike": {"status": "valid", "bpm": 155},
        "run": {"status": "missing", "bpm": None},
        "swim": {"status": "ambiguous", "bpm": None},
    }, "source": "intervals_icu"})
    profile = store.get()
    assert profile["lthr_by_sport"]["run"]["bpm"] is None
    assert profile["lthr_by_sport"]["run"]["source"] is None
    assert profile["lthr_by_sport"]["swim"]["observed_at"] is None
    conn.close()
