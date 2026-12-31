"""Smoke coverage for the Intervals.icu athlete profile.

Issue #102 introduced FTP/weight/LTHR sync. Issue #308 adds running threshold
pace with explicit seconds-per-kilometre units and field-level provenance.
Issue #362 adds the swimming threshold pace (CSS) in explicit seconds-per-100m
units with the same provenance contract.
"""
from __future__ import annotations
from tests.planning_fixtures import seed_checkpoint

from copy import deepcopy
import json
import sqlite3

import pytest

from config.settings import Settings
from data.database import Database
from services import intervals_icu


pytestmark = pytest.mark.smoke


class _FakeResponse:
    def __init__(self, payload):
        self._payload = payload

    def read(self):
        return json.dumps(self._payload).encode("utf-8")

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        return False


# A trimmed but realistic Intervals.icu athlete-profile payload, matching the
# shape observed live on 2026-07-05 for this project's own athlete: four
# sportSettings entries (Ride/Run/Swim/Other), only the Ride entry carries
# eFTPSupported=True and a non-null ftp.
_REAL_SHAPE_PROFILE = {
    "sex": "M",
    "icu_weight": 93.9,
    "icu_resting_hr": 59,
    "sportSettings": [
        {
            "types": ["Ride", "VirtualRide"],
            "ftp": 159,
            "lthr": 163,
            "max_hr": 180,
            "eFTPSupported": True,
        },
        {
            "types": ["Run", "VirtualRun"],
            "ftp": None,
            "lthr": 163,
            "max_hr": 180,
            "threshold_pace": 2.6666667,
            "eFTPSupported": False,
        },
        {
            "types": ["Swim"],
            "ftp": None,
            "lthr": 163,
            "max_hr": 180,
            "eFTPSupported": False,
        },
        {
            "types": ["Other"],
            "ftp": None,
            "lthr": 163,
            "max_hr": 180,
            "eFTPSupported": False,
        },
    ],
}


def test_database_athlete_profile_round_trips_and_reads_latest(tmp_path):
    db = Database(str(tmp_path / "athlete_profile.db"))

    assert db.get_athlete_profile() is None

    db.save_athlete_profile({"ftp": 159.0, "weight_kg": 93.9, "lthr": 163.0, "source": "intervals_icu"})
    first = db.get_athlete_profile()
    assert first["ftp"] == pytest.approx(159.0)
    assert first["weight_kg"] == pytest.approx(93.9)
    assert first["lthr"] == pytest.approx(163.0)
    assert first["source"] == "intervals_icu"
    assert first["synced_at"] is not None

    db.save_athlete_profile(
        {
            "ftp": 161.0,
            "weight_kg": 93.5,
            "lthr": 163.0,
            "threshold_pace_seconds_per_km": 375.0,
            "threshold_pace_source": "intervals_icu",
            "threshold_pace_synced_at": "2026-07-29 06:00:00",
            "swim_threshold_pace_seconds_per_100m": 120.0,
            "swim_threshold_pace_source": "intervals_icu",
            "swim_threshold_pace_synced_at": "2026-08-03 06:00:00",
            "source": "intervals_icu",
        }
    )
    latest = db.get_athlete_profile()
    assert latest["ftp"] == pytest.approx(161.0)  # the newer row, not the first one
    assert latest["threshold_pace_seconds_per_km"] == pytest.approx(375.0)
    assert latest["threshold_pace_source"] == "intervals_icu"
    assert latest["threshold_pace_synced_at"] == "2026-07-29 06:00:00"
    assert latest["swim_threshold_pace_seconds_per_100m"] == pytest.approx(120.0)
    assert latest["swim_threshold_pace_source"] == "intervals_icu"
    assert latest["swim_threshold_pace_synced_at"] == "2026-08-03 06:00:00"


