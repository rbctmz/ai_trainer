"""Sport-scoped Intervals.icu LTHR import and storage (#735)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import closing

import pytest

from data.athlete_profile_store import (
    AthleteProfileStore,
    create_athlete_profile_table,
    ensure_athlete_profile_columns,
)
from data.database import Database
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


@pytest.mark.parametrize(
    "value",
    [True, False, 0, 0.9, 250.1, "155", None, float("nan"), float("inf"), 10**10000],
    ids=[
        "true",
        "false",
        "zero",
        "fraction",
        "above",
        "string",
        "null",
        "nan",
        "infinity",
        "huge_int",
    ],
)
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


def test_normalize_marks_duplicate_ride_ambiguous_independent_of_order():
    settings = [_entry(["Ride"], 155), _entry(["Ride"], 160)]
    first = normalize_athlete_profile(_raw(settings))["lthr_by_sport"]["bike"]
    second = normalize_athlete_profile(_raw(list(reversed(settings))))["lthr_by_sport"]["bike"]
    assert first == second == {"status": "ambiguous", "bpm": None}


def test_normalize_ignores_malformed_sport_settings_without_raising():
    for settings in ("Run", {"types": ["Run"]}, [None, 42, {"types": [[], {}], "lthr": 175}]):
        normalized = normalize_athlete_profile({"sportSettings": settings})
        assert normalized["lthr_by_sport"]["run"] == {"status": "missing", "bpm": None}


@pytest.mark.parametrize(
    "legacy_value",
    [True, float("nan"), float("inf"), 10**10000],
    ids=["bool", "nan", "infinity", "huge_int"],
)
def test_normalize_rejects_malformed_legacy_lthr_without_exception(legacy_value):
    raw = {"sportSettings": [{"eFTPSupported": True, "lthr": legacy_value}]}
    assert normalize_athlete_profile(raw)["lthr"] is None


@pytest.mark.parametrize(
    "settings, expected",
    [
        ([], "missing"),
        ([_entry(["Run"], None)], "missing"),
        ([_entry(["Run"], "175")], "invalid"),
        ([_entry(["Run"], True)], "invalid"),
        ([_entry(["Run"], 10**10000)], "invalid"),
        ([_entry(["Run", "Swim"], 170)], "ambiguous"),
        ([_entry(["Run", "VirtualRun"], 170)], "valid"),
        ([_entry(["Run"], 170), _entry(["Run", "VirtualRun"], 170)], "ambiguous"),
    ],
)
def test_normalize_marks_run_gaps_invalid_and_conflicts(settings, expected):
    slot = normalize_athlete_profile(_raw(settings))["lthr_by_sport"]["run"]
    assert slot == {"status": expected, "bpm": 170 if expected == "valid" else None}


def test_store_round_trips_provenance(tmp_path):
    path = tmp_path / "profile.db"
    conn = sqlite3.connect(path)
    create_athlete_profile_table(conn)
    ensure_athlete_profile_columns(conn)
    ensure_athlete_profile_columns(conn)
    store = AthleteProfileStore(conn, _clean)
    store.save(
        {
            "lthr": 155,
            "lthr_by_sport": {
                "bike": {"status": "valid", "bpm": 155},
                "run": {"status": "valid", "bpm": 175},
                "swim": {"status": "valid", "bpm": 145},
            },
            "source": "intervals_icu",
            "synced_at": "2026-12-26 09:00:00",
        }
    )
    profile = store.get()
    assert profile["lthr"] == 155
    assert profile["lthr_by_sport"]["run"] == {
        "status": "valid",
        "bpm": 175,
        "source": "intervals_icu",
        "observed_at": profile["synced_at"],
    }
    assert profile["lthr_by_sport"]["bike"]["bpm"] == 155
    conn.close()


def test_legacy_profile_migrates_twice_and_returns_null_map(tmp_path):
    path = tmp_path / "legacy.db"
    conn = sqlite3.connect(path)
    conn.execute("""CREATE TABLE athlete_profile (
        id INTEGER PRIMARY KEY, ftp REAL, weight_kg REAL, lthr REAL,
        threshold_pace_seconds_per_km REAL, threshold_pace_source TEXT,
        threshold_pace_synced_at TIMESTAMP, swim_threshold_pace_seconds_per_100m REAL,
        swim_threshold_pace_source TEXT, swim_threshold_pace_synced_at TIMESTAMP,
        source TEXT, synced_at TIMESTAMP)""")
    conn.execute("""INSERT INTO athlete_profile
        (id, lthr, source, synced_at) VALUES (1, 160, 'intervals_icu', '2026-12-20 00:00:00')""")
    conn.commit()
    ensure_athlete_profile_columns(conn)
    ensure_athlete_profile_columns(conn)
    legacy = AthleteProfileStore(conn, _clean).get()
    assert legacy["lthr_by_sport"] is None
    assert (legacy["lthr"], legacy["source"]) == (160, "intervals_icu")
    assert conn.execute("SELECT COUNT(*) FROM athlete_profile").fetchone()[0] == 1
    conn.close()


def test_store_does_not_infer_old_sport_values_for_missing_slots(tmp_path):
    conn = sqlite3.connect(tmp_path / "missing.db")
    create_athlete_profile_table(conn)
    ensure_athlete_profile_columns(conn)
    store = AthleteProfileStore(conn, _clean)
    store.save(
        {
            "lthr": 155,
            "lthr_by_sport": {
                "bike": {"status": "valid", "bpm": 155},
                "run": {"status": "missing", "bpm": None},
                "swim": {"status": "ambiguous", "bpm": None},
            },
            "source": "intervals_icu",
        }
    )
    profile = store.get()
    assert profile["lthr_by_sport"]["run"]["bpm"] is None
    assert profile["lthr_by_sport"]["run"]["source"] is None
    assert profile["lthr_by_sport"]["swim"]["observed_at"] is None
    conn.close()


def test_full_database_reset_clears_the_sport_lthr_snapshot(tmp_path):
    db = Database(str(tmp_path / "reset.db"))
    db.save_athlete_profile(
        {
            "lthr": 155,
            "lthr_by_sport": {
                sport: {"status": "valid", "bpm": bpm}
                for sport, bpm in (("bike", 155), ("run", 175), ("swim", 145))
            },
            "source": "intervals_icu",
        }
    )
    assert db.get_athlete_profile()["lthr_by_sport"]["run"]["bpm"] == 175
    db.clear_all_data()
    assert db.get_athlete_profile() is None


@pytest.mark.parametrize("types", [["Run", "VirtualRide"], ["Ride", "VirtualRun"], ["Swim", "Run"]])
def test_mixed_sports_do_not_supply_a_confirmed_value(types):
    slots = normalize_athlete_profile(_raw([_entry(types, 175)]))["lthr_by_sport"]
    for kind in types:
        sport = {"Ride": "bike", "Run": "run", "Swim": "swim"}[kind.removeprefix("Virtual")]
        assert slots[sport] == {"status": "ambiguous", "bpm": None}


def test_legacy_scalar_does_not_depend_on_which_duplicate_arrives_first():
    settings = [{"types": ["Ride"], "eFTPSupported": True, "lthr": bpm} for bpm in (155, 160)]
    for entries in (settings, settings[::-1]):
        profile = normalize_athlete_profile(_raw(entries))
        assert profile["lthr_by_sport"]["bike"]["status"] == "ambiguous"
        assert profile["lthr"] is None


@pytest.mark.parametrize("bad", ["155", True, 251])
def test_invalid_ride_is_not_relabelled_as_valid_scalar(bad):
    profile = normalize_athlete_profile(
        _raw([{"types": ["Ride"], "eFTPSupported": True, "lthr": bad}])
    )
    assert profile["lthr_by_sport"]["bike"]["status"] == "invalid"
    assert profile["lthr"] is None


def test_read_back_saves_only_canonical_pairs(tmp_path):
    with closing(sqlite3.connect(tmp_path / "roundtrip.db")) as conn:
        create_athlete_profile_table(conn)
        store = AthleteProfileStore(conn, _clean)
        profile = normalize_athlete_profile(_raw([_entry(["Run"], 175)]))
        store.save({**profile, "source": "intervals_icu"})
        current = store.get()
        current["lthr_by_sport"]["run"]["extra"] = "ignored"
        store.save(current)
        raw = conn.execute(
            "SELECT lthr_by_sport_json FROM athlete_profile ORDER BY id DESC LIMIT 1"
        ).fetchone()[0]
        assert json.loads(raw) == profile["lthr_by_sport"]
        assert store.get()["lthr_by_sport"]["run"]["bpm"] == 175


@pytest.mark.parametrize(
    "change",
    [
        {"source": None},
        {"source": " "},
        {"synced_at": "bad"},
        {"status": []},
        {"status": "invalid"},
    ],
)
def test_incomplete_or_corrupt_evidence_never_supplies_a_target(tmp_path, change):
    with closing(sqlite3.connect(tmp_path / "bad.db")) as conn:
        create_athlete_profile_table(conn)
        store = AthleteProfileStore(conn, _clean)
        slots = normalize_athlete_profile(_raw([_entry(["Run"], 175)]))["lthr_by_sport"]
        slots["run"]["status"] = change.get("status", "valid")
        conn.execute(
            "INSERT INTO athlete_profile (lthr, lthr_by_sport_json, source, synced_at) VALUES (155, ?, ?, ?)",
            (
                json.dumps(slots),
                change.get("source", "intervals_icu"),
                change.get("synced_at", "2026-12-26 09:00:00"),
            ),
        )
        current = store.get()
        assert current["lthr"] == 155
        assert current["lthr_by_sport"] is None
