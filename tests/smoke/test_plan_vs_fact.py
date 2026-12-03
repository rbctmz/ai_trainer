"""Smoke: матчинг плановых шагов с фактическими интервалами (#383).

ExecPlan: docs/plan_vs_fact_execplan.md (Milestone 3). Покрывает чистую функцию
``match_plan_vs_fact``: матч work-шагов с фактом по порядку + длительности,
отклонения, unmatched, пустые/некорректные входы (fail-open).
"""
from __future__ import annotations

from datetime import datetime
from pathlib import Path

import pytest

from models.plan_vs_fact import match_plan_vs_fact


pytestmark = pytest.mark.smoke
ROOT = Path(__file__).resolve().parents[2]


def _planned_work(duration_seconds, relative_high=1.0, **kw):
    step = {
        "type": "work",
        "duration_seconds": duration_seconds,
        "segment_kind": "work",
        "target_zone": {"type": "power", "relative_high": relative_high},
    }
    step.update(kw)
    return step


def _planned_rest(duration_seconds):
    return {"type": "rest", "duration_seconds": duration_seconds, "segment_kind": "recovery"}


def _actual(moving_time, zone=None, **kw):
    iv = {"moving_time": moving_time, "zone": zone}
    iv.update(kw)
    return iv


# --- happy path: exact matches --------------------------------------------


def test_match_three_work_reps_in_order():
    planned = [
        _planned_rest(600),
        _planned_work(720, 0.95),
        _planned_rest(240),
        _planned_work(720, 0.95),
        _planned_rest(240),
        _planned_work(720, 0.95),
        _planned_rest(300),
    ]
    actual = [_actual(715), _actual(722), _actual(718)]

    result = match_plan_vs_fact(planned, actual)

    assert result["summary"] == {
        "planned_steps": 7,
        "planned_work_steps": 3,
        "actual_intervals": 3,
        "matched_steps": 3,
        "matched": 3,
    }
    assert result["alignment_mode"] == "work_intervals"
    assert result["step_matches"] == []
    assert [m["matched"] for m in result["matches"]] == [True, True, True]
    # Small deltas near zero.
    assert abs(result["matches"][0]["duration_delta"]) < 0.05


def test_match_sums_up_in_summary():
    planned = [_planned_work(720), _planned_work(720)]
    actual = [_actual(720), _actual(720)]

    result = match_plan_vs_fact(planned, actual)

    assert result["summary"]["matched"] == 2
    assert result["summary"]["planned_work_steps"] == 2


def test_contiguous_timeline_groups_auto_laps_into_planned_steps():
    planned = [
        {**_planned_rest(315), "segment_kind": "warmup", "name": "Warm-up"},
        _planned_work(1155, 0.8, segment_kind="stage", name="Aerobic endurance"),
        _planned_work(315, 0.88, segment_kind="stage", name="Steady finish"),
        {**_planned_rest(315), "segment_kind": "cooldown", "name": "Cool-down"},
    ]
    durations = [316, 465, 453, 237, 315, 321]
    zones = [2, 2, 2, 2, 3, 2]
    actual = []
    cursor = 0
    for duration, zone in zip(durations, zones):
        actual.append(
            _actual(
                duration,
                zone=zone,
                start_index=cursor,
                average_watts=280 + zone * 5,
            )
        )
        cursor += duration

    result = match_plan_vs_fact(planned, actual)

    assert result["alignment_mode"] == "timeline"
    assert result["summary"] == {
        "planned_steps": 4,
        "planned_work_steps": 2,
        "actual_intervals": 6,
        "matched_steps": 4,
        "matched": 2,
        "intensity_assessed": 0,
        "intensity_within": 0,
    }
    assert [item["matched"] for item in result["step_matches"]] == [
        True,
        True,
        True,
        True,
    ]
    assert result["step_matches"][1]["actual"]["moving_time"] == 1155
    assert result["step_matches"][1]["actual"]["source_interval_count"] == 3
    assert result["step_matches"][1]["zone"]["actual"] == 2
    assert result["step_matches"][1]["duration_delta"] == 0
    assert result["step_matches"][2]["actual"]["source_interval_count"] == 1
    assert [item["matched"] for item in result["matches"]] == [True, True]


def test_timeline_compares_run_pace_to_threshold_in_same_scale():
    planned = [
        {
            **_planned_rest(315),
            "segment_kind": "warmup",
            "name": "Warm-up",
            "target_zone": {
                "type": "pace",
                "relative_low": 0.57,
                "relative_high": 0.73,
            },
        },
        _planned_work(
            1155,
            0.8,
            segment_kind="stage",
            name="Aerobic endurance",
            target_zone={
                "type": "pace",
                "relative_low": 0.64,
                "relative_high": 0.8,
            },
        ),
        _planned_work(
            315,
            0.88,
            segment_kind="stage",
            name="Steady finish",
            target_zone={
                "type": "pace",
                "relative_low": 0.72,
                "relative_high": 0.88,
            },
        ),
        {
            **_planned_rest(315),
            "segment_kind": "cooldown",
            "name": "Cool-down",
            "target_zone": {
                "type": "pace",
                "relative_low": 0.52,
                "relative_high": 0.68,
            },
        },
    ]
    durations = [316, 465, 453, 237, 315, 321]
    distances = [0.65, 1.0, 1.0, 0.51, 0.73, 0.62]
    heart_rates = [117, 134, 137, 139, 143, 136]
    actual = []
    cursor = 0
    for duration, distance, heart_rate in zip(durations, distances, heart_rates):
        actual.append(
            _actual(
                duration,
                start_index=cursor,
                distance_km=distance,
                average_heartrate=heart_rate,
                zone=2,
            )
        )
        cursor += duration

    result = match_plan_vs_fact(
        planned,
        actual,
        sport="running",
        athlete_profile={"threshold_pace_seconds_per_km": 340},
    )

    matches = result["step_matches"]
    assert [item["intensity"]["status"] for item in matches] == [
        "within",
        "within",
        "within",
        "within",
    ]
    assert [item["intensity"]["actual_relative"] for item in matches] == [
        0.7,
        0.74,
        0.79,
        0.66,
    ]
    assert matches[1]["actual"]["source_interval_durations"] == [465, 453, 237]
    assert matches[1]["intensity"]["actual_value"] == pytest.approx(460.2, abs=0.1)
    assert matches[1]["intensity"]["unit"] == "seconds_per_km"
    assert matches[1]["intensity"]["average_heartrate"] == 136


