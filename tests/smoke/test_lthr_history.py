"""#953. Синтетические наблюдения для history_v1, без профиля и БД."""
from __future__ import annotations

import json
from datetime import date, timedelta

import pytest

from models.activity_intervals import normalize_garmin_splits_payload, normalize_intervals_payload
from models.lthr_history import estimate_lthr

pytestmark = pytest.mark.smoke
TODAY = date(2028, 3, 1)


def _row(age=1, hr=162, minutes=50, **changes):
    return {
        "activity_id": f"id-{age}", "date": (TODAY - timedelta(days=age)).isoformat(),
        "sport": "Ride", "duration_minutes": minutes, "moving_duration_minutes": minutes,
        "avg_hr": hr, "max_hr": hr + 10, "avg_power": 200, "distance_km": 10,
        "rpe": None, "intervals": None, **changes,
    }


def _estimate(rows, sport="bike", reference=200):
    return estimate_lthr(rows, sport, as_of=TODAY, reference=reference)


def _reject(rows, reason, *, status="insufficient", **kwargs):
    slot, identity = _estimate(rows, **kwargs)
    assert (slot["status"], slot["reason"]) == (status, reason)
    assert slot["value"] is slot["quality"] is None
    assert len(identity) == len(slot["evidence"])
    json.dumps([slot, identity], allow_nan=False)
    return slot


def _garmin_lap(seconds, hr=162, **changes):
    return {
        "movingDuration": seconds, "elapsedDuration": seconds, "duration": seconds,
        "averagePower": 200, "averageHR": hr, "maxHR": hr + 10,
        "intensityType": "ACTIVE", **changes,
    }


def _garmin(*laps):
    return normalize_garmin_splits_payload({"lapDTOs": list(laps)})


def _icu_lap(seconds=3000, **changes):
    return {
        "start_index": 0, "moving_time": seconds, "elapsed_time": seconds,
        "average_heartrate": 159, "max_heartrate": 179, "average_watts": 200, **changes,
    }


def _icu(*laps):
    return normalize_intervals_payload({"icu_intervals": list(laps)})


def test_separate_sports_aliases_and_observed_signals_only():
    rows = []
    for day, offset in ((1, 0), (90, 3)):
        rows.extend([
            _row(day, 162 + offset, sport="indoor_cycling"),
            _row(day, 172 + offset, sport="TrailRun", activity_id=f"run-{day}"),
            _row(day, 142 + offset, 30, sport="lap_swimming", distance_km=1.5,
                 activity_id=f"swim-{day}"),
        ])
    for sport, ref, basis, hr, minutes in (
        ("bike", 200, "power", 162, 50), ("run", 300, "pace", 172, 50),
        ("swim", 120, "css", 142, 30),
    ):
        result, identity = _estimate(rows, sport, ref)
        assert result == {
            "status": "available", "reason": None, "quality": "limited", "value": hr + 2,
            "activity_count": 2, "spread_bpm": 3,
            "evidence": [
                {"date": _row(day)["date"], "source": "activity", "minutes": minutes,
                 "avg_hr": hr + offset, "basis": basis, "intensity": 100}
                for day, offset in ((1, 0), (90, 3))
            ],
        }
        assert len(identity) == 2


@pytest.mark.parametrize("bad", [
    _row(0), _row(-1), _row(91), _row(sport="multisport"), _row(sport="walking"),
    _row(sport="unknown"), _row(sport=["bike"]), _row(date="2028-02-31"),
    _row(date="20280229"), _row(date="2028-02-29T12:30"), _row(date=None),
    _row(activity_id=" "), _row(activity_id=1), {}, None,
])
def test_calendar_and_identity_before_activity_count(bad):
    slot = _reject([bad], "no_history")
    assert slot["activity_count"] == 0
    assert slot["spread_bpm"] is None


def test_observation_is_unique_per_day_and_canonical_activity():
    row = _row(intervals=_garmin(_garmin_lap(2700)))
    slot = _reject([row, row, _row(activity_id="second"), _row(2, avg_hr=None)], "one_day")
    assert slot["activity_count"] == 3
    assert len(slot["evidence"]) == 1
    assert slot["spread_bpm"] is None


