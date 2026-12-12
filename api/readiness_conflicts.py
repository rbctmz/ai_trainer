"""Сборка отчёта конфликтов «готовность × плановая сессия» из локальной БД.

Обвязка над чистой логикой models/readiness_conflicts.py (issue #141):
готовность — models/readiness.py с дефолтной свежестью (значения старше
2 дней выпадают: детектор, тревожащий на несвежих данных, ложно-положителен),
план — активный planning checkpoint. Базовый горизонт 3 дня расширяется до
ближайшей quality- или структурированной high-load сессии в пределах 7 дней
(issues #152/#315). Отчёт едет в SSE meta коуча.
"""
from __future__ import annotations

from datetime import date
from typing import Any
from models.planning_checkpoints import restore_goal_plan_from_checkpoint
from models.planning_build_confirmation import PlanningBuildPreviewError
from models.swim_calendar import calendar_assignments

from api.planning_service import get_active_plan
from data.database import Database
from utils.athlete_time import athlete_local_date
from models.load_metrics import canonical_activities_frame, saved_load_for_display
from models.readiness import compute_readiness_today
from services.readiness_snapshot import build_readiness_freshness
from models.readiness_conflicts import (
    DEFAULT_HORIZON_DAYS,
    MAX_QUALITY_LOOKAHEAD_DAYS,
    detect_readiness_conflicts,
    resolve_effective_horizon,
    upcoming_plan_sessions,
)


_CHECKPOINT_UNSET = object()


def build_readiness_conflict_report(
    db: Database,
    *,
    horizon_days: int = DEFAULT_HORIZON_DAYS,
    max_quality_lookahead_days: int = MAX_QUALITY_LOOKAHEAD_DAYS,
    today: date | None = None,
    checkpoint: Any = _CHECKPOINT_UNSET,
) -> dict[str, Any]:
    today = today or athlete_local_date()

    revision = saved_load_for_display(db, today)
    try:
        sleep_df = db.get_sleep_data(36500)
        hrv_df = db.get_hrv_data(36500)
        health_df = db.get_daily_health(36500)
        training_df = db.get_training_status_history(36500)
        activities_df = None if revision else canonical_activities_frame(db, today)
    except Exception:
        sleep_df = hrv_df = health_df = training_df = activities_df = None

    readiness = compute_readiness_today(
        sleep_df,
        hrv_df,
        health_df,
        training_df,
        activities_df,
        today=today,
        load_revision=revision,
    )
    if revision:
        # The report selects today's sessions even when the TSB observation is older.
        readiness["as_of_date"] = today.isoformat()
    # Свежесть как часть evidence: гейт и его отчёт должны объяснять, какие
    # факторы обосновали вмешательство (issue #557, review P2).
    readiness["freshness"] = build_readiness_freshness(readiness, anchor=today)

    goal_plan = None
    try:
        goal_plan = get_active_plan(db) if checkpoint is _CHECKPOINT_UNSET else restore_goal_plan_from_checkpoint(checkpoint)
    except Exception:
        goal_plan = None

    horizon_policy = resolve_effective_horizon(
        goal_plan,
        today=today,
        base_horizon_days=horizon_days,
        max_horizon_days=max_quality_lookahead_days,
    )
    effective_horizon_days = horizon_policy["effective_horizon_days"]
    sessions = upcoming_plan_sessions(
        goal_plan,
        today=today,
        horizon_days=effective_horizon_days,
    )
    report = detect_readiness_conflicts(
        readiness,
        sessions,
        today=today,
        horizon_days=effective_horizon_days,
    )
    report.update(
        {
            "base_horizon_days": horizon_policy["base_horizon_days"],
            "lookahead_policy": horizon_policy["lookahead_policy"],
            "horizon_extended_for_quality": horizon_policy["extended_for_quality"],
            "quality_lookahead_session": horizon_policy["quality_session"],
            "horizon_extended_for_salience": horizon_policy[
                "extended_for_salience"
            ],
            "salience_lookahead_session": horizon_policy["salience_session"],
        }
    )

    if goal_plan is None and not report["data_gap"]:
        report["reason"] = "Нет активного плана — сверять готовность не с чем."
    if isinstance(checkpoint, dict) and goal_plan and goal_plan.get("swim_calendar") and not report["data_gap"]:
        try:
            assignments = calendar_assignments(goal_plan)
        except PlanningBuildPreviewError:
            assignments = []
        conflict_dates = {conflict["date"] for conflict in report["conflicts"]}
        signal_low_today = report["readiness"]["status"] == "low"
        dates = sorted({
            row.date.isoformat() for row in assignments
            if row.date.isoformat() in conflict_dates or (row.date == today and signal_low_today)
        })
        if dates:
            report["authored_swim_review"] = {"checkpoint_id": checkpoint.get("id"), "dates": dates}
    return report
