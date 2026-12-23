"""Behavior contract for issues #158/#174: canonical daily decision snapshot.

Специфицирует композицию канонического readiness snapshot, salience-gate
(RecoveryReplanLoop) и активного плана в один утренний payload с каскадом
состояний no_plan → data_gap → conflict_actionable/conflict_unactionable → silence.
Contributor-safe:
временный SQLite, отчёт gate и snapshot подменяются monkeypatch там, где
нужен управляемый исход (тот же паттерн, что tests/smoke/test_recovery_replan_loop.py).
"""
from __future__ import annotations
from tests.planning_fixtures import seed_checkpoint, pin_day

import sqlite3
from datetime import date, datetime, timedelta

import pytest

from data.database import Database
from models.planning_checkpoints import build_planning_checkpoint


def _goal_plan(today: date, *, target_days_until: int = 0, target_role: str = "quality") -> dict:
    monday = today - timedelta(days=today.weekday())
    target_date = today + timedelta(days=target_days_until)
    daily_plan = []
    templates = []
    for index in range(21):
        session_date = monday + timedelta(days=index)
        is_target = session_date == target_date
        role = target_role if is_target else ("off" if index % 7 == 0 else "easy")
        sport = "bike" if is_target else ("off" if role == "off" else "run")
        total_tss = 60.0 if is_target else (0.0 if role == "off" else 20.0)
        parts = {} if role == "off" else {sport: total_tss}
        daily_plan.append(
            (datetime.combine(session_date, datetime.min.time()), total_tss, parts)
        )
        templates.append(
            {
                "date": session_date.isoformat(),
                "week_index": index // 7,
                "day_index": index % 7,
                "phase": "Build",
                "session_role": role,
                "session_focus": "Качество • вело" if is_target else "Лёгкая • бег",
                "sport": sport,
                "sport_label": "вело" if is_target else "бег",
                "duration_minutes": 60 if is_target else 30,
                "export_name": "Quality bike" if is_target else "Easy run",
            }
        )

    weekly_summary = []
    for week_index in range(3):
        start = week_index * 7
        weekly_summary.append(
            {
                "week_start": monday + timedelta(days=start),
                "phase": "Build",
                "weekly_tss": int(sum(row[1] for row in daily_plan[start : start + 7])),
                "capacity_tss": 250,
                "adjustment_note": "—",
            }
        )

    return {
        "goal_type": "Триатлон",
        "distance": "Олимпийка",
        "event_date": (today + timedelta(days=70)).isoformat(),
        "weeks_to_race": 10,
        "start_week": monday,
        "weekly_tss_plan": [row["weekly_tss"] for row in weekly_summary],
        "base_weekly_tss_plan": [row["weekly_tss"] for row in weekly_summary],
        "phases": ["Build", "Build", "Build"],
        "daily_plan": daily_plan,
        "session_templates": templates,
        "weekly_summary": weekly_summary,
        "constraint_summary": {
            "current_tsb": -18.0,
            "load_state": "fatigued",
            "load_state_label": "Накопленная усталость",
            "notes": [],
        },
        "near_term_edit_version": 0,
        "near_term_edit_rollback_target_checkpoint_id": None,
    }


def _empty_activation_plan(today: date) -> dict:
    goal_plan = _goal_plan(today, target_role="activation")
    target_index = next(
        index
        for index, template in enumerate(goal_plan["session_templates"])
        if template["date"] == today.isoformat()
    )
    goal_plan["daily_plan"][target_index] = (
        datetime.combine(today, datetime.min.time()),
        0.0,
        {},
    )
    goal_plan["session_templates"][target_index].update(
        {
            "sport": "off",
            "sport_label": "отдых",
            "duration_minutes": 0,
            "total_tss": 0.0,
            "allocated_parts": {},
            "sessions": [],
        }
    )
    return goal_plan


def _session(today: date, *, days_until: int, role: str, tss: float = 20.0) -> dict:
    session_date = today + timedelta(days=days_until)
    return {
        "date": session_date.isoformat(),
        "days_until": days_until,
        "role": role,
        "tss": tss,
        "name": "Качество • вело" if role == "quality" else "Лёгкая • бег",
        "sport_label": "вело" if role == "quality" else "бег",
        "phase": "Build",
    }


def _report(
    today: date,
    *,
    sessions: list[dict] | None = None,
    conflicts: list[dict] | None = None,
    data_gap: bool = False,
    score: float | None = 72.0,
    status: str = "ready",
) -> dict:
    sessions = sessions or []
    conflicts = conflicts or []
    return {
        "as_of": today.isoformat(),
        "horizon_days": 4,
        "base_horizon_days": 3,
        "lookahead_policy": "base_plus_nearest_quality",
        "horizon_extended_for_quality": False,
        "quality_lookahead_session": None,
        "readiness": {
            "score": None if data_gap else score,
            "status": "unknown" if data_gap else status,
            "confidence": 0.0 if data_gap else 0.8,
        },
        "sessions_evaluated": sessions,
        "conflicts": conflicts,
        "silence": not conflicts,
        "data_gap": data_gap,
        "reason": "Недостаточно данных." if data_gap else (
            "Готовность low расходится с планом." if conflicts else "План и состояние согласны."
        ),
    }


def _conflict_for(session: dict, *, status: str = "low", severity: str = "high") -> dict:
    return {
        "date": session["date"],
        "days_until": session["days_until"],
        "severity": severity,
        "kind": f"{status}_readiness_{session['role']}_session",
        "session": {
            "name": session["name"],
            "role": session["role"],
            "tss": session["tss"],
            "sport_label": session["sport_label"],
        },
        "evidence": [
            "Готовность 35/100 (low): HRV -18% к базе",
            "Сегодня: Качество • вело, 60 TSS",
        ],
    }


def _snapshot(
    *,
    score: float | None = 72.0,
    status: str = "ready",
    intervention_score: float | None = 38.0,
    freshness_state: str = "provisional",
    intervention_blocked_reason: str | None = None,
) -> dict:
    factor = {
        "key": "hrv",
        "label": "HRV",
        "evidence": "HRV 41 (+17% к базе)",
        "score": 70.0,
        "intervention_score_input": 70.0,
        "as_of": "2026-07-09",
        "observation_as_of": "2026-07-08",
        "age_days": 1,
        "observation_status": "outdated",
        "intervention_eligible": False,
        "evidence_kind": "measurement",
        "source": "rmssd",
    }
    return {
        "score": score,
        "status": status if score is not None else "unknown",
        "computed_at": None,
        "is_provisional": False,
        "source_completeness": 1.0,
        "factors": [dict(factor)],
        "missing_inputs": [],
        "stale": False,
        "reason": "Readiness рассчитан по полному набору основных recovery-сигналов.",
        "drivers": [dict(factor)],
        "tsb": {"ctl": 18.7, "atl": 36.2, "tsb": -17.5, "window_days": 90},
        "confidence": 0.8,
        # Issue #557 M5 (slice 5a): additive freshness/intervention channel.
        "intervention_score": intervention_score,
        "intervention_confidence": 0.6 if intervention_score is not None else 0.0,
        "eligible_inputs": ["resting_hr", "tsb"] if intervention_score is not None else [],
        "ineligible_inputs": [
            {"key": "hrv", "observation_status": "outdated", "reason": "observation_outdated"}
        ],
        "intervention_blocked_reason": intervention_blocked_reason,
        "freshness": {
            "state": freshness_state,
            "anchor": "2026-07-09",
            "confirmed_today": ["resting_hr"],
            "outdated": ["hrv"],
            "unverified": ["sleep"],
            "invalid": [],
            "missing": [],
            "intervention_eligible": ["resting_hr", "tsb"],
            "blocked_reason": intervention_blocked_reason,
        },
    }