def test_intensity_is_unavailable_without_matching_threshold():
    planned = [
        _planned_work(
            300,
            target_zone={
                "type": "pace",
                "relative_low": 0.8,
                "relative_high": 0.9,
            },
        )
    ]
    actual = [_actual(300, start_index=0, distance_km=1.0)]

    result = match_plan_vs_fact(planned, actual, sport="running")

    assert result["step_matches"][0]["intensity"]["status"] == "unavailable"
    assert result["step_matches"][0]["intensity"]["actual_relative"] is None


@pytest.mark.parametrize(
    ("sport", "target", "profile", "actual", "relative", "unit", "status"),
    [
        (
            "bike",
            {"type": "power", "relative_low": 0.8, "relative_high": 0.9},
            {"ftp": 200},
            {"average_watts": 180},
            0.9,
            "watts",
            "within",
        ),
        (
            "run",
            {"type": "heart_rate", "relative_low": 0.75, "relative_high": 0.85},
            {"lthr": 180},
            {"average_heartrate": 144},
            0.8,
            "bpm",
            "within",
        ),
        (
            "swim",
            {"type": "pace", "relative_low": 0.8, "relative_high": 0.9},
            {"swim_threshold_pace_seconds_per_100m": 60},
            {"distance_km": 1.0},
            0.86,
            "seconds_per_100m",
            "within",
        ),
        (
            "bike",
            {"type": "power", "relative_low": 0.8, "relative_high": 0.9},
            {"ftp": 200},
            {"average_watts": 210},
            1.05,
            "watts",
            "above",
        ),
    ],
)
def test_intensity_uses_metric_selected_by_plan(
    sport, target, profile, actual, relative, unit, status
):
    planned = [_planned_work(700, target_zone=target)]
    intervals = [_actual(700, start_index=0, **actual)]

    result = match_plan_vs_fact(
        planned,
        intervals,
        sport=sport,
        athlete_profile=profile,
    )

    intensity = result["step_matches"][0]["intensity"]
    assert intensity["actual_relative"] == relative
    assert intensity["unit"] == unit
    assert intensity["status"] == status


def test_timeline_alignment_does_not_accept_large_duration_deviation():
    planned = [_planned_work(720)]
    actual = [_actual(1100, start_index=0)]

    result = match_plan_vs_fact(planned, actual)

    assert result["alignment_mode"] == "timeline"
    assert result["step_matches"][0]["matched"] is False
    assert result["step_matches"][0]["actual"]["moving_time"] == 1100
    assert result["summary"]["matched_steps"] == 0


def test_timeline_with_gap_keeps_conservative_work_interval_matching():
    planned = [_planned_work(720)]
    actual = [
        _actual(60, start_index=0),
        _actual(718, start_index=120),
    ]

    result = match_plan_vs_fact(planned, actual)

    assert result["alignment_mode"] == "work_intervals"
    assert result["step_matches"] == []
    assert result["matches"][0]["actual"]["moving_time"] == 718


def test_garmin_laps_use_elapsed_timeline_without_matching_warmup_as_work():
    planned = [
        {**_planned_rest(300), "segment_kind": "warmup", "name": "Warm-up"},
        _planned_work(300, name="Work"),
    ]
    actual = [
        _actual(
            300,
            elapsed_time=305,
            start_index=0,
            intensity_type="warmup",
        ),
        _actual(
            300,
            elapsed_time=300,
            start_index=305,
            intensity_type="active",
        ),
    ]

    result = match_plan_vs_fact(planned, actual, actual_source="garmin")

    assert result["alignment_mode"] == "timeline"
    assert result["matches"][0]["actual"]["intensity_type"] == "active"


def test_unaligned_garmin_laps_never_use_greedy_work_matching():
    planned = [_planned_work(300, name="Work")]
    actual = [
        _actual(
            300,
            elapsed_time=300,
            start_index=60,
            intensity_type="warmup",
        )
    ]

    result = match_plan_vs_fact(planned, actual, actual_source="garmin")

    assert result["alignment_mode"] == "work_intervals"
    assert result["matches"][0]["matched"] is False
    assert result["matches"][0]["actual"] is None


# --- tolerance + deviation ------------------------------------------------


def test_match_within_30pct_tolerance():
    # planned 720s; actual 900s is +25% (within 30%) -> matched.
    planned = [_planned_work(720)]
    actual = [_actual(900)]

    result = match_plan_vs_fact(planned, actual)

    assert result["matches"][0]["matched"] is True
    assert result["matches"][0]["duration_delta"] == 0.25


def test_match_outside_tolerance_is_unmatched():
    # planned 720s; actual 1100s is +53% (outside 30%) -> unmatched.
    planned = [_planned_work(720)]
    actual = [_actual(1100)]

    result = match_plan_vs_fact(planned, actual)

    assert result["matches"][0]["matched"] is False
    assert result["matches"][0]["actual"] is None
    assert result["summary"]["matched"] == 0


def test_match_carries_zone_for_planned_and_actual():
    planned = [_planned_work(720, relative_high=1.0)]
    actual = [_actual(720, zone=5)]

    result = match_plan_vs_fact(planned, actual)

    assert result["matches"][0]["zone"] == {"planned": 1.0, "actual": 5}


def test_full_projection_and_match_pipeline_preserves_relative_zone_precision():
    from models.plan_intervals import project_planned_intervals

    planned = project_planned_intervals(
        {
            "materialized_steps": [
                {
                    "name": "Threshold",
                    "intensity": "work",
                    "segment_kind": "work",
                    "duration_seconds": 720,
                    "target": {
                        "type": "power",
                        "relative_low": 0.882,
                        "relative_high": 0.95,
                    },
                }
            ]
        }
    )

    result = match_plan_vs_fact(planned, [_actual(720, zone=4)])

    assert result["matches"][0]["planned"]["target_zone"] == {
        "type": "power",
        "low": None,
        "high": None,
        "relative_low": 0.88,
        "relative_high": 0.95,
    }
    assert result["matches"][0]["zone"]["planned"] == 0.95


# --- greedy matching / consumption ---------------------------------------


def test_matched_actual_is_consumed_not_reused():
    # Two identical planned reps, only ONE matching actual -> first matched,
    # second unmatched (greedy consumption, no reuse).
    planned = [_planned_work(720), _planned_work(720)]
    actual = [_actual(720)]

    result = match_plan_vs_fact(planned, actual)

    assert [m["matched"] for m in result["matches"]] == [True, False]
    assert result["summary"]["matched"] == 1


def test_non_matching_actual_is_skipped_to_find_a_match():
    # A short recovery interval sits between; matcher skips it to the matching one.
    planned = [_planned_work(720)]
    actual = [_actual(60), _actual(718)]

    result = match_plan_vs_fact(planned, actual)

    assert result["matches"][0]["matched"] is True
    assert result["matches"][0]["actual"]["moving_time"] == 718