def test_normalize_athlete_profile_preserves_shared_cycling_group():
    normalized = intervals_icu.normalize_athlete_profile(_REAL_SHAPE_PROFILE)

    assert normalized == {
        "ftp": pytest.approx(159.0),
        "weight_kg": pytest.approx(93.9),
        "lthr": pytest.approx(163.0),
        "lthr_by_sport": {
            "bike": {"status": "valid", "bpm": 163},
            "run": {"status": "valid", "bpm": 163},
            "swim": {"status": "valid", "bpm": 163},
        },
        "threshold_pace_seconds_per_km": pytest.approx(375.0),
        "swim_threshold_pace_seconds_per_100m": None,
    }


def test_normalize_athlete_profile_picks_exact_run_entry_independent_of_order():
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    profile["sportSettings"] = [
        {"types": ["VirtualRun"], "threshold_pace": 4.0},
        profile["sportSettings"][2],
        profile["sportSettings"][1],
        profile["sportSettings"][0],
    ]

    normalized = intervals_icu.normalize_athlete_profile(profile)

    assert normalized["ftp"] == pytest.approx(159.0)
    assert normalized["threshold_pace_seconds_per_km"] == pytest.approx(375.0)


@pytest.mark.parametrize(
    "raw_value",
    [
        True,
        "2.6666667",
        0,
        -1,
        float("nan"),
        float("inf"),
        1000 / 119,
        1000 / 901,
    ],
)
def test_normalize_athlete_profile_rejects_malformed_or_implausible_run_pace(raw_value):
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    profile["sportSettings"][1]["threshold_pace"] = raw_value

    normalized = intervals_icu.normalize_athlete_profile(profile)

    assert normalized["threshold_pace_seconds_per_km"] is None


@pytest.mark.parametrize("seconds_per_km", [120.0, 900.0])
def test_normalize_athlete_profile_accepts_pace_validation_boundaries(seconds_per_km):
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    profile["sportSettings"][1]["threshold_pace"] = 1000 / seconds_per_km

    normalized = intervals_icu.normalize_athlete_profile(profile)

    assert normalized["threshold_pace_seconds_per_km"] == pytest.approx(seconds_per_km)


def test_normalize_athlete_profile_rejects_ambiguous_run_settings():
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    profile["sportSettings"].append(
        {"types": ["Run"], "threshold_pace": 3.0, "eFTPSupported": False}
    )

    normalized = intervals_icu.normalize_athlete_profile(profile)

    assert normalized["threshold_pace_seconds_per_km"] is None


def test_normalize_athlete_profile_picks_swim_threshold_pace_from_mps():
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    profile["sportSettings"][2]["threshold_pace"] = 100.0 / 110.0

    normalized = intervals_icu.normalize_athlete_profile(profile)

    # Intervals.icu stores swim threshold pace as SPEED in m/s; canonical local
    # unit is seconds per 100 metres.
    assert normalized["swim_threshold_pace_seconds_per_100m"] == pytest.approx(110.0)


@pytest.mark.parametrize(
    "raw_value",
    [
        True,
        "0.9090909",
        0,
        -1,
        float("nan"),
        float("inf"),
        100 / 49,
        100 / 301,
    ],
)
def test_normalize_athlete_profile_rejects_malformed_or_implausible_swim_pace(raw_value):
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    profile["sportSettings"][2]["threshold_pace"] = raw_value

    normalized = intervals_icu.normalize_athlete_profile(profile)

    assert normalized["swim_threshold_pace_seconds_per_100m"] is None


@pytest.mark.parametrize("seconds_per_100m", [50.0, 300.0])
def test_normalize_athlete_profile_accepts_swim_pace_validation_boundaries(seconds_per_100m):
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    profile["sportSettings"][2]["threshold_pace"] = 100.0 / seconds_per_100m

    normalized = intervals_icu.normalize_athlete_profile(profile)

    assert normalized["swim_threshold_pace_seconds_per_100m"] == pytest.approx(
        seconds_per_100m
    )