def _patch_report(monkeypatch, report: dict) -> None:
    from api import recovery_replan_loop as loop_module

    monkeypatch.setattr(loop_module, "build_readiness_conflict_report", lambda _db: report)


def _patch_snapshot(monkeypatch, snapshot: dict) -> None:
    from api import today_snapshot as today_module

    monkeypatch.setattr(today_module, "build_readiness_snapshot", lambda _db, **_kwargs: snapshot)


def test_today_empty_db_is_no_plan(tmp_path) -> None:
    from api.routers.today import today_view

    db = Database(str(tmp_path / "empty.db"))
    payload = today_view(db=db)

    assert payload["state"] == "no_plan"
    assert payload["snapshot_version"] == "today_decision_snapshot_v2"
    assert payload["primary_action"]["kind"] == "open_planning"
    assert payload["decision_story"]["next_action"]["kind"] == "open_planning"
    assert payload["decision_story"]["schema_version"] == "today_decision_story_v1"
    assert payload["proposal"]["relation"] == "none"
    assert payload["forecast"]["affects_decision"] is False
    assert payload["pending_proposal"] is None
    assert payload["session"] is None
    assert payload["reason"]
    assert payload["readiness_source"] == "canonical_snapshot"
    assert payload["operational_state"]["status"] == "empty"


def test_today_projects_freshness_and_intervention_fields(tmp_path, monkeypatch) -> None:
    """Issue #557 M5 slice 5a: /today must expose the additive readiness channel."""
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "readiness_channel.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    _patch_report(monkeypatch, _report(today))
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)
    readiness = payload["readiness"]

    # Legacy keys are untouched.
    assert readiness["score"] == 72.0
    assert readiness["confidence"] == 0.8
    assert readiness["source_completeness"] == 1.0
    assert readiness["stale"] is False
    assert readiness["is_provisional"] is False

    # Additive channel.
    assert readiness["intervention_score"] == 38.0
    assert readiness["intervention_confidence"] == 0.6
    assert readiness["eligible_inputs"] == ["resting_hr", "tsb"]
    assert readiness["ineligible_inputs"] == [
        {"key": "hrv", "observation_status": "outdated", "reason": "observation_outdated"}
    ]
    assert readiness["intervention_blocked_reason"] is None

    freshness = readiness["freshness"]
    assert freshness["state"] == "provisional"
    assert freshness["anchor"] == "2026-07-09"
    assert freshness["confirmed_today"] == ["resting_hr"]
    assert freshness["outdated"] == ["hrv"]
    assert freshness["unverified"] == ["sleep"]
    assert freshness["invalid"] == []
    assert freshness["intervention_eligible"] == ["resting_hr", "tsb"]

    # Drivers carry the per-factor provenance the UI renders as dates.
    driver = readiness["drivers"][0]
    assert driver["observation_as_of"] == "2026-07-08"
    assert driver["as_of"] == "2026-07-09"
    assert driver["age_days"] == 1
    assert driver["observation_status"] == "outdated"
    assert driver["intervention_eligible"] is False
    assert driver["evidence_kind"] == "measurement"
    assert driver["source"] == "rmssd"


def test_today_readiness_keeps_the_data_gap_freshness_verdict(tmp_path, monkeypatch) -> None:
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "readiness_data_gap.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    _patch_report(monkeypatch, _report(today))
    _patch_snapshot(
        monkeypatch,
        _snapshot(
            intervention_score=None,
            freshness_state="data_gap",
            intervention_blocked_reason="no_confirmed_today_primary_recovery_measurement",
        ),
    )

    readiness = today_view(db=db)["readiness"]

    # The descriptive score still exists, but the freshness verdict says the
    # intervention channel has nothing to stand on.
    assert readiness["score"] == 72.0
    assert readiness["freshness"]["state"] == "data_gap"
    assert readiness["intervention_score"] is None
    assert readiness["intervention_confidence"] == 0.0
    assert readiness["eligible_inputs"] == []
    assert (
        readiness["intervention_blocked_reason"]
        == "no_confirmed_today_primary_recovery_measurement"
    )


def test_today_data_gap_names_reason_without_proposal(tmp_path, monkeypatch) -> None:
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "gap.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    _patch_report(monkeypatch, _report(today, data_gap=True))
    _patch_snapshot(monkeypatch, _snapshot(score=None))

    payload = today_view(db=db)

    assert payload["state"] == "data_gap"
    assert "Недостаточно" in payload["reason"]
    assert payload["pending_proposal"] is None
    assert payload["readiness"] is None
    assert payload["session"]["date"] == today.isoformat()
    assert payload["session"]["role"] == "quality"
    assert payload["session"]["session_id"]
    assert payload["primary_action"]["kind"] == "sync_or_wait"
    assert payload["decision_story"]["next_action"]["kind"] == "sync_or_wait"
    assert "Синхронизируйте" in payload["decision_story"]["next_action"]["summary"]


def test_today_silence_projects_day_session_and_canonical_readiness(
    tmp_path, monkeypatch
) -> None:
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "silence.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today, target_role="easy")))
    day_session = _session(today, days_until=0, role="easy")
    _patch_report(monkeypatch, _report(today, sessions=[day_session]))
    _patch_snapshot(monkeypatch, _snapshot(score=72.0))

    payload = today_view(db=db)

    assert payload["state"] == "silence"
    assert payload["date"] == today.isoformat()
    assert payload["session"]["role"] == "easy"
    assert payload["session"]["role_label"] == "лёгкая"
    assert payload["session"]["is_key"] is False
    assert payload["gate"]["outcome"] == "silence"
    assert payload["primary_action"]["kind"] == "follow_plan"


def test_today_does_not_project_empty_activation_day_as_a_session(
    tmp_path, monkeypatch
) -> None:
    """An explicitly empty, zero-budget off template is not a Today session."""
    from api.routers.today import today_view

    today = date(2026, 10, 2)
    pin_day(monkeypatch, today)
    goal_plan = _empty_activation_plan(today)
    db = Database(str(tmp_path / "empty-activation.db"))
    seed_checkpoint(db, build_planning_checkpoint(goal_plan))
    _patch_report(monkeypatch, _report(today))
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)

    assert payload["state"] == "silence"
    assert payload["session"] is None
    assert payload["primary_action"]["kind"] == "follow_plan"