def test_matching_never_moves_backwards_in_actual_order():
    planned = [_planned_work(60), _planned_work(300)]
    actual = [_actual(300), _actual(60)]

    result = match_plan_vs_fact(planned, actual)

    assert [match["matched"] for match in result["matches"]] == [True, False]
    assert result["summary"]["matched"] == 1


# --- fail-open on bad/empty inputs ----------------------------------------


def test_match_no_work_steps_returns_empty():
    planned = [_planned_rest(600), _planned_rest(300)]
    actual = [_actual(600)]

    result = match_plan_vs_fact(planned, actual)

    assert result["matches"] == []
    assert result["summary"] == {
        "planned_steps": 2,
        "planned_work_steps": 0,
        "actual_intervals": 1,
        "matched_steps": 0,
        "matched": 0,
    }


def test_match_non_list_inputs_fail_open():
    assert match_plan_vs_fact(None, None) == {
        "alignment_mode": "work_intervals",
        "step_matches": [],
        "matches": [],
        "summary": {
            "planned_steps": 0,
            "planned_work_steps": 0,
            "actual_intervals": 0,
            "matched_steps": 0,
            "matched": 0,
        },
    }
    assert match_plan_vs_fact({"not": "list"}, [_actual(600)])["matches"] == []


def test_match_empty_lists():
    result = match_plan_vs_fact([], [])

    assert result["matches"] == []
    assert result["summary"]["planned_work_steps"] == 0


def test_match_falls_back_to_elapsed_time_when_no_moving_time():
    planned = [_planned_work(720)]
    actual = [{"elapsed_time": 725}]  # no moving_time

    result = match_plan_vs_fact(planned, actual)

    assert result["matches"][0]["matched"] is True


# --- #398: флаг «план перепланирован после доставки» -------------------------


def test_plan_replanned_after_delivery_flags_earlier_delivery():
    from models.plan_vs_fact import plan_replanned_after_delivery

    match = {"session_date": "2026-08-08", "base_checkpoint_id": 77}
    checkpoint = {"checkpoint_source": "recovery_replan"}
    deliveries = [
        {
            "checkpoint_id": 76,
            "dates": ["2026-08-08"],
            "created_at": "2026-08-08T06:41:10",
        },
        {
            "checkpoint_id": 78,
            "dates": ["2026-08-10"],
            "created_at": "2026-08-08T06:41:26",
        },
    ]

    result = plan_replanned_after_delivery(match, checkpoint, deliveries)

    assert result == {
        "reason": "replanned_after_delivery",
        "delivered_at": "2026-08-08T06:41:10",
        "delivery_checkpoint_id": 76,
        "replanned_checkpoint_id": 77,
    }


def test_plan_replanned_after_delivery_none_without_replan():
    from models.plan_vs_fact import plan_replanned_after_delivery

    assert (
        plan_replanned_after_delivery(
            {"session_date": "2026-08-08", "base_checkpoint_id": 77},
            {"checkpoint_source": "initial_plan"},
            [{"checkpoint_id": 76, "dates": ["2026-08-08"], "created_at": "x"}],
        )
        is None
    )


def test_plan_replanned_after_delivery_none_without_earlier_delivery():
    from models.plan_vs_fact import plan_replanned_after_delivery

    match = {"session_date": "2026-08-08", "base_checkpoint_id": 77}
    checkpoint = {"checkpoint_source": "recovery_replan"}

    assert plan_replanned_after_delivery(match, checkpoint, []) is None
    # Доставка из того же/более нового чекпоинта не считается «ранней версией».
    assert (
        plan_replanned_after_delivery(
            match,
            checkpoint,
            [{"checkpoint_id": 78, "dates": ["2026-08-08"], "created_at": "x"}],
        )
        is None
    )