def test_normalize_athlete_profile_rejects_ambiguous_swim_settings():
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    profile["sportSettings"].append(
        {"types": ["Swim"], "threshold_pace": 1.0, "eFTPSupported": False}
    )

    normalized = intervals_icu.normalize_athlete_profile(profile)

    assert normalized["swim_threshold_pace_seconds_per_100m"] is None


def test_normalize_athlete_profile_degrades_to_none_on_missing_or_malformed_data():
    empty_profile = {
        "ftp": None,
        "weight_kg": None,
        "lthr": None,
        "threshold_pace_seconds_per_km": None,
        "swim_threshold_pace_seconds_per_100m": None,
        "lthr_by_sport": {sport: {"status": "missing", "bpm": None} for sport in ("bike", "run", "swim")},
    }
    assert intervals_icu.normalize_athlete_profile({}) == empty_profile
    assert intervals_icu.normalize_athlete_profile({"sportSettings": []}) == {
        "ftp": None,
        "weight_kg": None,
        "lthr": None,
        "threshold_pace_seconds_per_km": None,
        "swim_threshold_pace_seconds_per_100m": None,
        "lthr_by_sport": {sport: {"status": "missing", "bpm": None} for sport in ("bike", "run", "swim")},
    }
    no_payload = intervals_icu.normalize_athlete_profile(None)
    assert no_payload["lthr_by_sport"] is None
    assert {key: value for key, value in no_payload.items() if key != "lthr_by_sport"} == {
        key: value for key, value in empty_profile.items() if key != "lthr_by_sport"
    }
    # A cycling entry with a non-numeric ftp must degrade that one field, not raise.
    malformed = {"icu_weight": 93.9, "sportSettings": [{"eFTPSupported": True, "ftp": "not-a-number", "lthr": 163}]}
    assert intervals_icu.normalize_athlete_profile(malformed) == {
        "ftp": None,
        "weight_kg": pytest.approx(93.9),
        "lthr": pytest.approx(163.0),
        "threshold_pace_seconds_per_km": None,
        "swim_threshold_pace_seconds_per_100m": None,
        "lthr_by_sport": {sport: {"status": "missing", "bpm": None} for sport in ("bike", "run", "swim")},
    }