def test_today_evaluated_report_does_not_restore_empty_day_session(
    tmp_path, monkeypatch
) -> None:
    """The evaluated-session branch respects the same persisted empty-day evidence."""
    from api.routers.today import today_view

    today = date(2026, 10, 2)
    pin_day(monkeypatch, today)
    goal_plan = _empty_activation_plan(today)
    evaluated = _session(today, days_until=0, role="activation", tss=0.0)
    evaluated["sport_label"] = "отдых"
    db = Database(str(tmp_path / "empty-activation-report.db"))
    seed_checkpoint(db, build_planning_checkpoint(goal_plan))
    _patch_report(monkeypatch, _report(today, sessions=[evaluated]))
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)

    assert payload["state"] == "silence"
    assert payload["session"] is None
    assert payload["primary_action"]["kind"] == "follow_plan"


def test_today_keeps_evaluated_session_when_it_contradicts_empty_plan(
    tmp_path, monkeypatch
) -> None:
    """Contradictory report evidence is not reclassified as confirmed rest."""
    from api.routers.today import today_view

    today = date(2026, 10, 2)
    pin_day(monkeypatch, today)
    goal_plan = _empty_activation_plan(today)
    evaluated = _session(today, days_until=0, role="activation", tss=10.0)
    db = Database(str(tmp_path / "contradictory-empty-activation.db"))
    seed_checkpoint(db, build_planning_checkpoint(goal_plan))
    _patch_report(monkeypatch, _report(today, sessions=[evaluated]))
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)

    assert payload["session"] is not None
    assert payload["session"]["tss"] == 10


def test_today_keeps_card_when_empty_day_evidence_is_incomplete_or_contradictory(
    tmp_path, monkeypatch
) -> None:
    """Missing duration or a reported sport mismatch remains unresolved evidence."""
    from api.routers.today import today_view

    today = date(2026, 10, 2)
    pin_day(monkeypatch, today)
    _patch_snapshot(monkeypatch, _snapshot())
    cases = ("missing_duration", "report_sport_mismatch")
    for case in cases:
        goal_plan = _empty_activation_plan(today)
        if case == "missing_duration":
            template = next(
                template
                for template in goal_plan["session_templates"]
                if template["date"] == today.isoformat()
            )
            template.pop("duration_minutes")
            sessions = []
        else:
            evaluated = _session(today, days_until=0, role="activation", tss=0.0)
            sessions = [evaluated]

        db = Database(str(tmp_path / f"incomplete-empty-{case}.db"))
        seed_checkpoint(db, build_planning_checkpoint(goal_plan))
        _patch_report(monkeypatch, _report(today, sessions=sessions))

        payload = today_view(db=db)

        assert payload["session"] is not None


def test_today_keeps_card_when_optional_template_load_contradicts_empty_day(
    tmp_path, monkeypatch
) -> None:
    """Optional template TSS must agree with the zero daily budget when present."""
    from api.routers.today import today_view

    today = date(2026, 10, 2)
    pin_day(monkeypatch, today)
    _patch_snapshot(monkeypatch, _snapshot())
    for branch in ("fallback", "evaluated"):
        for template_tss in (20.0, "invalid"):
            goal_plan = _empty_activation_plan(today)
            template = next(
                template
                for template in goal_plan["session_templates"]
                if template["date"] == today.isoformat()
            )
            template["total_tss"] = template_tss
            sessions = []
            if branch == "evaluated":
                evaluated = _session(today, days_until=0, role="activation", tss=0.0)
                evaluated["sport_label"] = "отдых"
                sessions = [evaluated]

            db = Database(
                str(tmp_path / f"template-tss-{branch}-{template_tss!s}.db")
            )
            seed_checkpoint(db, build_planning_checkpoint(goal_plan))
            _patch_report(monkeypatch, _report(today, sessions=sessions))

            payload = today_view(db=db)

            assert payload["session"] is not None


@pytest.mark.parametrize(
    ("branch", "field", "value"),
    [
        ("fallback", "duration_minutes", 10**400),
        ("evaluated", "duration_minutes", 10**400),
        ("fallback", "total_tss", 10**400),
        ("evaluated", "total_tss", 10**400),
        ("fallback", "materialized_steps", [{"duration_seconds": 600}]),
        ("evaluated", "materialized_steps", [{"duration_seconds": 600}]),
        ("fallback", "materialized_steps", None),
        ("evaluated", "materialized_steps", None),
        ("fallback", "legs", [{"sport": "bike", "target_tss": 20}]),
        ("evaluated", "legs", [{"sport": "bike", "target_tss": 20}]),
        ("fallback", "legs", {}),
        ("evaluated", "legs", {}),
    ],
    ids=[
        "fallback-duration-huge",
        "evaluated-duration-huge",
        "fallback-tss-huge",
        "evaluated-tss-huge",
        "fallback-steps-present",
        "evaluated-steps-present",
        "fallback-steps-malformed",
        "evaluated-steps-malformed",
        "fallback-legs-present",
        "evaluated-legs-present",
        "fallback-legs-malformed",
        "evaluated-legs-malformed",
    ],
)
def test_today_does_not_confirm_rest_with_executable_or_oversized_metadata(
    tmp_path, monkeypatch, branch, field, value
) -> None:
    """Saved executable or unrepresentable metadata keeps the day unresolved."""
    from api.routers.today import today_view
    from models.planning_checkpoints import restore_goal_plan_from_checkpoint

    today = date(2026, 10, 2)
    pin_day(monkeypatch, today)
    checkpoint = build_planning_checkpoint(_empty_activation_plan(today))
    template = next(
        item
        for item in checkpoint["goal_plan_snapshot"]["session_templates"]
        if item["date"] == today.isoformat()
    )
    # Model malformed persisted metadata while still exercising the real
    # checkpoint JSON save/restore and Today projection path.
    template[field] = value
    db = Database(str(tmp_path / f"ambiguous-{field}-{branch}.db"))
    seed_checkpoint(db, checkpoint)
    restored = restore_goal_plan_from_checkpoint(db.get_latest_planning_checkpoint())
    persisted = next(
        item
        for item in restored["session_templates"]
        if item["date"] == today.isoformat()
    )
    assert persisted[field] == value

    sessions = []
    if branch == "evaluated":
        evaluated = _session(today, days_until=0, role="activation", tss=0.0)
        evaluated["sport_label"] = "отдых"
        sessions = [evaluated]
    _patch_report(monkeypatch, _report(today, sessions=sessions))
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)

    assert payload["session"] is not None, f"{branch}/{field} must remain unresolved"