def test_activity_card_plan_replanned_after_delivery_flag(tmp_path, monkeypatch):
    import json as _json
    import sqlite3

    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "replan.db"))
    _seed_activity(db)
    today = datetime.now().strftime("%Y-%m-%d")
    conn = sqlite3.connect(db.db_path)
    try:
        conn.execute(
            """INSERT INTO planning_checkpoints
               (id, goal_type, distance, weeks_to_race, checkpoint_data, created_at)
               VALUES (76, 'triathlon', 'olympic', 8, ?, '2026-08-08T05:00:00')""",
            (_json.dumps({"checkpoint_source": "initial_plan", "goal_plan_snapshot": {}}),),
        )
        conn.execute(
            """INSERT INTO planning_checkpoints
               (id, goal_type, distance, weeks_to_race, checkpoint_data, created_at)
               VALUES (77, 'triathlon', 'olympic', 8, ?, ?)""",
            (
                _json.dumps({"checkpoint_source": "recovery_replan", "goal_plan_snapshot": {}}),
                f"{today}T06:41:49",
            ),
        )
        conn.execute(
            """INSERT INTO coach_proposals
               (date, action, status, params_json, preview_json, result_json, created_at)
               VALUES (?, 'recovery_replan', 'approved', '{}', '{}', ?, '2026-08-08T06:41:10')""",
            (
                today,
                _json.dumps(
                    {
                        "delivery": {
                            "status": "success",
                            "checkpoint_id": 76,
                            "dates": [today],
                        }
                    }
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()
    _seed_plan_match(db, base_checkpoint_id=77)
    monkeypatch.setattr(
        activities_router, "fetch_activity_intervals", lambda db, aid: None
    )

    card = activities_router.get_activity_card("act-1", db=db)

    risk = card["activity"]["plan_vs_fact"]["plan_replanned_after_delivery"]
    assert risk is not None
    assert risk["reason"] == "replanned_after_delivery"
    assert risk["delivery_checkpoint_id"] == 76
    assert risk["replanned_checkpoint_id"] == 77


# --- API: карточка несёт план vs факт --------------------------------------


def _seed_activity(db, activity_id: str = "act-1") -> None:
    db.save_activities(
        [
            {
                "activity_id": activity_id,
                "date": datetime.now().strftime("%Y-%m-%d"),
                "sport": "cycling",
                "duration_minutes": 60,
                "distance_km": 30.0,
                "tss": 60.0,
                "tss_method": "power_tss_v1",
                "avg_hr": 140,
                "max_hr": 175,
            }
        ]
    )


def _seed_plan_match(
    db,
    activity_id: str = "act-1",
    base_checkpoint_id: int = 1,
    intervals: list | None = None,
) -> None:
    if intervals is None:
        intervals = [
            {
                "type": "work",
                "duration_seconds": 720,
                "target_zone": 1.0,
                "segment_kind": "work",
                "repeat_index": 0,
            },
            {
                "type": "rest",
                "duration_seconds": 240,
                "target_zone": None,
                "segment_kind": "recovery",
                "repeat_index": 0,
            },
            {
                "type": "work",
                "duration_seconds": 720,
                "target_zone": 1.0,
                "segment_kind": "work",
                "repeat_index": 1,
            },
        ]
    db.save_plan_actual_match(
        {
            "fingerprint": "fp-plan-vs-fact",
            "target_key": "tk-1",
            "base_checkpoint_id": base_checkpoint_id,
            "session_date": datetime.now().strftime("%Y-%m-%d"),
            "match_status": "matched",
            "match_method": "date_sport_heuristic",
            "confidence": 1.0,
            "planned_snapshot": {
                "session_id": "s-1",
                "intervals": intervals,
            },
            "actual_activity_ids": [activity_id],
            "actual_snapshot": {"tss": 60.0, "duration_minutes": 60},
            "evidence": {},
            "rule_version": "test",
        }
    )


def test_activity_card_plan_vs_fact_contract(tmp_path, monkeypatch):
    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "plan-vs-fact-api.db"))
    _seed_activity(db)
    _seed_plan_match(db)
    monkeypatch.setattr(
        activities_router,
        "fetch_activity_intervals",
        lambda db, aid: {
            "analyzed": "2026-08-08T10:00:00Z",
            "intervals": [_actual(715), _actual(722), _actual(718)],
            "groups": [],
        },
    )

    card = activities_router.get_activity_card("act-1", db=db)

    assert card["activity"]["planned_intervals"][0]["type"] == "work"
    plan_vs_fact = card["activity"]["plan_vs_fact"]
    assert plan_vs_fact is not None
    assert plan_vs_fact["summary"] == {
        "planned_steps": 3,
        "planned_work_steps": 2,
        "actual_intervals": 3,
        "matched_steps": 2,
        "matched": 2,
        "planned_duration_minutes": 28.0,
        "actual_duration_minutes": 60.0,
        "planned_tss": None,
        "actual_tss": 60.0,
    }
    assert [match["matched"] for match in plan_vs_fact["matches"]] == [True, True]
    assert plan_vs_fact["matches"][0]["actual"]["moving_time"] == 715


def test_activity_cards_project_only_the_matching_brick_leg(tmp_path, monkeypatch):
    """A shared parent match must not make either activity compare cross-sport."""
    from api.routers import activities as activities_router
    from data.database import Database
    from models.plan_intervals import project_planned_intervals

    db = Database(str(tmp_path / "brick-plan-vs-fact-api.db"))
    today = datetime.now().strftime("%Y-%m-%d")

    def step(name: str, duration_seconds: int, target_type: str) -> dict:
        return {
            "name": name,
            "intensity": "work",
            "segment_kind": "work",
            "duration_seconds": duration_seconds,
            "tss": 57.0 if target_type == "power" else 21.0,
            "target": {"type": target_type, "relative_high": 0.9},
        }

    session = {
        "session_id": "brick-card",
        "kind": "composite",
        "sport": "brick",
        "legs": [
            {
                "leg_index": 1,
                "sport": "bike",
                "target_tss": 57.0,
                "duration_minutes": 70,
                "materialized_steps": [step("Bike work", 4200, "power")],
            },
            {
                "leg_index": 2,
                "sport": "run",
                "target_tss": 21.0,
                "duration_minutes": 30,
                "materialized_steps": [step("Run work", 1800, "pace")],
            },
        ],
    }
    db.save_activities(
        [
            {
                "activity_id": "brick-bike",
                "date": today,
                "sport": "bike",
                "duration_minutes": 70,
                "distance_km": 30,
                "tss": 57,
                "tss_method": "power_tss_v1",
            },
            {
                "activity_id": "brick-run",
                "date": today,
                "sport": "run",
                "duration_minutes": 30,
                "distance_km": 5,
                "tss": 21,
                "tss_method": "pace_tss_v1",
            },
        ]
    )
    db.save_plan_actual_match(
        {
            "fingerprint": "brick-card-match",
            "target_key": "session:brick-card",
            "base_checkpoint_id": 1,
            "session_date": today,
            "match_status": "matched",
            "match_method": "user_confirmed",
            "confidence": 1.0,
            "planned_snapshot": {
                "session_id": "brick-card",
                "date": today,
                "sport": "brick",
                "kind": "composite",
                "intervals": project_planned_intervals(session),
            },
            "actual_activity_ids": ["brick-bike", "brick-run"],
            "actual_snapshot": {"tss": 78, "duration_minutes": 100, "sport": ""},
            "evidence": [],
            "rule_version": "test",
        }
    )
    monkeypatch.setattr(
        db,
        "get_checkpoint_data",
        lambda checkpoint_id: {
            "goal_plan_snapshot": {"session_templates": [session]}
        },
    )
    monkeypatch.setattr(
        activities_router,
        "fetch_activity_intervals",
        lambda _db, activity_id: {
            "source": "intervals",
            "intervals": [{"moving_time": 600}],
            "groups": [],
        },
    )
    monkeypatch.setattr(activities_router, "fetch_activity_power_curve", lambda *_: None)

    bike_card = activities_router.get_activity_card("brick-bike", db=db)["activity"]
    run_card = activities_router.get_activity_card("brick-run", db=db)["activity"]

    bike_plan = bike_card["planned_intervals"]
    run_plan = run_card["planned_intervals"]
    assert bike_plan is not None and run_plan is not None
    assert sum(item["duration_seconds"] for item in bike_plan) == 4200
    assert sum(item["duration_seconds"] for item in run_plan) == 1800
    assert {item["target_zone"]["type"] for item in bike_plan} == {"power"}
    assert {item["target_zone"]["type"] for item in run_plan} == {"pace"}
    assert bike_card["plan_vs_fact"]["summary"]["planned_steps"] == 1
    assert run_card["plan_vs_fact"]["summary"]["planned_steps"] == 1
    assert bike_card["plan_vs_fact"]["summary"]["planned_duration_minutes"] == 70.0
    assert bike_card["plan_vs_fact"]["summary"]["actual_duration_minutes"] == 70.0
    assert bike_card["plan_vs_fact"]["summary"]["planned_tss"] == 57.0
    assert bike_card["plan_vs_fact"]["summary"]["actual_tss"] == 57.0
    assert run_card["plan_vs_fact"]["summary"]["planned_duration_minutes"] == 30.0
    assert run_card["plan_vs_fact"]["summary"]["actual_duration_minutes"] == 30.0
    assert run_card["plan_vs_fact"]["summary"]["planned_tss"] == 21.0
    assert run_card["plan_vs_fact"]["summary"]["actual_tss"] == 21.0


def test_activity_detail_renders_leg_duration_and_tss_comparison() -> None:
    page = (ROOT / "web/app/activities/[id]/ActivityDetail.tsx").read_text(encoding="utf-8")

    assert "planVsFact.summary.planned_duration_minutes" in page
    assert "Длительность: факт" in page
    assert "planVsFact.summary.planned_tss" in page
    assert "Нагрузка: факт" in page


def test_activity_card_plan_vs_fact_null_without_plan(tmp_path, monkeypatch):
    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "plan-vs-fact-noplan.db"))
    _seed_activity(db)
    monkeypatch.setattr(
        activities_router, "fetch_activity_intervals", lambda db, aid: None
    )

    card = activities_router.get_activity_card("act-1", db=db)

    assert card["activity"]["planned_intervals"] is None
    assert card["activity"]["plan_vs_fact"] is None