def test_legacy_athlete_profile_schema_migrates_additively(tmp_path):
    db_path = tmp_path / "legacy_profile.db"
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            CREATE TABLE athlete_profile (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                ftp REAL,
                weight_kg REAL,
                lthr REAL,
                source TEXT,
                synced_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
            )
            """
        )
        conn.execute(
            "INSERT INTO athlete_profile (ftp, weight_kg, lthr, source) VALUES (?, ?, ?, ?)",
            (159.0, 93.9, 163.0, "intervals_icu"),
        )

    db = Database(str(db_path))
    legacy = db.get_athlete_profile()

    assert legacy["ftp"] == pytest.approx(159.0)
    assert legacy["threshold_pace_seconds_per_km"] is None
    assert legacy["threshold_pace_source"] is None
    assert legacy["threshold_pace_synced_at"] is None
    assert legacy["swim_threshold_pace_seconds_per_100m"] is None
    assert legacy["swim_threshold_pace_source"] is None
    assert legacy["swim_threshold_pace_synced_at"] is None

    db.save_athlete_profile(
        {
            "ftp": 159.0,
            "weight_kg": 93.9,
            "lthr": 163.0,
            "threshold_pace_seconds_per_km": 375.0,
            "threshold_pace_source": "intervals_icu",
            "swim_threshold_pace_seconds_per_100m": 125.0,
            "swim_threshold_pace_source": "intervals_icu",
            "source": "intervals_icu",
        }
    )
    assert db.get_athlete_profile()["threshold_pace_seconds_per_km"] == pytest.approx(375.0)
    assert db.get_athlete_profile()["swim_threshold_pace_seconds_per_100m"] == pytest.approx(
        125.0
    )


def test_sync_athlete_profile_success_path_persists_to_database(monkeypatch, tmp_path):
    monkeypatch.setattr(Settings, "INTERVALS_ICU_API_KEY", "secret-key")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_ATHLETE_ID", "0")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_BASE_URL", "https://intervals.icu")
    monkeypatch.setattr(
        intervals_icu.urlrequest,
        "urlopen",
        lambda *_args, **_kwargs: _FakeResponse(_REAL_SHAPE_PROFILE),
    )

    db = Database(str(tmp_path / "sync_success.db"))
    result = intervals_icu.sync_athlete_profile(db)

    assert result["synced"] is True
    assert result["reason"] is None
    assert result["profile"]["ftp"] == pytest.approx(159.0)
    assert result["profile"]["threshold_pace_seconds_per_km"] == pytest.approx(375.0)

    stored = db.get_athlete_profile()
    assert stored["ftp"] == pytest.approx(159.0)
    assert stored["source"] == "intervals_icu"
    assert stored["threshold_pace_seconds_per_km"] == pytest.approx(375.0)
    assert stored["threshold_pace_source"] == "intervals_icu"
    assert stored["threshold_pace_synced_at"] is not None


def test_sync_athlete_profile_persists_swim_threshold_pace(monkeypatch, tmp_path):
    monkeypatch.setattr(Settings, "INTERVALS_ICU_API_KEY", "secret-key")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_ATHLETE_ID", "0")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_BASE_URL", "https://intervals.icu")
    with_swim = deepcopy(_REAL_SHAPE_PROFILE)
    with_swim["sportSettings"][2]["threshold_pace"] = 100.0 / 120.0
    monkeypatch.setattr(
        intervals_icu.urlrequest,
        "urlopen",
        lambda *_args, **_kwargs: _FakeResponse(with_swim),
    )

    db = Database(str(tmp_path / "swim_sync.db"))
    result = intervals_icu.sync_athlete_profile(db)

    assert result["synced"] is True
    assert result["profile"]["swim_threshold_pace_seconds_per_100m"] == pytest.approx(
        120.0
    )
    stored = db.get_athlete_profile()
    assert stored["swim_threshold_pace_seconds_per_100m"] == pytest.approx(120.0)
    assert stored["swim_threshold_pace_source"] == "intervals_icu"
    assert stored["swim_threshold_pace_synced_at"] is not None


def test_sync_athlete_profile_partial_response_preserves_last_valid_swim_pace(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(Settings, "INTERVALS_ICU_API_KEY", "secret-key")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_ATHLETE_ID", "0")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_BASE_URL", "https://intervals.icu")
    partial = deepcopy(_REAL_SHAPE_PROFILE)
    partial["sportSettings"][2]["threshold_pace"] = "malformed"
    monkeypatch.setattr(
        intervals_icu.urlrequest,
        "urlopen",
        lambda *_args, **_kwargs: _FakeResponse(partial),
    )

    db = Database(str(tmp_path / "swim_partial_profile.db"))
    db.save_athlete_profile(
        {
            "ftp": 158.0,
            "weight_kg": 94.0,
            "lthr": 162.0,
            "swim_threshold_pace_seconds_per_100m": 130.0,
            "swim_threshold_pace_source": "intervals_icu",
            "swim_threshold_pace_synced_at": "2026-08-02 05:00:00",
            "source": "intervals_icu",
        }
    )

    result = intervals_icu.sync_athlete_profile(db)

    assert result["synced"] is True
    stored = db.get_athlete_profile()
    assert stored["swim_threshold_pace_seconds_per_100m"] == pytest.approx(130.0)
    assert stored["swim_threshold_pace_source"] == "intervals_icu"
    assert stored["swim_threshold_pace_synced_at"] == "2026-08-02 05:00:00"


def test_sync_athlete_profile_partial_response_preserves_last_valid_pace_and_checkpoint(
    monkeypatch,
    tmp_path,
):
    monkeypatch.setattr(Settings, "INTERVALS_ICU_API_KEY", "secret-key")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_ATHLETE_ID", "0")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_BASE_URL", "https://intervals.icu")
    partial = deepcopy(_REAL_SHAPE_PROFILE)
    partial["icu_weight"] = 93.5
    partial["sportSettings"][1]["threshold_pace"] = "malformed"
    monkeypatch.setattr(
        intervals_icu.urlrequest,
        "urlopen",
        lambda *_args, **_kwargs: _FakeResponse(partial),
    )

    db = Database(str(tmp_path / "partial_profile.db"))
    db.save_athlete_profile(
        {
            "ftp": 158.0,
            "weight_kg": 94.0,
            "lthr": 162.0,
            "threshold_pace_seconds_per_km": 380.0,
            "threshold_pace_source": "intervals_icu",
            "threshold_pace_synced_at": "2026-07-28 05:00:00",
            "source": "intervals_icu",
        }
    )
    checkpoint_before = seed_checkpoint(db,
        {
            "goal_type": "run",
            "distance": "10k",
            "weeks_to_race": 8,
            "immutable_marker": {"sent": True},
        }
    )

    result = intervals_icu.sync_athlete_profile(db)

    assert result["synced"] is True
    stored = db.get_athlete_profile()
    assert stored["weight_kg"] == pytest.approx(93.5)
    assert stored["threshold_pace_seconds_per_km"] == pytest.approx(380.0)
    assert stored["threshold_pace_source"] == "intervals_icu"
    assert stored["threshold_pace_synced_at"] == "2026-07-28 05:00:00"
    assert db.get_latest_planning_checkpoint() == checkpoint_before


def test_repeated_profile_sync_keeps_same_canonical_pace(monkeypatch, tmp_path):
    monkeypatch.setattr(Settings, "INTERVALS_ICU_API_KEY", "secret-key")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_ATHLETE_ID", "0")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_BASE_URL", "https://intervals.icu")
    monkeypatch.setattr(
        intervals_icu.urlrequest,
        "urlopen",
        lambda *_args, **_kwargs: _FakeResponse(_REAL_SHAPE_PROFILE),
    )
    db = Database(str(tmp_path / "repeat_profile.db"))

    first = intervals_icu.sync_athlete_profile(db)
    second = intervals_icu.sync_athlete_profile(db)

    assert first["profile"]["threshold_pace_seconds_per_km"] == pytest.approx(375.0)
    assert second["profile"]["threshold_pace_seconds_per_km"] == pytest.approx(375.0)
    assert db.get_athlete_profile()["threshold_pace_seconds_per_km"] == pytest.approx(375.0)


def test_sync_athlete_profile_not_configured_leaves_database_untouched(monkeypatch, tmp_path):
    monkeypatch.setattr(Settings, "INTERVALS_ICU_API_KEY", None)

    db = Database(str(tmp_path / "sync_not_configured.db"))
    result = intervals_icu.sync_athlete_profile(db)

    assert result == {"synced": False, "reason": "not_configured", "profile": None}
    assert db.get_athlete_profile() is None


def test_sync_athlete_profile_request_failure_leaves_database_untouched(monkeypatch, tmp_path):
    monkeypatch.setattr(Settings, "INTERVALS_ICU_API_KEY", "secret-key")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_ATHLETE_ID", "0")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_BASE_URL", "https://intervals.icu")

    def _raise(*_args, **_kwargs):
        raise intervals_icu.IntervalsICUError("Не удалось подключиться к Intervals.icu: timeout")

    monkeypatch.setattr(intervals_icu.urlrequest, "urlopen", _raise)

    db = Database(str(tmp_path / "sync_failure.db"))
    result = intervals_icu.sync_athlete_profile(db)

    assert result["synced"] is False
    assert "timeout" in result["reason"]
    assert db.get_athlete_profile() is None


def _ftp_setting(types, ftp, capability=True):
    return {"types": types, "ftp": ftp, "eFTPSupported": capability}


@pytest.mark.parametrize(
    "settings,expected",
    [
        ([_ftp_setting(["Ride"], 200), _ftp_setting(["Run"], 300)], 200.0),
        ([_ftp_setting(["Ride", "VirtualRide", "MountainBike", "Gravel", "Track",
                        "Cyclocross"], 200)], 200.0),
        ([_ftp_setting(["Ride", "VirtualRide"], 200, False)], 200.0),
        ([{"types": ["Ride"], "ftp": 200}], 200.0),
        ([_ftp_setting(["Ride"], 200), _ftp_setting(["VirtualRide"], 250)], 200.0),
        ([_ftp_setting(["Ride"], None), _ftp_setting(["VirtualRide"], 250)], None),
        ([_ftp_setting(["Run"], 300)], None),
        ([_ftp_setting(["VirtualRide"], 250)], None),
        ([_ftp_setting(["Other"], 250)], None),
        ([_ftp_setting(["Ride"], 200), _ftp_setting(["Ride"], 250)], None),
        ([_ftp_setting(["Ride"], 200), _ftp_setting(["Ride"], 200)], None),
        ([_ftp_setting(["Ride"], 200), _ftp_setting(["Ride"], None, False)], None),
        ([_ftp_setting(["Ride", "Run"], 200)], None),
        ([_ftp_setting(["Ride", "Swim"], 200)], None),
        ([_ftp_setting(["Ride", "Other"], 200)], None),
        ([_ftp_setting(["Ride", "Unknown"], 200)], None),
        ([_ftp_setting(["Ride", {}], 200)], None),
        ([_ftp_setting(["Ride", "Ride", "VirtualRide"], 200)], 200.0),
        ([{"ftp": 200, "eFTPSupported": True}], 200.0),
        ([_ftp_setting([], 200)], 200.0),
        ([_ftp_setting(None, 200)], 200.0),
        ([_ftp_setting(None, 250), _ftp_setting(["Ride"], 200)], 200.0),
        ([_ftp_setting(None, 250), _ftp_setting(["Ride"], None)], None),
        ([_ftp_setting(None, 250), _ftp_setting(["Run"], 300)], None),
        ([_ftp_setting(None, 250), _ftp_setting(["Run"], None, False)], None),
        ([_ftp_setting(None, 250), _ftp_setting([], 200)], None),
        ([_ftp_setting(None, 250), _ftp_setting("Ride", 200)], None),
        ([_ftp_setting("Ride", 200)], None),
        ([_ftp_setting(None, 200, "true")], None),
        ([42, None, _ftp_setting(["Ride"], 200)], 200.0),
    ],
    ids=[
        "ride-run", "full-shared-cycling", "capability-false", "capability-absent",
        "separate-virtual", "invalid-ride-virtual", "run-only", "virtual-only",
        "other-only", "duplicate-ride", "duplicate-equal", "duplicate-disabled",
        "ride-run-group", "ride-swim-group", "ride-other-group", "unknown-alias",
        "malformed-alias", "repeated-labels", "legacy-absent", "legacy-empty",
        "legacy-null", "typed-beats-legacy", "invalid-typed-no-fallback",
        "run-blocks-legacy", "disabled-typed-blocks-legacy", "ambiguous-legacy",
        "malformed-blocks-legacy", "malformed-only", "legacy-nonbool-capability",
        "ignore-malformed-unrelated-rows",
    ],
)
def test_cycling_ftp_identity_contract(settings, expected):
    for ordered in (settings, list(reversed(settings))):
        assert intervals_icu.normalize_athlete_profile({"sportSettings": ordered})["ftp"] == expected


@pytest.mark.parametrize(
    "raw_value",
    [True, False, "200", 0, -1, 0.5, 1001, float("nan"), float("inf"),
     -float("inf"), None, 10**10000, {}, []],
    ids=["true", "false", "string", "zero", "negative", "below", "above",
         "nan", "inf", "negative-inf", "null", "huge-int", "object", "list"],
)
def test_cycling_ftp_invalid_numeric_input_preserves_other_signals(raw_value):
    profile = deepcopy(_REAL_SHAPE_PROFILE)
    expected = intervals_icu.normalize_athlete_profile(profile)
    profile["sportSettings"][0]["ftp"] = raw_value
    observed = intervals_icu.normalize_athlete_profile(profile)
    assert observed == {**expected, "ftp": None}


@pytest.mark.parametrize("value", [1, 1000, 200.5])
def test_cycling_ftp_numeric_bounds_and_fraction(value):
    for setting in (_ftp_setting(["Ride"], value), _ftp_setting(None, value)):
        result = intervals_icu.normalize_athlete_profile({"sportSettings": [setting]})
        assert result["ftp"] == float(value)
        assert isinstance(result["ftp"], float)


def test_cycling_ftp_mock_sync_preserves_manual_history_and_fallback(monkeypatch, tmp_path):
    from api.thresholds import read_thresholds

    monkeypatch.setattr(Settings, "INTERVALS_ICU_API_KEY", "synthetic-key")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_ATHLETE_ID", "0")
    monkeypatch.setattr(Settings, "INTERVALS_ICU_BASE_URL", "https://intervals.icu")
    monkeypatch.setattr(Settings, "USER_FTP", 180)
    monkeypatch.setattr(Settings, "USER_FTP_EXPLICIT", True)

    raw = {"sportSettings": [_ftp_setting(["Run"], 300), _ftp_setting(["Ride"], 200)]}
    monkeypatch.setattr(
        intervals_icu.urlrequest, "urlopen",
        lambda *_args, **_kwargs: _FakeResponse(raw),
    )

    db = Database(str(tmp_path / "ftp_sync.db"))
    db.save_athlete_profile({"ftp": 240, "source": "synthetic"})
    db.save_activities([{
        "activity_id": "ftp-history-1", "sport": "cycling", "date": "2026-07-10",
        "started_at_utc": "2026-07-10T10:00:00Z", "duration_minutes": 60,
        "moving_duration_minutes": 60, "normalized_power": 200.0,
        "avg_power": 200.0, "tss": 69.4, "tss_method": "power_np_ftp",
        "tss_ftp_used": 240.0,
    }])
    checkpoint = seed_checkpoint(db, {
        "goal_type": "bike", "distance": "olympic", "weeks_to_race": 8,
        "immutable_marker": {"ftp": 240},
    })
    db.record_manual_threshold("ftp", "bike", 255)
    journal = db.get_manual_threshold_history("ftp", "bike")

    def snapshot():
        conn = db._connect()
        try:
            return (
                conn.execute("SELECT * FROM athlete_profile ORDER BY id").fetchall(),
                conn.execute("SELECT * FROM activities ORDER BY activity_id").fetchall(),
            )
        finally:
            conn.close()

    def read_ftp():
        conn = db._connect()
        try:
            return read_thresholds(db, conn)[2]["ftp"]
        finally:
            conn.close()

    old_profiles, old_activities = snapshot()
    assert old_profiles and old_activities
    assert intervals_icu.sync_athlete_profile(db)["profile"]["ftp"] == 200.0
    first = read_ftp()
    assert first["profile_value"] == 200.0
    assert first["planning"] == first["tss"] == {"value": 255.0, "source": "manual"}

    # A subsequent missing cycling identity must not substitute running power.
    raw["sportSettings"] = [_ftp_setting(["Run"], 300)]
    for _ in range(2):
        assert intervals_icu.sync_athlete_profile(db)["profile"]["ftp"] is None
        current = read_ftp()
        assert current["profile_value"] is None
        assert current["planning"] == current["tss"] == {"value": 255.0, "source": "manual"}
        assert current["after_reset"] == {
            "tss": {"value": 180, "source": "env"},
            "planning": {"value": None, "source": None},
        }

    current_profiles, current_activities = snapshot()
    assert current_profiles[:len(old_profiles)] == old_profiles
    assert len(current_profiles) == len(old_profiles) + 3
    assert current_activities == old_activities
    assert db.get_latest_planning_checkpoint() == checkpoint
    assert db.get_manual_threshold_history("ftp", "bike") == journal