def test_today_projects_persisted_catalog_prescription(tmp_path, monkeypatch) -> None:
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "catalog-today.db"))
    goal_plan = _goal_plan(today, target_role="quality")
    target_index = next(
        index
        for index, template in enumerate(goal_plan["session_templates"])
        if template["date"] == today.isoformat()
    )
    goal_plan["session_templates"][target_index].update(
        {
            "kind": "single",
            "catalog_version": "workout_catalog_v1",
            "template_key": "bike_threshold_intervals",
            "template_version": 1,
            "template_name": "Threshold Intervals",
            "stimulus": "lactate-threshold development",
            "fatigue_cost": [3, 1, 1],
            "expected_recovery_hours": 36,
            "materialization_status": "materialized",
            "target_provenance": {
                "kind": "ftp",
                "source": "athlete_profile.ftp",
                "value": 200.0,
                "fallback": False,
            },
            "materialized_steps": [
                {
                    "name": "Threshold intervals",
                    "intensity": "work",
                    "duration_seconds": 1620,
                    "target": {"type": "power", "unit": "watts", "low": 194, "high": 206},
                }
            ],
        }
    )
    seed_checkpoint(db, build_planning_checkpoint(goal_plan))
    session = _session(today, days_until=0, role="quality", tss=60.0)
    _patch_report(monkeypatch, _report(today, sessions=[session]))
    _patch_snapshot(monkeypatch, _snapshot(score=72.0))

    payload = today_view(db=db)
    projected = payload["session"]

    assert projected["template_key"] == "bike_threshold_intervals"
    assert projected["template_name"] == "Threshold Intervals"
    assert projected["stimulus"] == "lactate-threshold development"
    assert projected["fatigue_cost"] == [3, 1, 1]
    assert projected["expected_recovery_hours"] == 36
    assert projected["target_provenance"]["kind"] == "ftp"
    assert projected["steps"][0]["duration_seconds"] == 1620
    assert projected["legs"] == []
    assert payload["readiness"]["score"] == 72.0
    assert payload["readiness"]["drivers"], "evidence-раскрытие требует drivers"
    assert payload["readiness_source"] == "canonical_snapshot"
    assert payload["pending_proposal"] is None
    assert payload["loop_outcome"] == "silence"


def test_today_conflict_exposes_pending_proposal_idempotently(tmp_path, monkeypatch) -> None:
    from tests.planning_fixtures import pin_day
    from datetime import date
    pin_day(monkeypatch, date(2026, 7, 10))
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "conflict.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    day_session = _session(today, days_until=0, role="quality", tss=60.0)
    report = _report(
        today,
        sessions=[day_session],
        conflicts=[_conflict_for(day_session)],
        score=35.0,
        status="low",
    )
    _patch_report(monkeypatch, report)
    _patch_snapshot(monkeypatch, _snapshot(score=35.0, status="low"))

    first = today_view(db=db)
    second = today_view(db=db)

    assert first["state"] == "conflict_actionable"
    assert first["primary_action"]["kind"] == "review_proposal"
    assert first["proposal"]["relation"] == "current"
    assert first["session"]["is_key"] is True
    assert first["pending_proposal"] is not None
    assert first["pending_proposal"]["action"] == "recovery_replan"
    assert first["pending_proposal"]["status"] == "pending"
    assert second["pending_proposal"]["id"] == first["pending_proposal"]["id"]
    assert len(db.get_coach_proposals(days=36500)) == 1


def test_readonly_overview_today_and_coach_share_current_proposal_story(tmp_path, monkeypatch) -> None:
    from api import today_snapshot as snapshot_module
    from api.routers import dashboard
    from api.routers.today import today_view
    from utils.app_state import make_headless_state

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    # Dashboard and Today must use one athlete-local date in this historical fixture.
    monkeypatch.setattr(dashboard, "athlete_local_date", lambda: today)
    db = Database(str(tmp_path / "shared-story.db"))
    checkpoint = seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    db.save_activities([{"activity_id": "previous", "date": (today - timedelta(days=1)).isoformat(),
                         "sport": "running", "duration_minutes": 30, "tss": 20}])
    session = _session(today, days_until=0, role="quality", tss=60.0)
    report = _report(today, sessions=[session], conflicts=[_conflict_for(session)], score=35.0, status="low")
    from api import recovery_replan_loop as loop_module
    monkeypatch.setattr(loop_module, "build_readiness_conflict_report", lambda _db, **_kw: report)
    snapshot = _snapshot(score=35.0, status="low")
    # Real gate publishes a synthetic durable proposal and reconciliation reads
    # the actual isolated plan; only the recovery measurements are fixtures.
    from tests.smoke.test_today_decision_story import _readiness, _wellness
    snapshot.update(_readiness(), as_of_date=today.isoformat(), subjective_wellness=_wellness(day=today.isoformat()))
    snapshot["freshness"]["anchor"] = today.isoformat()
    snapshot["score"] = 35.0
    snapshot["status"] = "low"
    snapshot["intervention_score"] = 35.0
    _patch_snapshot(monkeypatch, snapshot)
    monkeypatch.setattr(dashboard, "build_readiness_snapshot", lambda _db, **_kw: snapshot)

    actual_loop = snapshot_module._run_loop
    captured = {}
    def capture_loop(*args, **kwargs):
        result = actual_loop(*args, **kwargs)
        captured.update(result)
        return result
    monkeypatch.setattr(snapshot_module, "_run_loop", capture_loop)
    payload = today_view(db=db)
    assert payload["decision_story"]["next_action"]["kind"] == "review_proposal", payload["decision_story"]
    assert payload["pending_proposal"]["status"] == "pending"
    expected = payload["decision_story"]["next_action"]
    assert expected["proposal_ref"]["id"] == payload["pending_proposal"]["id"]
    assert expected["proposal_ref"]["evidence_revision"] == db.get_recovery_evidence_head(checkpoint["id"])["revision"]
    from api.routers.coach import _resolve_coach_today_action
    coach_action = _resolve_coach_today_action(db, checkpoint=checkpoint, loop_result=captured)
    coach_story = snapshot_module.build_today_decision_story_from_sources(
        db, as_of=today.isoformat(), session_id=payload["session"]["session_id"],
        session_ids=snapshot_module.day_parent_session_ids(snapshot_module.restore_goal_plan_from_checkpoint(checkpoint), today.isoformat()),
        readiness=snapshot, subjective_wellness=snapshot["subjective_wellness"],
        primary_action=coach_action, expected_checkpoint_id=checkpoint["id"],
        rule_versions={"readiness": snapshot.get("rule_version"), "gate": report.get("rule_version")},
    )
    assert coach_story["next_action"] == expected
    assert coach_story["fact"] == payload["decision_story"]["fact"]
    # Same checkpoint+fingerprint is not enough if evidence revision changed.
    stale_gate = _resolve_coach_today_action(db, checkpoint=checkpoint,
        loop_result={**captured, "evidence_revision": captured["evidence_revision"] + 1})
    assert stale_gate["kind"] == "inspect_evidence"
    before = db.get_recovery_decisions(days=36500), db.get_coach_proposals(days=36500)
    # Reading Overview must not run a new recovery evaluation or write proposals.
    def forbidden(*args, **kwargs):
        raise AssertionError("Overview must not publish the recovery loop")
    monkeypatch.setattr(snapshot_module, "run_recovery_replan_loop", forbidden)
    monkeypatch.setattr(db, "save_recovery_decision", forbidden)
    get_activities = db.get_activities
    monkeypatch.setattr(db, "get_activities", lambda _days: get_activities(36500))
    overview = dashboard.dashboard_summary(db=db, state=make_headless_state(db))
    assert overview["decision_story"]["next_action"] == payload["decision_story"]["next_action"]
    assert overview["decision_story"]["fact"] == payload["decision_story"]["fact"]
    assert overview["summary"]["next_action"]["action"] == "review_proposal"
    assert (db.get_recovery_decisions(days=36500), db.get_coach_proposals(days=36500)) == before
    assert db.get_current_planning_checkpoint()["id"] == checkpoint["id"]

    # Changed report, with the old durable proposal still pending, cannot be
    # presented as the current next action in a read-only surface.
    report["readiness"]["score"] = 34.0
    changed = dashboard.dashboard_summary(db=db, state=make_headless_state(db))
    assert changed["decision_story"]["next_action"]["kind"] == "inspect_evidence"
    assert (db.get_recovery_decisions(days=36500), db.get_coach_proposals(days=36500)) == before