def test_activity_card_passes_sport_and_profile_to_intensity_matcher(
    tmp_path, monkeypatch
):
    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "plan-vs-fact-intensity.db"))
    _seed_activity(db)
    _seed_plan_match(db)
    db.save_athlete_profile(
        {"ftp": 200, "weight_kg": 75, "lthr": 160, "source": "test"}
    )
    monkeypatch.setattr(
        activities_router,
        "fetch_activity_intervals",
        lambda db, aid: {
            "source": "intervals",
            "intervals": [_actual(720)],
            "groups": [],
        },
    )
    captured = {}

    def fake_match(planned, actual, **context):
        captured.update(context)
        return {"matches": [], "step_matches": [], "summary": {}}

    from services import activity_plan_comparison
    monkeypatch.setattr(activity_plan_comparison, "match_plan_vs_fact", fake_match)

    activities_router.get_activity_card("act-1", db=db)

    assert captured["sport"] == "bike"
    assert captured["actual_source"] == "intervals"
    assert captured["athlete_profile"]["ftp"] == 200


def test_activity_card_timeline_alignment_ui_contract() -> None:
    page = Path("web/app/activities/[id]/ActivityDetail.tsx").read_text(encoding="utf-8")
    types = Path("web/lib/types.ts").read_text(encoding="utf-8")

    assert "step_matches: PlanVsFactMatch[]" in types
    assert "source_interval_count?: number" in types
    assert 'alignment_mode: "timeline" | "work_intervals"' in types
    assert "Этапы по длительности" in page
    assert "Плановая цель" in page
    assert "Фактическая интенсивность" in page
    assert "Высота: интенсивность относительно порога" in page
    assert "planVsFact.step_matches" in page
    assert "matchedFactStripSegments" in page
    assert "divisionsPct" in page
    assert "sourceDivisions(actual, index > 0)" in page
    assert "border-ink/40" in Path(
        "web/components/WorkoutStrip.tsx"
    ).read_text(encoding="utf-8")


# --- #460: приоритет кругов Garmin над автодетектом провайдера ---------------


def _garmin_laps_2026_08_17():
    """Круги устройства из кейса 2026-08-17: сплошная шкала, шаги в целевых зонах."""
    specs = [
        (0, 343, 360, 94, 109),
        (360, 633.5, 633.5, 117, 125),
        (993.5, 622, 622, 117, 129),
        (1615.5, 64, 64.5, 117, 131),
        (1680, 359, 360, 129, 136),
        (2040, 360, 360, 69, 122),
        (2400, 3.7, 3.7, 35, 117),
    ]
    return [
        {
            "start_index": start,
            "moving_time": moving,
            "elapsed_time": elapsed,
            "average_watts": watts,
            "average_heartrate": hr,
        }
        for start, moving, elapsed, watts, hr in specs
    ]


def test_select_actual_structure_prefers_garmin_laps_over_provider_block():
    from models.plan_vs_fact import select_actual_structure

    payload = {
        "source": "intervals",
        "intervals": [
            {
                "start_index": 0,
                "moving_time": 2405,
                "elapsed_time": 2405,
                "average_watts": 107,
                "average_heartrate": 124,
            }
        ],
        "groups": [],
        "garmin_laps": _garmin_laps_2026_08_17(),
    }

    intervals, source = select_actual_structure(payload)

    assert source == "garmin"
    assert len(intervals) == 7


def test_select_actual_structure_keeps_provider_intervals_without_laps():
    from models.plan_vs_fact import select_actual_structure

    intervals, source = select_actual_structure(
        {"source": "intervals", "intervals": [_actual(715)], "groups": []}
    )
    assert source == "intervals"
    assert intervals == [_actual(715)]

    laps = _garmin_laps_2026_08_17()
    intervals, source = select_actual_structure({"source": "garmin", "intervals": laps})
    assert source == "garmin"
    assert intervals == laps

    assert select_actual_structure(None) == ([], None)


def test_activity_card_prefers_garmin_laps_over_single_provider_block(
    tmp_path, monkeypatch
):
    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "plan-vs-fact-laps.db"))
    _seed_activity(db)
    _seed_plan_match(
        db,
        intervals=[
            _planned_rest(360),
            _planned_work(
                1320,
                target_zone={"type": "power", "relative_low": 0.60, "relative_high": 0.76},
            ),
            _planned_work(
                360,
                target_zone={"type": "power", "relative_low": 0.67, "relative_high": 0.83},
            ),
            _planned_rest(360),
        ],
    )
    monkeypatch.setattr(
        activities_router,
        "fetch_activity_intervals",
        lambda db, aid: {
            "source": "intervals",
            "intervals": [
                {
                    "start_index": 0,
                    "moving_time": 2405,
                    "elapsed_time": 2405,
                    "average_watts": 107,
                    "average_heartrate": 124,
                }
            ],
            "groups": [],
            "garmin_laps": _garmin_laps_2026_08_17(),
        },
    )

    card = activities_router.get_activity_card("act-1", db=db)
    plan_vs_fact = card["activity"]["plan_vs_fact"]

    assert plan_vs_fact["alignment_mode"] == "timeline"
    assert plan_vs_fact["summary"]["actual_intervals"] == 7
    assert plan_vs_fact["summary"]["matched_steps"] == 4
    assert all(
        match["actual"] is not None for match in plan_vs_fact["step_matches"]
    )
    aerobic = plan_vs_fact["step_matches"][1]
    assert aerobic["actual"]["moving_time"] == 1320  # круги 2–4 (22:00) с округлением до секунды
    assert abs(aerobic["duration_delta"]) < 0.01


# --- #461: успешная повторная доставка до старта гасит флаг рассинхрона ------


def _replan_case():
    match = {"session_date": "2026-08-17", "base_checkpoint_id": 119}
    checkpoint = {"checkpoint_source": "recovery_replan"}
    earlier = {
        "checkpoint_id": 118,
        "dates": ["2026-08-17"],
        "created_at": "2026-08-11 20:08:02",
    }
    return match, checkpoint, earlier