def test_five_most_recent_days_include_disagreement_and_exclude_sixth():
    rows = [_row(i, hr) for i, hr in enumerate([160, 164, 165, 160, 166, 195], 1)]
    slot, identity = _estimate(rows)
    assert _estimate(rows[::-1]) == (slot, identity)
    assert slot["activity_count"] == 6 and slot["value"] == 164
    assert slot["spread_bpm"] == 6 and slot["quality"] == "consistent"
    assert [item["date"] for item in slot["evidence"]] == [row["date"] for row in rows[:5]]
    rows[2] = _row(3, 166.1)
    rejected = _reject(rows, "disagreement", status="inconsistent")
    assert len(rejected["evidence"]) == 5
    assert rejected["spread_bpm"] == pytest.approx(6.1)


def test_freshness_and_fractional_heart_rates_are_evaluated_before_rounding():
    assert _estimate([_row(30, 162.4), _row(90, 162.5)])[0]["value"] == 162
    assert _estimate([_row(30, 162.4), _row(90, 162.6)])[0]["value"] == 163
    assert _estimate([_row(30, 80), _row(90, 80, max_hr=105)])[0]["value"] == 80
    assert _estimate([_row(1, 220), _row(2, 220, max_hr=240)])[0]["value"] == 220
    assert len(_reject([_row(31), _row(90)], "too_old", status="stale")["evidence"]) == 2


@pytest.mark.parametrize("value", [None, False, "162", [], float("nan"), float("inf"), 10**400])
def test_required_numbers_must_be_real_and_finite(value):
    for key in ("avg_hr", "max_hr"):
        _reject([_row(**{key: value})], "no_heart_rate")
    for key in ("duration_minutes", "moving_duration_minutes"):
        _reject([_row(**{key: value})], "no_continuous_effort")
    _reject([_row(avg_power=value)], "no_intensity")
    _reject([_row()], "no_intensity", reference=value)
    _reject([_row(rpe=value)], "no_intensity", reference=None)


@pytest.mark.parametrize("average,peak", [
    (79.9, 90), (220.1, 230), (220, 240.1), (160, 160), (160, 159), (160, 185.1),
])
def test_peak_is_a_quality_check_only(average, peak):
    _reject([_row(hr=average, max_hr=peak)], "no_heart_rate")


@pytest.mark.parametrize("elapsed,moving", [
    (44.99, 44.99), (60.01, 60.01), (30, 30), (50, 48.99), (50, 50.01), (50, 0),
])
def test_no_short_paused_or_split_whole_activities(elapsed, moving):
    _reject([_row(minutes=elapsed, moving_duration_minutes=moving)], "no_continuous_effort")


def test_time_power_and_intensity_boundaries():
    rows = [_row(1, minutes=45, avg_power=190), _row(2, minutes=60, avg_power=210),
            _row(3, moving_duration_minutes=49)]
    slot = _estimate(rows)[0]
    assert [item["intensity"] for item in slot["evidence"]] == [95, 105, 100]
    assert [item["minutes"] for item in slot["evidence"]] == [45, 60, 49]
    for power in (0, 189.99, 210.01):
        _reject([_row(avg_power=power, rpe=10)], "no_intensity")
    for rating in (1, 7, 11, 8.5, True, "9"):
        _reject([_row(rpe=rating)], "no_intensity")


def test_rpe_only_for_whole_sessions_without_a_measured_pair():
    rows = [_row(1, rpe=8), _row(2, rpe=10, avg_power=None)]
    slot = _estimate(rows, reference=None)[0]
    assert [(e["basis"], e["intensity"]) for e in slot["evidence"]] == [("rpe", 8), ("rpe", 10)]
    assert [e["basis"] for e in _estimate(rows)[0]["evidence"]] == ["power", "rpe"]
    _reject([_row(minutes=90, rpe=10, intervals=_icu(_icu_lap(average_watts=None)))],
            "no_intensity")
    _reject([_row(avg_power=None, normalized_power=200, zone=4, tss=120)], "no_intensity")


def test_run_uses_speed_not_pace_ratio_or_session_power():
    rows = [_row(i, sport="running", distance_km=km) for i, km in enumerate((9.5, 10.5, 10), 1)]
    slot = _estimate(rows, "run", 300)[0]
    assert slot["quality"] == "consistent"
    assert [item["intensity"] for item in slot["evidence"]] == [95, 105, 100]
    for km in (9.49, 10.51):
        _reject([_row(sport="running", distance_km=km, rpe=10)], "no_intensity",
                sport="run", reference=300)