def test_today_conflict_without_safe_proposal_is_explicitly_unactionable(
    tmp_path, monkeypatch
) -> None:
    """Issue #174 regression: a real gate conflict must never look like silence."""
    from api import today_snapshot as snapshot_module
    from api.routers import today as today_module

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "unactionable.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    day_session = _session(today, days_until=0, role="quality", tss=60.0)
    report = _report(
        today,
        sessions=[day_session],
        conflicts=[_conflict_for(day_session)],
        score=35.0,
        status="low",
    )
    monkeypatch.setattr(
        snapshot_module,
        "_run_loop",
        lambda _db, **_kwargs: {
            "outcome": "conflict",
            "decision": {"id": 17, "fingerprint": "conflict-gap"},
            "proposal": None,
            "proposal_gap": "protected_date",
            "readiness_conflicts": report,
            "session_quality_forecast": None,
            "session_quality_forecast_error": None,
        },
    )
    _patch_snapshot(monkeypatch, _snapshot(score=35.0, status="low"))

    payload = today_module.today_view(db=db)

    assert payload["state"] == "conflict_unactionable"
    assert payload["primary_action"]["kind"] == "inspect_evidence"
    assert payload["pending_proposal"] is None
    assert payload["proposal"]["relation"] == "none"
    assert payload["gate"]["proposal_gap"] == "protected_date"
    assert payload["gate"]["conflicts"] == report["conflicts"]
    assert "План в силе" not in payload["reason"]


def test_today_supersedes_current_pending_proposal_when_latest_loop_is_silent(
    tmp_path, monkeypatch
) -> None:
    from tests.planning_fixtures import pin_day
    from datetime import date
    pin_day(monkeypatch, date(2026, 7, 10))
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "pending-survives.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    day_session = _session(today, days_until=0, role="quality", tss=60.0)
    conflict = _report(
        today,
        sessions=[day_session],
        conflicts=[_conflict_for(day_session)],
        score=35.0,
        status="low",
    )
    _patch_report(monkeypatch, conflict)
    _patch_snapshot(monkeypatch, _snapshot(score=35.0, status="low"))
    first = today_view(db=db)
    proposal = first["pending_proposal"]

    report = _report(today)
    _patch_report(monkeypatch, report)
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)

    assert payload["state"] == "silence"
    assert payload["pending_proposal"] is None
    assert db.get_coach_proposal(proposal["id"])["status"] == "superseded"


def test_today_stale_pending_proposal_is_evidence_without_controls(
    tmp_path, monkeypatch
) -> None:
    from api import today_snapshot as snapshot_module
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "stale-proposal.db"))
    old_checkpoint = seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    stale = db.save_coach_proposal(
        action="recovery_replan",
        params={"base_checkpoint_id": old_checkpoint["id"]},
        preview={"reason": "old plan"},
        source="recovery_replan",
        source_key="stale-conflict",
        active_key="stale-session",
    )
    current_checkpoint = seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    day_session = _session(today, days_until=0, role="quality", tss=60.0)
    report = _report(today, sessions=[day_session], conflicts=[_conflict_for(day_session)])
    monkeypatch.setattr(
        snapshot_module,
        "_run_loop",
        lambda _db, **_kwargs: {
            "outcome": "conflict",
            "decision": {"id": 19, "fingerprint": "current-conflict"},
            "proposal": None,
            "proposal_gap": "stale checkpoint",
            "readiness_conflicts": report,
        },
    )
    _patch_snapshot(monkeypatch, _snapshot(score=35.0, status="low"))

    payload = today_view(db=db)

    assert payload["state"] == "conflict_unactionable"
    assert payload["pending_proposal"] is None
    assert payload["proposal"]["relation"] == "stale"
    assert payload["proposal"]["proposal"]["id"] == stale["id"]
    assert payload["proposal"]["active_checkpoint_id"] == current_checkpoint["id"]


def test_today_failed_proposal_remains_unactionable(tmp_path, monkeypatch) -> None:
    from api import today_snapshot as snapshot_module
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "failed.db"))
    checkpoint = seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    day_session = _session(today, days_until=0, role="quality", tss=60.0)
    report = _report(today, sessions=[day_session], conflicts=[_conflict_for(day_session)])
    failed = {
        "id": 20,
        "action": "recovery_replan",
        "status": "failed",
        "params": {"base_checkpoint_id": checkpoint["id"]},
        "error": "apply failed",
    }
    monkeypatch.setattr(
        snapshot_module,
        "_run_loop",
        lambda _db, **_kwargs: {
            "outcome": "conflict",
            "decision": {"id": 20, "fingerprint": "failed-conflict"},
            "proposal": failed,
            "readiness_conflicts": report,
        },
    )
    _patch_snapshot(monkeypatch, _snapshot(score=35.0, status="low"))

    payload = today_view(db=db)

    assert payload["state"] == "conflict_unactionable"
    assert payload["proposal"]["relation"] == "resolved"
    assert payload["proposal"]["proposal"]["status"] == "failed"
    assert payload["pending_proposal"] is None


def test_today_resolved_conflict_returns_to_silence(tmp_path, monkeypatch) -> None:
    """Решение принято сегодня → экран не возвращает пользователя в тревогу."""
    from tests.planning_fixtures import pin_day
    from datetime import date
    pin_day(monkeypatch, date(2026, 7, 10))
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "resolved.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    day_session = _session(today, days_until=0, role="quality", tss=60.0)
    report = _report(
        today,
        sessions=[day_session],
        conflicts=[_conflict_for(day_session)],
        score=35.0,
        status="low",
    )
    _patch_report(monkeypatch, report)
    _patch_snapshot(monkeypatch, _snapshot(score=35.0, status="low"))

    first = today_view(db=db)
    db.update_coach_proposal_status(
        first["pending_proposal"]["id"], "rejected", result={"message": "rejected by user"}
    )

    payload = today_view(db=db)

    assert payload["state"] == "silence"
    assert payload["loop_outcome"] == "conflict"
    assert payload["pending_proposal"] is None
    assert payload["proposal"]["relation"] == "resolved"


def test_today_summarizes_yesterday_fact(tmp_path, monkeypatch) -> None:
    from api.routers.today import today_view

    today = datetime.now().date()
    yesterday = (today - timedelta(days=1)).isoformat()
    db = Database(str(tmp_path / "yesterday.db"))
    seed_checkpoint(db,
        build_planning_checkpoint(_goal_plan(today - timedelta(days=1), target_role="easy"))
    )
    db.save_activities(
        [
            {
                "activity_id": "y1",
                "date": yesterday,
                "sport": "cycling",
                "duration_minutes": 37,
                "distance_km": 15.0,
                "tss": 21.0,
            },
            {
                "activity_id": "y2",
                "date": yesterday,
                "sport": "cycling",
                "duration_minutes": 39,
                "distance_km": 16.0,
                "tss": 16.0,
            },
        ]
    )
    _patch_report(monkeypatch, _report(today))
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)

    assert payload["yesterday"]["activities"] == 2
    assert payload["yesterday"]["minutes"] == 76
    assert payload["yesterday"]["tss"] == 37
    assert payload["yesterday"]["sports"] == ["cycling"]
    assert payload["yesterday"]["status"] == "available"
    assert payload["yesterday"]["matched_actual_tss"] == 0.0
    assert payload["yesterday"]["unplanned_tss"] == 37.0
    assert payload["yesterday"]["rows"]
    assert payload["yesterday"]["rows"][0]["match_status"] == "ambiguous"
    assert payload["yesterday"]["rule_version"] == "plan_actual_match_v2"