def test_plan_replanned_after_delivery_suppressed_by_pre_start_redelivery():
    from models.plan_vs_fact import plan_replanned_after_delivery

    match, checkpoint, earlier = _replan_case()
    deliveries = [
        earlier,
        {
            "checkpoint_id": 119,
            "dates": ["2026-08-17"],
            "created_at": "2026-08-17 05:48:02",
            "status": "success",
        },
    ]

    result = plan_replanned_after_delivery(
        match, checkpoint, deliveries, activity_started_at="2026-08-17T16:54:23Z"
    )

    assert result is None


def test_plan_replanned_after_delivery_kept_when_redelivery_after_start():
    from models.plan_vs_fact import plan_replanned_after_delivery

    match, checkpoint, earlier = _replan_case()
    deliveries = [
        earlier,
        {
            "checkpoint_id": 119,
            "dates": ["2026-08-17"],
            "created_at": "2026-08-17 18:00:00",
            "status": "success",
        },
    ]

    result = plan_replanned_after_delivery(
        match, checkpoint, deliveries, activity_started_at="2026-08-17T16:54:23Z"
    )

    assert result is not None
    assert result["delivery_checkpoint_id"] == 118


def test_plan_replanned_after_delivery_kept_when_redelivery_not_success():
    from models.plan_vs_fact import plan_replanned_after_delivery

    match, checkpoint, earlier = _replan_case()
    deliveries = [
        earlier,
        {
            "checkpoint_id": 119,
            "dates": ["2026-08-17"],
            "created_at": "2026-08-17 05:48:02",
            "status": "failed",
        },
    ]

    result = plan_replanned_after_delivery(
        match, checkpoint, deliveries, activity_started_at="2026-08-17T16:54:23Z"
    )

    assert result is not None


def test_plan_replanned_after_delivery_kept_without_activity_start():
    from models.plan_vs_fact import plan_replanned_after_delivery

    match, checkpoint, earlier = _replan_case()

    result = plan_replanned_after_delivery(
        match, checkpoint, [earlier], activity_started_at=None
    )

    assert result is not None


def test_activity_card_suppresses_desync_warning_after_pre_start_redelivery(
    tmp_path, monkeypatch
):
    import json as _json
    import sqlite3

    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "replan-prestart.db"))
    _seed_activity(db)
    today = datetime.now().strftime("%Y-%m-%d")
    conn = sqlite3.connect(db.db_path)
    try:
        conn.execute(
            "UPDATE activities SET started_at_utc = ? WHERE activity_id = 'act-1'",
            (f"{today}T16:54:23Z",),
        )
        conn.execute(
            """INSERT INTO planning_checkpoints
               (id, goal_type, distance, weeks_to_race, checkpoint_data, created_at)
               VALUES (76, 'triathlon', 'olympic', 8, ?, '2026-08-08T05:00:00')""",
            (_json.dumps({"checkpoint_source": "initial_plan", "goal_plan_snapshot": {}}),),
        )
        conn.execute(
            """INSERT INTO planning_checkpoints
               (id, goal_type, distance, weeks_to_race, checkpoint_data, created_at)
               VALUES (77, 'triathlon', 'olympic', 8, ?, ?)""",
            (
                _json.dumps({"checkpoint_source": "recovery_replan", "goal_plan_snapshot": {}}),
                f"{today}T05:48:01",
            ),
        )
        conn.execute(
            """INSERT INTO coach_proposals
               (date, action, status, params_json, preview_json, result_json, created_at)
               VALUES (?, 'recovery_replan', 'approved', '{}', '{}', ?, '2026-08-08T06:41:10')""",
            (
                today,
                _json.dumps(
                    {
                        "delivery": {
                            "status": "success",
                            "checkpoint_id": 76,
                            "dates": [today],
                        }
                    }
                ),
            ),
        )
        conn.execute(
            """INSERT INTO coach_proposals
               (date, action, status, params_json, preview_json, result_json, created_at)
               VALUES (?, 'recovery_replan', 'approved', '{}', '{}', ?, ?)""",
            (
                today,
                _json.dumps(
                    {
                        "delivery": {
                            "status": "success",
                            "checkpoint_id": 77,
                            "dates": [today],
                        }
                    }
                ),
                f"{today}T05:48:02",
            ),
        )
        conn.commit()
    finally:
        conn.close()
    _seed_plan_match(db, base_checkpoint_id=77)
    monkeypatch.setattr(
        activities_router, "fetch_activity_intervals", lambda db, aid: None
    )

    card = activities_router.get_activity_card("act-1", db=db)

    assert card["activity"]["plan_vs_fact"]["plan_replanned_after_delivery"] is None


# --- #462: нарезка фактической структуры по стримам --------------------------


def _streams(watts, heartrate=None, distance=None):
    streams = [
        {"type": "time", "data": list(range(len(watts)))},
        {"type": "watts", "data": watts},
    ]
    if heartrate is not None:
        streams.append({"type": "heartrate", "data": heartrate})
    if distance is not None:
        streams.append({"type": "distance", "data": distance})
    return streams


def test_structure_from_streams_slices_planned_steps():
    from models.plan_vs_fact import structure_from_streams

    watts = [0] * 10 + [100] * 60 + [150] * 60
    streams = _streams(
        watts,
        heartrate=[70] * 10 + [110] * 60 + [130] * 60,
        distance=[i * 7.0 for i in range(130)],
    )
    planned = [
        {"type": "rest", "duration_seconds": 60},
        {"type": "work", "duration_seconds": 60},
    ]

    structure = structure_from_streams(planned, streams)

    assert len(structure) == 2
    first, second = structure
    assert first["start_index"] == 0  # холостой префикс записи вырезан из шкалы
    assert first["moving_time"] == 60
    assert first["elapsed_time"] == 60
    assert first["average_watts"] == 100
    assert first["average_heartrate"] == 110
    assert first["distance_km"] == 0.41  # окно [10, 70): 59 сэмплов по 7 м
    assert second["start_index"] == 60
    assert second["average_watts"] == 150


def test_structure_from_streams_stops_when_stream_ends():
    from models.plan_vs_fact import structure_from_streams

    watts = [0] * 10 + [100] * 60  # хватило только на первый шаг
    streams = _streams(watts)

    structure = structure_from_streams(
        [
            {"type": "work", "duration_seconds": 60},
            {"type": "work", "duration_seconds": 60},
        ],
        streams,
    )

    assert len(structure) == 1


def test_structure_from_streams_requires_power_or_hr():
    from models.plan_vs_fact import structure_from_streams

    streams = [{"type": "time", "data": list(range(100))}]

    assert (
        structure_from_streams([{"type": "work", "duration_seconds": 60}], streams)
        == []
    )