def test_swim_distance_duration_css_and_quality_cap():
    rows = [_row(i, minutes=duration, distance_km=km, sport="swim")
            for i, (duration, km) in enumerate(((18, .9), (21, 1.05), (60, 3)), 1)]
    slot = _estimate(rows, "swim", 120)[0]
    assert len(slot["evidence"]) == 3 and slot["quality"] == "limited"
    for duration, km in ((9.99, 1), (20, .8999), (20, 1.0501), (29, 1.1), (60.1, 3)):
        _reject([_row(minutes=duration, distance_km=km, sport="swim", rpe=9)],
                "no_continuous_effort", sport="swim", reference=None)
    _reject([_row(sport="swim", avg_hr=None, distance_km=2.5)],
            "no_heart_rate", sport="swim", reference=120)


def test_normalized_swim_laps_use_source_metres_and_lap_hr():
    raw = _icu_lap(1200, distance=1000)
    rows = [_row(1, sport="swim", intervals=_icu(raw), avg_hr=None),
            _row(2, sport="swim", intervals=_garmin(_garmin_lap(1200, distance=1000)))]
    slot = _estimate(rows, "swim", 120)[0]
    assert slot["value"] == 161
    assert [e["source"] for e in slot["evidence"]] == ["intervals_lap", "garmin_lap"]
    rounded_up = _icu({**raw, "distance": 899.99})
    assert rounded_up["intervals"][0]["distance_km"] == .9
    _reject([_row(sport="swim", minutes=90, intervals=rounded_up)],
            "no_continuous_effort", sport="swim", reference=120)


@pytest.mark.parametrize("field", ["movingDuration", "elapsedDuration"])
def test_garmin_fallback_duration_never_establishes_continuity(field):
    cache = _garmin(_garmin_lap(3000, **{field: None}))
    lap = cache["intervals"][0]
    assert lap["moving_time"] == lap["elapsed_time"] == 3000
    _reject([_row(minutes=90, intervals=cache)], "no_continuous_effort")


@pytest.mark.parametrize("label", ["REST", "WARM_UP", "COOLDOWN", "recovery"])
def test_non_work_laps_cannot_supply_an_observation(label):
    cache = _garmin(_garmin_lap(3000, intensityType=label))
    _reject([_row(minutes=90, intervals=cache)], "no_continuous_effort")


def test_garmin_adjacent_test_takes_priority_over_longer_work_and_uses_second_hr():
    cache = _icu(_icu_lap())
    cache["garmin_laps"] = _garmin(
        _garmin_lap(595, 146, averagePower=190), _garmin_lap(1205, 164, averagePower=220),
    )["intervals"]
    slot, _ = _estimate([_row(intervals=cache), _row(2, minutes=60)])
    assert slot["evidence"][0] == {
        "date": _row()["date"], "source": "garmin_test", "avg_hr": 164,
        "basis": "power", "minutes": pytest.approx(1205 / 60), "intensity": 110,
    }
    assert slot["value"] == 163


def test_run_garmin_test_uses_both_distances_and_does_not_transfer_to_swim():
    cache = _garmin(_garmin_lap(600, distance=2000), _garmin_lap(1200, distance=4000))
    slot = _reject([_row(minutes=90, sport="run", intervals=cache)], "one_day",
                   sport="run", reference=300)
    assert slot["evidence"][0]["source"] == "garmin_test"
    _reject([_row(minutes=90, sport="swim", intervals=cache)], "no_continuous_effort",
            sport="swim", reference=30)


@pytest.mark.parametrize("cache", [
    _icu(_icu_lap(600), _icu_lap(1200, start_index=600)),
    _garmin(_garmin_lap(600), _garmin_lap(1, intensityType="REST"), _garmin_lap(1200)),
    _garmin(_garmin_lap(600, intensityType="warmup"), _garmin_lap(1200)),
    _garmin(_garmin_lap(594.9), _garmin_lap(1200)),
    _garmin(_garmin_lap(600), _garmin_lap(1205.1)),
    _garmin(_garmin_lap(600, elapsedDuration=613), _garmin_lap(1200)),
    _garmin(_garmin_lap(600), _garmin_lap(1200, movingDuration=None)),
    _garmin(_garmin_lap(600, averageHR=None), _garmin_lap(1200)),
    _garmin(_garmin_lap(600), _garmin_lap(1200, maxHR=None)),
    _garmin(_garmin_lap(600, averagePower=189), _garmin_lap(1200)),
    _garmin(_garmin_lap(600), _garmin_lap(1200, averagePower=221)),
])
def test_no_pair_without_two_measured_adjacent_work_laps(cache):
    slot, _ = _estimate([_row(minutes=90, rpe=9, intervals=cache)])
    assert slot["evidence"] == [] and slot["value"] is None