def test_today_selects_latest_shadow_revision_without_changing_decision(
    tmp_path, monkeypatch
) -> None:
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "forecast.db"))
    checkpoint = seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    plan = checkpoint["goal_plan_snapshot"]
    session_index = next(
        index
        for index, template in enumerate(plan["session_templates"])
        if template["date"] == today.isoformat()
    )
    target_key = f"{checkpoint['id']}:{today.isoformat()}:{session_index}:session_quality_v1"
    planned = {
        "date": today.isoformat(),
        "index": session_index,
        "role": "quality",
        "sport": "bike",
        "tss": 60.0,
        "duration_minutes": 60,
    }
    for suffix, created_at, prediction_pct in (
        ("old", "2026-07-10T05:00:00Z", 44),
        ("new", "2026-07-10T06:00:00Z", 61),
    ):
        db.save_session_quality_prediction(
            fingerprint=f"forecast-{suffix}",
            target_key=target_key,
            rule_version="session_quality_v1",
            target_date=today.isoformat(),
            plan_checkpoint_id=checkpoint["id"],
            plan_session_index=session_index,
            planned_session=planned,
            forecast={
                "prediction_pct": prediction_pct,
                "prediction_band": "low" if prediction_pct < 60 else "uncertain",
            },
            inputs={"readiness_source": "canonical_snapshot"},
            evidence=[suffix],
            created_at=created_at,
        )
    day_session = _session(today, days_until=0, role="quality")
    _patch_report(monkeypatch, _report(today, sessions=[day_session]))
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)

    assert payload["state"] == "silence"
    assert payload["primary_action"]["kind"] == "follow_plan"
    assert payload["forecast"]["mode"] == "shadow"
    assert payload["forecast"]["affects_decision"] is False
    assert payload["forecast"]["prediction"]["prediction_pct"] == 61
    assert payload["forecast"]["relation"] == "current_checkpoint"
    assert payload["forecast"]["target_time_provenance"] == "date_only"
    assert payload["forecast"]["session_id"] == payload["session"]["session_id"]


def test_today_skips_evaluated_pending_history_and_selects_next_forecast(tmp_path, monkeypatch) -> None:
    from api.today_snapshot import _resolve_forecast

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "forecast-projection.db"))
    checkpoint = seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    plan = checkpoint["goal_plan_snapshot"]
    session_index = next(
        index
        for index, template in enumerate(plan["session_templates"])
        if template["date"] == today.isoformat()
    )
    planned = {
        "date": today.isoformat(),
        "index": session_index,
        "role": "quality",
        "sport": "bike",
        "tss": 60.0,
        "duration_minutes": 60,
    }
    completed = db.save_session_quality_prediction(
        fingerprint="forecast-completed",
        target_key=f"{checkpoint['id']}:{today.isoformat()}:{session_index}:session_quality_v1",
        rule_version="session_quality_v1",
        target_date=today.isoformat(),
        plan_checkpoint_id=checkpoint["id"],
        plan_session_index=session_index,
        planned_session=planned,
        forecast={"prediction_pct": 55, "prediction_band": "low"},
        inputs={"readiness": {"score": 70}},
        evidence=["completed target"],
        created_at="2026-07-10T05:00:00Z",
    )
    next_forecast = db.save_session_quality_prediction(
        fingerprint="forecast-next",
        target_key=f"{checkpoint['id']}:2026-07-12:{session_index}:session_quality_v1",
        rule_version="session_quality_v1",
        target_date="2026-07-12",
        plan_checkpoint_id=checkpoint["id"],
        plan_session_index=session_index,
        planned_session={**planned, "date": "2026-07-12"},
        forecast={"prediction_pct": 66, "prediction_band": "uncertain"},
        inputs={"readiness": {"score": 72}},
        evidence=["next eligible target"],
        created_at="2026-07-10T06:00:00Z",
    )
    db.save_session_quality_evaluation(
        {
            "fingerprint": "evaluation-completed",
            "target_key": f"prediction:{completed['prediction']['id']}",
            "prediction_id": completed["prediction"]["id"],
            "prediction_target_key": completed["prediction"]["target_key"],
            "feedback_id": 1,
            "status": "scored",
            "plan_adherence": "exact",
            "quality_rating_1_5": 4,
            "quality_outcome": "success",
            "unscored_reason": None,
            "brier_score": 0.2,
            "evidence": {"source": "test"},
            "rule_version": "session_quality_evaluation_v1",
        }
    )

    projected = _resolve_forecast(
        db,
        {},
        checkpoint,
        plan,
        today.isoformat(),
    )

    assert projected["prediction"]["id"] == next_forecast["prediction"]["id"]
    assert projected["prediction"]["status"] == "pending"
    assert projected["prediction"]["target_date"] == "2026-07-12"

    stale_loop_result = {
        "session_quality_forecast": {"prediction": completed["prediction"]}
    }
    projected_after_target = _resolve_forecast(
        db,
        stale_loop_result,
        checkpoint,
        plan,
        "2026-07-13",
    )
    assert projected_after_target["prediction"] is None