def test_match_plan_vs_fact_with_stream_structure():
    from models.plan_vs_fact import structure_from_streams

    watts = [0] * 10 + [100] * 60 + [150] * 60 + [0] * 5
    streams = _streams(watts, heartrate=[70] * 10 + [110] * 60 + [130] * 65)
    planned = [
        _planned_rest(60),
        _planned_work(
            60, target_zone={"type": "power", "relative_low": 0.5, "relative_high": 0.9}
        ),
    ]

    result = match_plan_vs_fact(
        planned, structure_from_streams(planned, streams), actual_source="streams"
    )

    assert result["alignment_mode"] == "timeline"
    assert result["summary"]["matched_steps"] == 2


def test_activity_card_uses_stream_structure_for_degenerate_provider_block(
    tmp_path, monkeypatch
):
    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "plan-vs-fact-streams.db"))
    _seed_activity(db)
    _seed_plan_match(db)
    monkeypatch.setattr(
        activities_router,
        "fetch_activity_intervals",
        lambda db, aid: {
            "source": "intervals",
            "intervals": [
                {
                    "start_index": 0,
                    "moving_time": 1680,
                    "elapsed_time": 1680,
                    "average_watts": 107,
                }
            ],
            "groups": [],
            "garmin_laps": [],
            "paired_event_id": 129681128,
            "compliance": 87.9,
        },
    )
    synthetic = [
        {"start_index": 0, "moving_time": 715, "elapsed_time": 720, "average_watts": 120},
        {"start_index": 720, "moving_time": 235, "elapsed_time": 240, "average_watts": 90},
        {"start_index": 960, "moving_time": 718, "elapsed_time": 720, "average_watts": 125},
    ]
    monkeypatch.setattr(
        activities_router,
        "fetch_stream_structure",
        lambda db, aid, planned: synthetic,
    )

    card = activities_router.get_activity_card("act-1", db=db)

    plan_vs_fact = card["activity"]["plan_vs_fact"]
    assert plan_vs_fact["summary"]["actual_intervals"] == 3
    assert plan_vs_fact["summary"]["matched"] == 2
    assert card["activity"]["intervals"]["compliance"] == 87.9


def test_activity_card_keeps_structured_provider_intervals(tmp_path, monkeypatch):
    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "plan-vs-fact-structured.db"))
    _seed_activity(db)
    _seed_plan_match(db)
    monkeypatch.setattr(
        activities_router,
        "fetch_activity_intervals",
        lambda db, aid: {
            "source": "intervals",
            "intervals": [_actual(715), _actual(722), _actual(718)],
            "groups": [],
            "garmin_laps": [],
            "paired_event_id": 129681128,
        },
    )
    stream_calls = []
    monkeypatch.setattr(
        activities_router,
        "fetch_stream_structure",
        lambda db, aid, planned: stream_calls.append(aid) or [],
    )

    card = activities_router.get_activity_card("act-1", db=db)

    assert stream_calls == []  # структурированный автодетект не подменяется
    plan_vs_fact = card["activity"]["plan_vs_fact"]
    assert plan_vs_fact["summary"]["actual_intervals"] == 3


def test_activity_card_skips_streams_when_not_paired(tmp_path, monkeypatch):
    from api.routers import activities as activities_router
    from data.database import Database

    db = Database(str(tmp_path / "plan-vs-fact-unpaired.db"))
    _seed_activity(db)
    _seed_plan_match(db)
    monkeypatch.setattr(
        activities_router,
        "fetch_activity_intervals",
        lambda db, aid: {
            "source": "intervals",
            "intervals": [],
            "groups": [],
            "garmin_laps": [],
        },
    )
    stream_calls = []
    monkeypatch.setattr(
        activities_router,
        "fetch_stream_structure",
        lambda db, aid, planned: stream_calls.append(aid) or [],
    )

    card = activities_router.get_activity_card("act-1", db=db)

    assert stream_calls == []  # без спаривания нарезка не вызывается
    plan_vs_fact = card["activity"]["plan_vs_fact"]
    assert plan_vs_fact["summary"]["actual_intervals"] == 0


def test_activity_card_compliance_ui_contract() -> None:
    page = Path("web/app/activities/[id]/ActivityDetail.tsx").read_text(encoding="utf-8")
    types = Path("web/lib/types.ts").read_text(encoding="utf-8")

    assert "compliance?: number | null" in types
    assert "Intervals.icu: соответствие" in page


def test_coach_and_card_share_cached_step_comparison(tmp_path, monkeypatch):
    """A synthetic provider aggregate must not hide the device's eight laps."""
    from api.routers import activities as activities_router
    from data.database import Database
    from models.ai_tools import AITools
    from models.coach_tool_presenter import format_tool_result

    db = Database(str(tmp_path / "synthetic-782.db"))
    _seed_activity(db)
    db.save_athlete_profile({"ftp": 200, "source": "test"})
    _seed_plan_match(db, intervals=[
        {"type": "warmup", "duration_seconds": 300, "name": "Warmup"},
        {"type": "work", "duration_seconds": 1200, "name": "Work"},
        {"type": "cooldown", "duration_seconds": 300, "name": "Cooldown",
         "target_zone": {"type": "power", "relative_low": 0.4, "relative_high": 0.6}},
    ])
    laps = [{"start_index": i * 225, "moving_time": 225, "elapsed_time": 225,
             "average_watts": 180 if i < 7 else 220, "average_heartrate": 135} for i in range(8)]
    cache = {"source": "intervals", "intervals": [{"start_index": 0,
             "moving_time": 1800, "elapsed_time": 1800}], "garmin_laps": laps}
    monkeypatch.setattr(db, "get_activity_intervals", lambda aid: cache)
    monkeypatch.setattr(activities_router, "fetch_activity_intervals", lambda db, aid: cache)
    monkeypatch.setattr(activities_router, "fetch_stream_structure", lambda *args: pytest.fail("network"))
    card = activities_router.get_activity_card("act-1", db=db)["activity"]
    import requests
    monkeypatch.setattr(requests.sessions.Session, "request", lambda *args, **kwargs: pytest.fail("network"))
    cache["compliance"] = 91.9
    result = AITools(db).get_activity_structure(activity_id="act-1")
    activity = result["activities"][0]
    assert activity["source"] == "garmin"
    for actual, expected in zip(activity["plan_vs_fact"]["steps"], card["plan_vs_fact"]["step_matches"]):
        assert actual["matched"] == expected["matched"]
        assert all(expected["planned"].get(key) == value for key, value in actual["planned"].items())
        assert all(expected["actual"].get(key) == value for key, value in actual["actual"].items())
        assert all(expected["intensity"].get(key) == value for key, value in actual["intensity"].items())
    assert card["plan_vs_fact"]["summary"]["matched_steps"] == 3
    formatted = format_tool_result("get_activity_structure", result)
    assert activity["plan_vs_fact"]["steps"][-1]["intensity"]["status"] == "above"
    assert "Cooldown" in formatted
    assert "40–60% FTP" in formatted
    assert "выше цели" in formatted
    assert "180 Вт, 135 уд/мин; сравнение недоступно" in formatted
    assert "Вт" in formatted
    assert "соответствие плану 92% (вся сессия)" in formatted
    assert "None" not in formatted and "{'" not in formatted
    assert "Garmin" in formatted