def test_real_adjacency_and_fit_inside_activity_are_mandatory():
    cache = _garmin(_garmin_lap(600), _garmin_lap(1200))
    _reject([_row(minutes=29, intervals=cache)], "no_continuous_effort")
    for start in (None, 599, 601, True, "600", float("nan")):
        cache["intervals"][1]["start_index"] = start
        _reject([_row(minutes=90, intervals=cache)], "no_continuous_effort")
    cache["intervals"][1]["start_index"] = 600
    cache["intervals"].insert(1, None)
    _reject([_row(minutes=90, intervals=cache)], "no_continuous_effort")
    _reject([_row(minutes=40, intervals=_icu(_icu_lap()))], "no_continuous_effort")


def test_cache_must_be_marked_groups_and_malformed_rows_are_not_laps():
    lap = _icu(_icu_lap())["intervals"][0]
    for cache in (None, [], "bad", {"intervals": [lap]}, {"source": [], "intervals": [lap]},
                  {"source": "intervals", "intervals": {}, "garmin_laps": [None], "groups": [lap]}):
        _reject([_row(minutes=90, intervals=cache)], "no_continuous_effort")
    cache = {"source": "intervals", "intervals": [None, [], {}, lap]}
    assert _estimate([_row(minutes=90, intervals=cache)])[0]["evidence"][0]["avg_hr"] == 159


def test_ties_prefer_longest_lap_then_id_and_original_index_never_largest_hr():
    rows = [
        _row(minutes=60, activity_id="a"),
        _row(minutes=90, activity_id="b", intervals=_icu(_icu_lap(2700, average_heartrate=171))),
        _row(minutes=120, activity_id="d", intervals=_icu(_icu_lap(3000, average_heartrate=170))),
        _row(minutes=120, activity_id="c", intervals=_icu(_icu_lap(), _icu_lap(average_heartrate=169))),
    ]
    slot, identity = _estimate(rows)
    assert slot["evidence"][0]["avg_hr"] == 159
    assert _estimate(rows[::-1]) == (slot, identity)
    assert identity[0]["activity_id"] == "c" and identity[0]["index"] == 0


def test_internal_identity_detects_changed_proof_even_when_public_values_match():
    def estimate(first=None, second=None, **changes):
        laps = _garmin(_garmin_lap(600, **(first or {})), _garmin_lap(1200, **(second or {})))
        return _estimate([_row(intervals=laps, **changes), _row(2)])

    public, original = estimate()
    assert "id-1" not in json.dumps(public)
    assert "id-1" in json.dumps(original, allow_nan=False)
    for result, identity in (
        estimate(activity_id="other"), estimate(first={"averagePower": 202}),
        estimate(first={"averageHR": 161}), estimate(second={"maxHR": 173}),
        estimate(second={"elapsedDuration": 1201}),
    ):
        assert result == public
        assert identity != original


def test_malformed_measurement_is_not_an_absent_measurement_for_rpe():
    for measured in (False, "200", [200], float("inf"), float("nan"), 10**400):
        _reject([_row(avg_power=measured, rpe=10)], "no_intensity")
    rows = [_row(sport="swim", minutes=30, rpe=9, distance_km=10**307)]
    _reject(rows, "no_intensity", sport="swim", reference=None)
    rows[0]["intervals"] = _icu(_icu_lap(1800))
    rows[0]["intervals"]["intervals"][0]["distance_meters"] = 10**307
    _reject(rows, "no_intensity", sport="swim", reference=10**307)


def test_decimal_values_at_inclusive_bounds_are_accepted():
    rows = [_row(1, sport="run", minutes=45.015, distance_km=8.55285),
            _row(2, sport="run", minutes=50, moving_duration_minutes=49, distance_km=9.8)]
    accepted = _estimate(rows, sport="run", reference=300)[0]
    assert accepted["value"] == 162
    assert accepted["evidence"][0]["intensity"] == pytest.approx(95)


def test_summary_preserves_source_fields_for_freshness_and_decimal_hr_limits():
    rows = [_row(1, 122.3, max_hr=147.3, sport="run"), _row(2, 128.3, sport="run")]
    slot, identity = _estimate(rows, sport="run", reference=300)
    assert slot["spread_bpm"] == 6 and slot["value"] == 125
    assert identity[0]["distance_km"] == 10 and identity[0]["moving_duration_minutes"] == 50
    rows[0]["max_hr"] = 147
    unchanged, changed = _estimate(rows, sport="run", reference=300)
    assert unchanged == slot and changed != identity