def test_repeated_today_reads_do_not_append_timestamp_only_forecasts(
    tmp_path, monkeypatch
) -> None:
    from api import session_quality_forecast as forecast_module
    from api.routers.today import today_view
    from utils.athlete_time import athlete_local_date

    today = athlete_local_date()
    db = Database(str(tmp_path / "today-forecast-idempotency.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today)))
    day_session = _session(today, days_until=0, role="quality")
    _patch_report(monkeypatch, _report(today, sessions=[day_session]))
    _patch_snapshot(monkeypatch, _snapshot())
    calls = {"count": 0}

    def readiness_with_fresh_timestamp(_db):
        calls["count"] += 1
        observed_at = f"{today.isoformat()}T06:{calls['count']:02d}:00Z"
        return {
            **_snapshot(),
            "observed_at_utc": observed_at,
            "provenance": {"observed_at_utc": observed_at},
        }

    monkeypatch.setattr(
        forecast_module,
        "build_readiness_snapshot",
        readiness_with_fresh_timestamp,
    )

    first = today_view(db=db)
    second = today_view(db=db)
    rows = db.get_session_quality_predictions(days=36500)

    assert calls["count"] == 2
    assert len(rows) == 1
    assert first["forecast"]["prediction"]["id"] == rows[0]["id"]
    assert second["forecast"]["prediction"]["id"] == rows[0]["id"]
    assert rows[0]["inputs"]["semantic_fingerprint_basis"]["readiness"] == {
        "score": 72.0,
        "confidence": 0.8,
        "stale": False,
    }


def test_today_survives_reconciliation_failure(tmp_path, monkeypatch) -> None:
    from api import today_snapshot as snapshot_module
    from api.routers.today import today_view

    today = date(2026, 7, 10)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "reconciliation-failure.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today, target_role="easy")))
    _patch_report(monkeypatch, _report(today))
    _patch_snapshot(monkeypatch, _snapshot())
    monkeypatch.setattr(
        snapshot_module,
        "reconciliation_at",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("matcher offline")),
    )

    payload = today_view(db=db)

    assert payload["state"] == "silence"
    assert payload["primary_action"]["kind"] == "follow_plan"
    assert payload["yesterday"]["status"] == "unavailable"
    assert "matcher offline" in payload["yesterday"]["reason"]


def test_today_composes_feedback_from_existing_yesterday_without_second_reconciliation(
    tmp_path, monkeypatch
) -> None:
    from api import today_snapshot as snapshot_module
    from api.routers.today import today_view

    today = date(2026, 7, 14)
    pin_day(monkeypatch, today)
    yesterday = today - timedelta(days=1)
    db = Database(str(tmp_path / "today-feedback.db"))
    checkpoint = seed_checkpoint(db,
        build_planning_checkpoint(_goal_plan(yesterday, target_role="quality"))
    )
    from models.session_identity import ensure_session_identities

    plan = ensure_session_identities(checkpoint["goal_plan_snapshot"])
    template = next(
        item for item in plan["session_templates"] if item["date"] == yesterday.isoformat()
    )
    current_template = next(
        item for item in plan["session_templates"] if item["date"] == today.isoformat()
    )
    current_session_id = current_template["sessions"][0]["session_id"]
    calls: list[dict] = []

    def fake_reconciliation(_db, **kwargs):
        calls.append(kwargs)
        return {
            "has_plan": True,
            "rule_version": "plan_actual_match_v1",
            "base_checkpoint_id": checkpoint["id"],
            "rows": [
                {
                    "session_id": template["session_id"],
                    "target_key": f"session:{template['session_id']}",
                    "date": yesterday.isoformat(),
                    "name": "Quality bike",
                    "role": "quality",
                    "sport": "bike",
                    "tss": 60.0,
                    "duration_minutes": 60,
                    "match_status": "matched",
                    "match_method": "date_sport_heuristic",
                    "confidence": 0.75,
                    "adherence": "exact",
                    "actual_activity_ids": ["ride-yesterday"],
                    "actual_activities": [
                        {
                            "activity_id": "ride-yesterday",
                            "date": yesterday.isoformat(),
                            "started_at_utc": f"{yesterday.isoformat()}T08:00:00Z",
                            "duration_minutes": 60,
                            "sport": "bike",
                            "tss": 60.0,
                        }
                    ],
                    "actual_total_tss": 60.0,
                    "actual_duration_minutes": 60.0,
                    "actual_sport": "bike",
                    "actual_role": "quality",
                    "evidence": ["stable local match"],
                },
                {
                    "session_id": current_session_id,
                    "target_key": f"session:{current_session_id}",
                    "date": today.isoformat(),
                    "name": "Easy run today",
                    "role": "easy",
                    "sport": "run",
                    "tss": 20.0,
                    "duration_minutes": 30,
                    "match_status": "matched",
                    "match_method": "date_sport_heuristic",
                    "confidence": 0.75,
                    "adherence": "exact",
                    "actual_activity_ids": ["run-today"],
                    "actual_activities": [
                        {
                            "activity_id": "run-today",
                            "date": today.isoformat(),
                            "started_at_utc": f"{today.isoformat()}T08:00:00Z",
                            "duration_minutes": 30,
                            "sport": "run",
                            "tss": 20.0,
                        }
                    ],
                    "actual_total_tss": 20.0,
                    "actual_duration_minutes": 30.0,
                    "actual_sport": "run",
                    "actual_role": "easy",
                    "evidence": ["stable local match"],
                },
            ],
            "unplanned_activities": [],
            "data_quality": {},
        }

    monkeypatch.setattr(snapshot_module, "reconciliation_at", fake_reconciliation)
    _patch_report(monkeypatch, _report(today))
    _patch_snapshot(monkeypatch, _snapshot())

    payload = today_view(db=db)

    assert len(calls) == 1
    assert calls[0]["include_provider"] is False
    assert payload["feedback"]["status"] == "available"
    assert payload["feedback"]["primary"]["session_id"] == current_session_id
    assert payload["feedback"]["primary"]["state"] == "ready"
    assert payload["feedback"]["primary"]["capture_mode"] == "immediate"
    assert any(
        prompt["session_id"] == template["session_id"]
        for prompt in payload["feedback"]["prompts"]
    )
    assert db.get_database_stats()["session_feedback"] == 0


def test_today_feedback_failure_is_fail_open(tmp_path, monkeypatch) -> None:
    from api import today_snapshot as snapshot_module
    from api.routers.today import today_view

    today = date(2026, 7, 13)
    pin_day(monkeypatch, today)
    db = Database(str(tmp_path / "feedback-fail-open.db"))
    seed_checkpoint(db, build_planning_checkpoint(_goal_plan(today, target_role="easy")))
    _patch_report(monkeypatch, _report(today))
    _patch_snapshot(monkeypatch, _snapshot())
    monkeypatch.setattr(
        snapshot_module,
        "feedback_from_today_evidence",
        lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("feedback offline")),
    )

    payload = today_view(db=db)

    assert payload["state"] == "silence"
    assert payload["primary_action"]["kind"] == "follow_plan"
    assert payload["feedback"]["status"] == "unavailable"
    assert "feedback offline" in payload["feedback"]["reason"]


def test_today_route_is_wired_into_app() -> None:
    """FastAPI этой версии включает роутеры лениво (_IncludedRouter без .path),
    поэтому проверяем резолвинг по имени эндпоинта."""
    from api.main import app

    assert app.url_path_for("today_view") == "/api/today"


# --- #397: подсказка синхронизировать устройство после recovery_replan ------


def test_device_sync_hint_fires_on_today_recovery_replan() -> None:
    from api.today_snapshot import _device_sync_hint

    today = "2026-08-08"
    checkpoint = {
        "id": 77,
        "checkpoint_source": "recovery_replan",
        "created_at": "2026-08-08T06:41:49",
    }
    deliveries = [
        {
            "checkpoint_id": 77,
            "dates": ["2026-08-08"],
            "status": "success",
            "created_at": "2026-08-08T06:41:10",
        }
    ]

    hint = _device_sync_hint(checkpoint, today, deliveries)

    assert hint == {
        "reason": "recovery_replan",
        "at": "2026-08-08T06:41:49",
        "delivered_at": "2026-08-08T06:41:10",
    }