def test_coach_does_not_attribute_single_session_aggregate_to_a_multistep_plan(tmp_path, monkeypatch):
    from data.database import Database
    from models.ai_tools import AITools
    from models.coach_tool_presenter import format_tool_result

    db = Database(str(tmp_path / "synthetic-aggregate.db"))
    _seed_activity(db)
    _seed_plan_match(db, intervals=[_planned_rest(360), _planned_work(2700), _planned_rest(360)])
    monkeypatch.setattr(db, "get_activity_intervals", lambda aid: {
        "source": "intervals", "intervals": [{"moving_time": 3420}],
    })
    result = AITools(db).get_activity_structure(activity_id="act-1")
    assert result["activities"][0]["plan_vs_fact"] is None
    assert "этапы оценить нельзя" in format_tool_result("get_activity_structure", result)


def test_coach_without_confirmed_match_keeps_facts(tmp_path, monkeypatch):
    from data.database import Database
    from models.ai_tools import AITools
    from models.coach_tool_presenter import format_tool_result

    db = Database(str(tmp_path / "synthetic-no-match.db"))
    _seed_activity(db)
    monkeypatch.setattr(db, "get_activity_intervals", lambda aid: {
        "source": "garmin", "intervals": [{"moving_time": 300, "average_watts": 120}],
    })
    result = AITools(db).get_activity_structure(activity_id="act-1")
    activity = result["activities"][0]
    assert activity["plan_vs_fact"] is None
    assert activity["intervals"][0]["avg_watts"] == 120
    assert "этапы оценить нельзя" in format_tool_result("get_activity_structure", result)


def test_coach_single_step_can_use_one_provider_interval(tmp_path, monkeypatch):
    from data.database import Database
    from models.ai_tools import AITools

    db = Database(str(tmp_path / "synthetic-single-step.db"))
    _seed_activity(db)
    _seed_plan_match(db, intervals=[_planned_work(600)])
    monkeypatch.setattr(db, "get_activity_intervals", lambda aid: {
        "source": "intervals", "intervals": [{"moving_time": 600}],
    })
    activity = AITools(db).get_activity_structure(activity_id="act-1")["activities"][0]
    assert activity["plan_vs_fact"]["steps"][0]["matched"] is True


def test_coach_malformed_cache_never_compares_partial_rows(tmp_path, monkeypatch):
    from data.database import Database
    from models.ai_tools import AITools

    db = Database(str(tmp_path / "synthetic-malformed.db"))
    _seed_activity(db)
    _seed_plan_match(db, intervals=[_planned_work(600)])
    cache = {"source": "intervals", "intervals": [None, {"moving_time": 600}]}
    monkeypatch.setattr(db, "get_activity_intervals", lambda aid: cache)
    activity = AITools(db).get_activity_structure(activity_id="act-1")["activities"][0]
    assert activity["plan_vs_fact"] is None
    assert activity["intervals"][0]["duration_seconds"] == 600
    cache.update(intervals=[{"moving_time": 600}], garmin_laps=[None])
    activity = AITools(db).get_activity_structure(activity_id="act-1")["activities"][0]
    assert activity["plan_vs_fact"] is None
    assert activity["source"] == "intervals"
    assert activity["intervals"][0]["duration_seconds"] == 600


def test_coach_legacy_provider_aggregate_does_not_prove_multistep_plan(tmp_path, monkeypatch):
    from data.database import Database
    from models.ai_tools import AITools

    db = Database(str(tmp_path / "synthetic-legacy.db"))
    _seed_activity(db)
    _seed_plan_match(db, intervals=[_planned_rest(360), _planned_work(2700), _planned_rest(360)])
    monkeypatch.setattr(db, "get_intervals_provider_activity_id", lambda aid: "synthetic-provider")
    monkeypatch.setattr(db, "get_activity_intervals", lambda aid: {"analyzed": "2026-09-24T12:00:00Z", "intervals": [{"moving_time": 3420}]})
    activity = AITools(db).get_activity_structure(activity_id="act-1")["activities"][0]
    assert activity["source"] == "intervals"
    assert activity["plan_vs_fact"] is None


def test_coach_work_only_matches_keep_unassessed_plan_steps(tmp_path, monkeypatch):
    from data.database import Database
    from models.ai_tools import AITools
    from models.coach_narrative_evidence import (
        build_coach_narrative_evidence,
        validate_coach_narrative,
    )
    from models.coach_tool_presenter import format_tool_result

    db = Database(str(tmp_path / "work-only.db"))
    _seed_activity(db)
    _seed_plan_match(db, intervals=[
        {**_planned_rest(300), "segment_kind": "warmup", "name": "Warmup"},
        _planned_work(180),
        {**_planned_rest(100), "name": "Recovery"},
        _planned_work(180),
        {**_planned_rest(300), "segment_kind": "cooldown", "name": "Cooldown"},
    ])
    cache = {"source": "intervals", "intervals": [_actual(180), _actual(180)]}
    monkeypatch.setattr(db, "get_activity_intervals", lambda _: cache)

    result = AITools(db).get_activity_structure(activity_id="act-1")
    evidence = build_coach_narrative_evidence(
        readiness_snapshot={},
        tool_results=[{
            "tool_name": "get_activity_structure",
            "success": True,
            "raw_result": result,
        }],
        athlete_timezone="Europe/Moscow",
    )
    verdict = validate_coach_narrative("Все этапы выполнены.", evidence)
    assert verdict.outcome == "replaced"
    assert "ACTIVITY_STRUCTURE_CLAIM_UNSUPPORTED" in verdict.reason_codes

    steps = result["activities"][0]["plan_vs_fact"]["steps"]
    assert [step["matched"] for step in steps] == [False, True, False, True, False]
    assert [step["actual"] for step in steps[::2]] == [{}, {}, {}]
    formatted = format_tool_result("get_activity_structure", result)
    for name in ("Warmup", "Recovery", "Cooldown"):
        line = next(line for line in formatted.splitlines() if line.startswith(f"- {name}:"))
        assert "не оценён" in line