def test_device_sync_hint_silent_without_today_replan() -> None:
    from api.today_snapshot import _device_sync_hint

    today = "2026-08-08"
    deliveries = [
        {
            "checkpoint_id": 77,
            "dates": ["2026-08-08"],
            "status": "success",
            "created_at": "2026-08-08T06:41:10",
        }
    ]
    replan = {
        "id": 77,
        "checkpoint_source": "recovery_replan",
        "created_at": "2026-08-08T06:41:49",
    }

    assert (
        _device_sync_hint(
            {
                "id": 77,
                "checkpoint_source": "initial_plan",
                "created_at": "2026-08-08T06:00:00",
            },
            today,
            deliveries,
        )
        is None
    )
    assert (
        _device_sync_hint(
            {
                "id": 77,
                "checkpoint_source": "recovery_replan",
                "created_at": "2026-08-07T06:00:00",
            },
            today,
            deliveries,
        )
        is None
    )
    # Без успешной доставки на сегодня — подсказки нет (P1).
    assert (
        _device_sync_hint(replan, today, [])
        is None
    )
    # Доставка на другую дату / от другого чекпоинта — не считается (P2).
    assert (
        _device_sync_hint(
            replan,
            today,
            [
                {
                    "checkpoint_id": 77,
                    "dates": ["2026-08-09"],
                    "status": "success",
                    "created_at": "2026-08-08T06:41:10",
                }
            ],
        )
        is None
    )
    assert (
        _device_sync_hint(
            replan,
            today,
            [
                {
                    "checkpoint_id": 78,
                    "dates": ["2026-08-08"],
                    "status": "success",
                    "created_at": "2026-08-08T06:41:10",
                }
            ],
        )
        is None
    )


def test_device_sync_hint_fires_for_transfer_checkpoint() -> None:
    # #411 review P2: перенос сессии (recovery_replan_transfer) тоже меняет план
    # на сегодня — подсказка синка должна срабатывать.
    from api.today_snapshot import _device_sync_hint

    today = "2026-08-08"
    checkpoint = {
        "id": 77,
        "checkpoint_source": "recovery_replan_transfer",
        "created_at": "2026-08-08T18:50:24",
    }
    deliveries = [
        {
            "checkpoint_id": 77,
            "dates": ["2026-08-08"],
            "status": "success",
            "created_at": "2026-08-08T18:50:30",
        }
    ]

    hint = _device_sync_hint(checkpoint, today, deliveries)

    assert hint is not None
    assert hint["reason"] == "recovery_replan"


def test_device_sync_hint_compares_sqlite_utc_timestamp_in_athlete_timezone(
    monkeypatch,
) -> None:
    from config.settings import Settings
    from api.today_snapshot import _device_sync_hint

    monkeypatch.setattr(Settings, "ATHLETE_TIMEZONE", "Europe/Moscow")
    checkpoint = {
        "id": 77,
        "checkpoint_source": "recovery_replan",
        # SQLite CURRENT_TIMESTAMP is UTC: this is already 2026-08-11 in Moscow.
        "created_at": "2026-08-10 21:30:00",
    }
    deliveries = [
        {
            "checkpoint_id": 77,
            "dates": ["2026-08-11"],
            "status": "success",
            "created_at": "2026-08-10 21:30:05",
        }
    ]

    hint = _device_sync_hint(checkpoint, "2026-08-11", deliveries)

    assert hint is not None
    assert hint["at"] == "2026-08-10 21:30:00"


def test_today_snapshot_carries_device_sync_hint_for_recovery_replan(tmp_path) -> None:
    import json as _json

    from api.today_snapshot import build_today_decision_snapshot

    today = date.today()
    goal_plan = _goal_plan(today)
    goal_plan["checkpoint_source"] = "recovery_replan"
    db = Database(str(tmp_path / "sync-hint.db"))
    seed_checkpoint(db, build_planning_checkpoint(goal_plan))
    # Успешная доставка этого же дня из чекпоинта 1 (первый сохранённый).
    today_iso = today.isoformat()
    # Пиним created_at на 09:00 UTC дня: дефолт CURRENT_TIMESTAMP брал реальный
    # UTC-час старта теста, а грейдер сравнивает athlete-local дату чека с UTC-днём —
    # в окно 21:00-24:00 UTC (+3 часа Мск = уже завтра) подсказка гасла детерминированно (#476).
    pinned_at = f"{today_iso} 09:00:00"
    conn = sqlite3.connect(db.db_path)
    try:
        conn.execute("UPDATE planning_checkpoints SET created_at = ? WHERE id = 1", (pinned_at,))
        conn.execute(
            """INSERT INTO coach_proposals
               (date, action, status, params_json, preview_json, result_json, created_at)
               VALUES (?, 'recovery_replan', 'approved', '{}', '{}', ?, '2026-08-08T06:41:10')""",
            (
                today_iso,
                _json.dumps(
                    {
                        "delivery": {
                            "status": "success",
                            "checkpoint_id": 1,
                            "dates": [today_iso],
                        }
                    }
                ),
            ),
        )
        conn.commit()
    finally:
        conn.close()

    payload = build_today_decision_snapshot(db, today=today)

    hint = payload.get("device_sync_hint")
    assert hint is not None
    assert hint["reason"] == "recovery_replan"
    assert hint["at"][:10] == today_iso


@pytest.mark.parametrize("generated", [True, False])
def test_today_reads_confirmed_trainer_swim_from_selected_checkpoint(tmp_path, monkeypatch, generated):
    from uuid import uuid4

    from api.routers.today import today_view
    from data.swim_program_store import confirm_preview, create_preview
    from models.swim_calendar import SwimCalendarRequest
    from services.swim_calendar import confirm_calendar, preview_calendar
    from tests.smoke._swim_program_fixtures import example_program

    today = date(2026, 10, 2)
    pin_day(monkeypatch, today)
    goal_plan = _goal_plan(today) if generated else _empty_activation_plan(today)
    db = Database(str(tmp_path / "authored-swim.db"))
    seed_checkpoint(db, build_planning_checkpoint(goal_plan))
    _patch_report(monkeypatch, _report(today))
    _patch_snapshot(monkeypatch, _snapshot())
    saved = confirm_preview(db, create_preview(db, example_program(), base_revision=0)["preview_id"])

    def preview(operation):
        return preview_calendar(db, SwimCalendarRequest.model_validate({
            "request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
            "operation": operation,
        }))

    draft = preview({"kind": "place", "program_id": saved["program_id"], "program_revision": 1,
                     "dates": {"one": today.isoformat()}})
    assert today_view(db=db).get("authored_swim") is None
    confirm_calendar(db, draft["preview_id"])
    payload = today_view(db=db)
    assert (payload["session"] is not None) is generated
    assert payload["authored_swim"]["state"] == "available"
    (swim,) = payload["authored_swim"]["assignments"]
    assert (swim["title"], swim["distance_meters"], swim["tss"]) == ("Example one", 2200, None)
    swap = preview({"kind": "substitute", "assignment_id": swim["assignment_id"],
                    "program_id": saved["program_id"], "program_revision": 1, "workout_id": "two"})
    assert today_view(db=db)["authored_swim"]["assignments"][0]["title"] == "Example one"
    confirm_calendar(db, swap["preview_id"])
    assert today_view(db=db)["authored_swim"]["assignments"][0]["title"] == "Example two"
    move = preview({"kind": "move", "assignment_id": swim["assignment_id"],
                    "date": (today + timedelta(days=1)).isoformat()})
    confirm_calendar(db, move["preview_id"])
    assert today_view(db=db).get("authored_swim") is None
