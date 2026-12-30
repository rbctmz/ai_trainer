"""Headless plan building over the existing training_planner pipeline.

Replicates the exact sequence the Streamlit "Собрать план" button runs
(`create_weekly_tss_plan` → `apply_planning_constraints` →
`expand_weekly_to_daily_triathlon` → `build_daily_session_templates`), then
forecasts CTL/ATL/TSB with `BanisterModel.simulate_variable_load`. No training
math is reimplemented here — only orchestration + JSON shaping.
"""
from __future__ import annotations
from services.snapshot_runtime import backup_boundary

from dataclasses import replace
from datetime import date, datetime, timedelta, timezone
import hashlib
import json
import sqlite3
from typing import Any, Dict, List, Literal, Mapping, Optional, Sequence

import pandas as pd

from api.readiness_snapshot import build_readiness_snapshot
from data.database import Database
from data.data_processor import resolve_threshold_contexts
from data.threshold_override_store import DISCIPLINES, ThresholdOverrideStore
from services.planning_cycles import current_plan_snapshot, actionable, checkpoint_history
from data.planning_cycles import PlanningCycleStore
from services.planning_cycle_build import capture_lifecycle, scoped_constraints, bound_prescriptions
from data.planning_cycle_writes import write_token, check_restore_owner
from models.planning_build_confirmation import fingerprint
from data.planning_build_preview_store import apply_preview, preview_response, store_pending
from config.settings import Settings
from models import planning_build_confirmation as build_protocol
from models.planning_build_readiness import (
    READINESS_POLICY_VERSION, assess_plan_build_readiness, effective_build_totals,
    forecast_build_input, historical_build_readiness, normalize_build_loads, require_prepared_readiness,
)
from models.planning_entry_load import ENTRY_LOAD_POLICY_VERSION, normalize_entry_inputs
from models.planning_entry_publication import entry_base, execution_partition, assess_entry_assignments, require_entry, historical_entry_load
from models.planning_entry_generation import constrain_entry_assignments
from services.planning_entry_capture import capture_entry_inputs
from models.planning_build_confirmation import (
    BuildInputSnapshot, BuildParameters, PreparedPlanBuild, PlanningBuildPreviewError, canonical_json,
    dependency_components,
)
from models.planning_cycle import CycleStateCorrupt
from models.swim_calendar import inherit_calendar, validate_calendar_dates
from models.swim_plan_replacement import apply_session_replacements
from models.banister import BanisterModel, tsb_zone
from models.dashboard_summary import project_readiness_snapshot
from services.readiness_snapshot import project_persisted_readiness_snapshot
from models.load_metrics import (
    canonical_activities_frame,
    persisted_load_metrics,
    select_persisted_load_snapshot,
)
from models.signals_engine import apply_persisted_load_revision
from models.coach_constraints import apply_constraints_to_goal_plan, normalize_constraint_sport, recalc_goal_plan_weekly_totals
from models.fit_export import build_steps_for_sport, generate_fit_csv
from models.plan_events import (
    build_primary_event,
    macrocycle_event,
    normalized_events,
    synchronize_goal_plan_events,
)
from models.plan_science_audit import SCIENCE_POLICY_VERSION, audit_training_plan
from models.planning_checkpoints import (
    build_planning_checkpoint,
    restore_goal_plan_from_checkpoint,
    summarize_planning_checkpoint,
    with_checkpoint_provenance,
)
from models.planning_near_term import (
    apply_near_term_day_edits,
    rematerialize_non_executable_sessions,
)
from models.recovery_replan import RECOVERY_BACKING_HORIZON_MAX, assert_recovery_replan_safety
from models.planning_summary import summarize_near_term_edit
from models.session_identity import ensure_session_identities
from models.session_quality_forecast import ACTUAL_SESSION_ROLES
from models.session_transfer import apply_session_transfer
from models.planning_execution import (
    build_execution_plan_adjustment,
    rebuild_goal_plan_with_adjustment,
)
from models.plan_actual_reconciliation import (
    MATCH_RULE_VERSION,
    apply_weekly_rebalance_preview,
    build_weekly_rebalance_preview,
    find_planned_session,
    iter_parent_sessions,
    resolve_confirmed_replacement_ledger,
)
from models.planned_bike_tss import (
    apply_bike_tss_rebalance_preview,
    build_bike_tss_rebalance_preview,
)
from models.planning_targets import (
    DEFAULT_DEMAND_LEVEL,
    DEMAND_PROFILES,
    build_weekly_target_breakdown,
    demand_options,
    demand_profile,
    normalize_demand_level,
    public_weekly_target_payload,
)
from models.signals_engine import assemble_signals, training_load_metrics
from models.tcx_activity_export import generate_tcx_activity
from models.tcx_export import generate_tcx_workout
from models.training_planner import (
    apply_race_event_overlays,
    apply_planning_constraints,
    build_daily_session_templates,
    compute_event_aware_phase_schedule,
    create_ics_from_daily,
    create_weekly_tss_plan,
    derive_weekly_sport_buckets_from_sessions,
    expand_weekly_to_daily_triathlon,
    flatten_daily_total,
    iter_leaf_sessions,
    project_daily_plan_from_session_templates,
    SESSION_ROLE_LABELS_RU,
    synchronize_microcycle_changes,
    WEEKDAY_LABELS_RU,
    weeks_until,
    RACE_OVERLAY_RULE_VERSION,
)
from models.sport_lthr import SPORT_LTHR_RULE_VERSION
from models.workout_catalog import (
    CATALOG_VERSION,
    MATERIALIZER_RULE_VERSION,
    SELECTOR_RULE_VERSION,
    planned_session_requires_repair,
    prepare_weekly_brick_allocations,
    require_executable_planned_session,
)
# Issue #194: reconciliation_at and its as_of/provider-evidence helpers are
# owned by the services layer (services/reconciliation.py) — they are
# orchestration logic, not an API contract. This re-export (the same
# function objects, not copies) keeps every existing
# api.planning_service.reconciliation_at caller working unchanged.
from services.reconciliation import (
    _parse_as_of,
    reconciliation_at,
)
from services.planning_contracts import (
    DAY_MAP,
    DISTANCE_MAP,
    GOAL_TYPE_MAP,
    PLANNING_INTENTS,
    PLANNING_MODES,
)
from services.planning_events import discover_intervals_events as discover_intervals_events
from utils.athlete_time import athlete_local_date
from utils.product_semantics import sport_label

PLANNING_DEMAND_SETTING_KEY = "planning_demand_level"

class StalePlanningCheckpointError(ValueError):
    """A stored preview no longer matches the active planning checkpoint."""


class NoDonorCheckpointError(ValueError):
    """No checkpoint in the lineage carries an executable version of the day (#473)."""


def _write_snapshot(db: Database, *, base: int | None = None, expected: dict | None = None,
                    allow_inactive: bool = False) -> tuple[dict, dict | None]:
    context = db.planning_write_context(allow_inactive=allow_inactive)
    if base is not None and int(base) != int(context["checkpoint_id"] or 0):
        raise StalePlanningCheckpointError("active checkpoint no longer matches request base")
    if expected is not None:
        if any(key not in expected for key in ("cycle_id", "cycle_revision", "selection_revision", "checkpoint_id", "athlete_day")):
            raise PlanningBuildPreviewError("cycle_context_required", "Нужен актуальный контекст предложения.")
        if write_token(context) != write_token({**context, **expected}):
            raise PlanningBuildPreviewError("cycle_stale", "Цикл изменился — обновите предложение.")
    return context, context.pop("_checkpoint")


def _bind_cycle_fingerprint(preview: dict, context: dict) -> dict:
    return {**preview, "preview_fingerprint": fingerprint({
        "preview": preview.get("preview_fingerprint"), "cycle": write_token(context)})}


def _checkpoint_session_ids(value: Any) -> set[str]:
    if isinstance(value, dict):
        return {str(item) for key, item in value.items() if key in {"session_id", "leg_id"} and item} | set().union(
            *(_checkpoint_session_ids(item) for item in value.values()))
    if isinstance(value, list):
        return set().union(*(_checkpoint_session_ids(item) for item in value))
    return set()

def _internal_goal_type(value: str) -> str:
    return GOAL_TYPE_MAP.get((value or "").strip().lower(), value)


def _internal_distance(value: str) -> str:
    return DISTANCE_MAP.get((value or "").strip().lower(), value)


def _day_indices(days: Optional[List[str]]) -> List[int]:
    if not days:
        return list(range(7))
    idx = sorted({DAY_MAP[d.strip().lower()] for d in days if d.strip().lower() in DAY_MAP})
    return idx or list(range(7))


def _persisted_demand_level(db: Database) -> str:
    try:
        value = db.get_user_setting(PLANNING_DEMAND_SETTING_KEY, DEFAULT_DEMAND_LEVEL)
    except Exception:
        value = DEFAULT_DEMAND_LEVEL
    return normalize_demand_level(value)


def get_demand(db: Database) -> Dict[str, Any]:
    level = _persisted_demand_level(db)
    return {"demand": demand_profile(level), "options": demand_options()}


def set_demand(db: Database, level: str) -> Dict[str, Any]:
    normalized = normalize_demand_level(level)
    db.set_user_setting(PLANNING_DEMAND_SETTING_KEY, normalized)
    return get_demand(db)


def _demand_preview_data_gap(*, reason: str, has_plan: bool) -> Dict[str, Any]:
    """Shared data-gap envelope for the read-only demand preview."""
    return {
        "has_plan": has_plan,
        "state": "data_gap",
        "reason": reason,
        "current": None,
        "preview": None,
        "base_checkpoint_id": None,
        "preview_fingerprint": None,
    }


def _demand_preview_fingerprint(
    checkpoint: Dict[str, Any],
    demand_level: str,
    final_target_weekly_tss: int,
) -> str:
    """Deterministic stale-guard token for the active checkpoint + demand."""
    identity = (
        f"{checkpoint.get('id') or ''}:"
        f"{checkpoint.get('plan_revision') or ''}:"
        f"{checkpoint.get('goal_plan_snapshot', {}).get('plan_revision') or ''}:"
        f"{demand_level}:{final_target_weekly_tss}"
    )
    return hashlib.sha256(identity.encode("utf-8")).hexdigest()[:40]


def demand_preview(db: Database, level: str) -> Dict[str, Any]:
    """Read-only expected effect of a demand change on the active plan.

    Inputs (goal, distance, availability, recent load) come from the persisted
    checkpoint; only the demand level differs. Never writes, never contacts a
    provider, never fabricates a target when the checkpoint lacks the saved
    weekly-target breakdown.
    """
    write_context, latest = _write_snapshot(db, allow_inactive=True)
    if not isinstance(latest, dict) or not latest.get("goal_plan_snapshot"):
        return _demand_preview_data_gap(reason="Активного плана нет.", has_plan=False)
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    if goal_plan is None:
        return _demand_preview_data_gap(
            reason="Активный checkpoint не удаётся восстановить.",
            has_plan=True,
        )

    breakdown = goal_plan.get("weekly_target_breakdown")
    constraints = dict(goal_plan.get("constraint_summary") or {})
    available_hours = _overview_number(constraints.get("available_hours"))
    if not isinstance(breakdown, dict) or not isinstance(breakdown.get("demand"), dict) or available_hours is None:
        return _demand_preview_data_gap(
            reason="В сохранённом checkpoint нет разбивки недельной цели и доступности.",
            has_plan=True,
        )

    demand_level = normalize_demand_level(level)
    day_indices = [
        int(index)
        for index in (constraints.get("available_day_indices") or [])
        if str(index).lstrip("-").isdigit()
    ]
    _metrics, _banister, activities_df = _current_metrics(db)
    new_breakdown = build_weekly_target_breakdown(
        goal_type=str(goal_plan.get("goal_type") or "Триатлон"),
        distance=str(goal_plan.get("distance") or ""),
        activities_df=activities_df,
        available_hours=float(available_hours),
        available_day_indices=day_indices or None,
        demand=demand_level,
    )

    current_demand = dict(breakdown.get("demand") or {})
    current_final = int(breakdown.get("final_target_weekly_tss") or 0)
    new_final = int(new_breakdown.get("final_target_weekly_tss") or 0)
    availability_cap = int((new_breakdown.get("availability") or {}).get("weekly_capacity_tss") or 0)
    fingerprint = _bind_cycle_fingerprint({"preview_fingerprint": _demand_preview_fingerprint(latest, demand_level, new_final)}, write_context)["preview_fingerprint"]

    return {
        "has_plan": True,
        "state": "available",
        "reason": None,
        "current": {
            "level": str(current_demand.get("level") or ""),
            "label": str(current_demand.get("label") or ""),
            "multiplier": float(current_demand.get("multiplier") or 1.0),
            "final_target_weekly_tss": current_final,
        },
        "preview": {
            "level": str(new_breakdown["demand"]["level"]),
            "label": str(new_breakdown["demand"]["label"]),
            "multiplier": float(new_breakdown["demand"]["multiplier"]),
            "final_target_weekly_tss": new_final,
            "delta_weekly_tss": new_final - current_final,
            "capped": bool(availability_cap > 0 and new_final >= availability_cap),
            "availability_cap_tss": availability_cap,
            "goal_need_tss": int(new_breakdown.get("goal_need_tss") or 0),
            "recent_load_tss": int((new_breakdown.get("recent_load") or {}).get("median_weekly_tss") or 0),
            "base_weekly_tss": int(new_breakdown.get("base_weekly_tss") or 0),
            "rows": list(new_breakdown.get("rows") or []),
        },
        "base_checkpoint_id": int(latest.get("id")) if latest.get("id") is not None else 0,
        "preview_fingerprint": fingerprint,
    }


def _reverse_goal_type(value: str) -> str:
    """Map a persisted Russian goal label back to the build-form key."""
    for key, label in GOAL_TYPE_MAP.items():
        if label == value:
            return key
    return value


def _reverse_distance(value: str) -> str:
    """Map a persisted Russian distance label back to the build-form key."""
    for key, label in DISTANCE_MAP.items():
        if label == value:
            return key
    return value


def planning_edit_context(db: Database) -> Dict[str, Any]:
    """Read-only build inputs of the active checkpoint for the edit stepper.

    Returns exactly what `web/components/planning/PlanBuilder.tsx` needs to
    prefill the four-step editor (English goal/distance keys, weekday keys,
    saved availability, events, demand), so the browser never maps domain
    labels itself. No writes, no provider I/O; missing data is an explicit gap.
    """
    context, latest = current_plan_snapshot(db)
    if not actionable(context):
        return {"has_plan": latest is not None, "state": "data_gap", "reason": "Редактирование выбранного цикла недоступно.", "inputs": None, "cycle_context": context}
    if not isinstance(latest, dict) or not latest.get("goal_plan_snapshot"):
        return {"has_plan": False, "state": "data_gap", "reason": "Активного плана нет.", "inputs": None, "cycle_context": context}
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    if goal_plan is None:
        return {
            "has_plan": True,
            "state": "data_gap",
            "reason": "Активный checkpoint не удаётся восстановить.",
            "cycle_context": context,
            "inputs": None,
        }

    constraints = dict(goal_plan.get("constraint_summary") or {})
    available_hours = _overview_number(constraints.get("available_hours"))
    day_indices = sorted(
        {
            int(index)
            for index in (constraints.get("available_day_indices") or [])
            if str(index).lstrip("-").isdigit() and 0 <= int(index) < len(DAY_MAP)
        }
    )
    day_keys = [list(DAY_MAP.keys())[index] for index in day_indices]
    goal_type = _reverse_goal_type(str(goal_plan.get("goal_type") or ""))
    distance = _reverse_distance(str(goal_plan.get("distance") or ""))
    demand = dict((goal_plan.get("weekly_target_breakdown") or {}).get("demand") or {})
    if not goal_type or not distance or available_hours is None:
        return {
            "has_plan": True,
            "state": "data_gap",
            "reason": "В checkpoint нет достаточных входов для редактирования.",
            "cycle_context": context,
            "inputs": None,
        }

    return {
        "has_plan": True,
        "state": "available",
        "reason": None,
        "cycle_context": context,
        "inputs": {
            "goal_type": goal_type,
            "distance": distance,
            "planning_mode": str(goal_plan.get("planning_mode") or "event_goal"),
            "intent": str(goal_plan.get("planning_intent") or "develop"),
            "focus": str(goal_plan.get("planning_focus") or "balanced_triathlon"),
            "horizon_weeks": int(goal_plan.get("horizon_weeks") or 8),
            "manual_phases": list(goal_plan.get("phases") or []),
            "events": list(goal_plan.get("events") or []),
            "event_date": str(goal_plan.get("event_date") or "")[:10] or None,
            "start_week": str(goal_plan.get("start_week") or "")[:10] or None,
            "available_hours": float(available_hours),
            "available_days": day_keys,
            "demand": str(demand.get("level") or DEFAULT_DEMAND_LEVEL),
        },
    }


@backup_boundary("planning_mutation")
def confirm_demand_change(
    db: Database,
    *,
    level: str,
    base_checkpoint_id: int,
    preview_fingerprint: str,
) -> Dict[str, Any]:
    """Apply an approved demand change as a new checkpoint with provenance.

    Explicit confirm-only mutation: the active checkpoint is replaced by a
    rebuild of the same plan inputs with the new demand level, parented to the
    previewed checkpoint. A stale base or fingerprint raises
    :class:`StalePlanningCheckpointError` (HTTP 409) and writes nothing.
    """
    normalized = str(level or "").strip().lower()
    if normalized not in DEMAND_PROFILES:
        raise ValueError("unknown demand level")
    write_context, latest = _write_snapshot(db, base=base_checkpoint_id)
    latest_id = int(latest.get("id")) if isinstance(latest, dict) and latest.get("id") is not None else 0
    if latest_id != int(base_checkpoint_id):
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id or 'none'} no longer matches demand preview base "
            f"#{int(base_checkpoint_id) or 'none'}"
        )

    preview = demand_preview(db, normalized)
    if preview.get("state") != "available":
        raise ValueError(preview.get("reason") or "demand preview unavailable")
    if preview.get("preview_fingerprint") != str(preview_fingerprint):
        raise StalePlanningCheckpointError("planning inputs changed; request a fresh demand preview")
    if str((preview.get("current") or {}).get("level") or "") == normalized:
        raise ValueError("demand level is already active")

    goal_plan = restore_goal_plan_from_checkpoint(latest)
    assert goal_plan is not None
    constraints = dict(goal_plan.get("constraint_summary") or {})
    day_keys = [
        list(DAY_MAP.keys())[int(index)]
        for index in (constraints.get("available_day_indices") or [])
        if str(index).lstrip("-").isdigit() and 0 <= int(index) < len(DAY_MAP)
    ]
    mode = str(goal_plan.get("planning_mode") or "event_goal")
    built = build_plan(
        db,
        goal_type=str(goal_plan.get("goal_type") or "Триатлон"),
        distance=str(goal_plan.get("distance") or ""),
        event_date=goal_plan.get("event_date"),
        available_hours=float(constraints.get("available_hours") or 10.0),
        available_days=day_keys or None,
        demand=normalized,
        persist=True,
        planning_mode=mode,
        intent=str(goal_plan.get("planning_intent") or "develop"),
        focus=str(goal_plan.get("planning_focus") or "balanced_triathlon"),
        horizon_weeks=int(goal_plan.get("horizon_weeks") or 8),
        manual_phases=list(goal_plan.get("phases") or []) if mode == "manual" else None,
        events=list(goal_plan.get("events") or []),
        expected_base_checkpoint_id=int(base_checkpoint_id),
        start_week=goal_plan.get("start_week"),
        checkpoint_source="demand_change",
        cycle_context=write_context,
    )
    return {
        "applied_checkpoint_id": int(built.get("plan_id") or 0),
        "base_checkpoint_id": int(base_checkpoint_id),
        "checkpoint_source": "demand_change",
        "weekly_target": built.get("weekly_target"),
    }


def _metrics_from_signals(signals: dict[str, Any]) -> dict[str, Any]:
    load = signals.get("load", {}) or {}
    return {
        "ctl": round(float(load.get("ctl") or 0.0), 1),
        "atl": round(float(load.get("atl") or 0.0), 1),
        "tsb": round(float(load.get("tsb") or 0.0), 1),
        "form": load.get("form") or "Недостаточно данных",
    }


def _current_signals(
    db: Database,
    as_of: Optional[date] = None,
) -> tuple[dict[str, Any], pd.DataFrame | None]:
    """Сигналы нагрузки на сегодняшний якорь.

    Issue #597: без ``as_of`` CTL/ATL/TSB замерзали на дате последней
    тренировки — `BanisterModel` достраивает дни только до последней
    активности, поэтому отдых не гасил нагрузку. Отсюда `assess_start_load_state`
    видел глубокую усталость у отдохнувшего спортсмена и резал план
    guard-факторами 0.75/0.85/0.95. Это второй случай дефекта #139 (первый
    закрыт в #231); якорь обязателен для всех потребителей — `current_status`,
    `build_plan`, `apply_adjustment`.

    Допущение: если последняя синхронизация старше якоря, недостающие дни
    достраиваются нулями и гасят EWMA. Для «сигнала на сегодня» это вернее
    заморозки на дате последней тренировки, но это допущение о данных, а не
    факт.
    """
    df = db.get_activities(90)
    anchor = as_of or athlete_local_date()
    # Issue #731: CTL/ATL/TSB считаются по каноническому окну (как в readiness
    # снапшоте), а не по включительной границе get_activities(90) — иначе числа
    # «Плана» расходятся с «Обзором» и снапшотом.
    metrics_df = canonical_activities_frame(db, anchor)
    return (
        assemble_signals(activities_df=df, as_of=anchor, metrics_activities_df=metrics_df),
        df,
    )


def _current_metrics(db: Database):
    signals, df = _current_signals(db)
    return _metrics_from_signals(signals), BanisterModel(), df


def _start_week(today: Optional[date] = None) -> date:
    # Начало недели атлета, а не хоста: при расхождении ATHLETE_TIMEZONE
    # с зоной сервера план стартовал бы с чужого понедельника (issue #601).
    today = today or athlete_local_date()
    return today - timedelta(days=today.weekday())  # Monday of current week


def _goal_plan_date_bounds(goal_plan: Dict[str, Any]) -> tuple[str | None, str | None]:
    dates: list[str] = []
    for item in list(goal_plan.get("daily_plan") or []):
        if not isinstance(item, (list, tuple)) or not item:
            continue
        value = item[0]
        if hasattr(value, "date"):
            dates.append(value.date().isoformat())
        elif hasattr(value, "isoformat") and not isinstance(value, str):
            dates.append(str(value.isoformat())[:10])
        else:
            text = str(value or "").strip()
            if text:
                dates.append(text[:10])
    if not dates:
        return None, None
    return min(dates), max(dates)


def _apply_active_coach_constraints(
    db: Database,
    goal_plan: Dict[str, Any],
    cycle_context: dict,
) -> tuple[Dict[str, Any], Dict[str, Any]]:
    start_date, end_date = _goal_plan_date_bounds(goal_plan)
    if not start_date or not end_date:
        return goal_plan, {"applied_count": 0, "protected_dates": [], "constraints": []}

    constraints = db.get_coach_constraints(
        start_date=start_date,
        end_date=end_date,
        active_only=True,
        limit=500,
    )
    conn = db._connect()
    try:
        store = PlanningCycleStore(conn)
        owners = {row["cycle_id"] for row in constraints if row.get("cycle_id") and store.cycle(row["cycle_id"])}
    finally:
        conn.close()
    return apply_constraints_to_goal_plan(goal_plan, scoped_constraints(constraints, cycle_context["cycle_id"], owners))


def current_status(db: Database) -> Dict[str, Any]:
    context, selected_checkpoint = current_plan_snapshot(db)
    checkpoint = summarize_planning_checkpoint(selected_checkpoint)
    today = date.fromisoformat(context["athlete_day"])
    signals, _df = _current_signals(db, as_of=today)
    # Issue #731 (persisted source of truth): пока существует post-sync capture,
    # весь ответ строится от выбранной ревизии — числа, TSB-зависимые
    # интерпретации и рекомендации согласованы между собой; живой канонический
    # расчёт остаётся fallback до первой capture. После изменения данных без
    # capture значение остаётся сохранённым до следующей capture (см.
    # models.load_metrics.persisted_load_metrics).
    persisted_row = select_persisted_load_snapshot(db, today)
    persisted = persisted_load_metrics(persisted_row, today)
    if persisted is not None:
        readiness_snapshot = project_persisted_readiness_snapshot(persisted_row)
        # Reuse canonical readiness presentation so its TSB driver and score
        # follow the same capture as the metrics and the public snapshot.
        signals = project_readiness_snapshot(
            {"signals": signals}, readiness_snapshot
        )["signals"]
        signals = apply_persisted_load_revision(signals, persisted)
        metrics = {
            "ctl": persisted["ctl"],
            "atl": persisted["atl"],
            "tsb": persisted["tsb"],
            "form": persisted["form"],
            "source": "persisted",
            "as_of": persisted["as_of"],
            "observed_at_utc": persisted["observed_at_utc"],
            "snapshot_id": persisted["snapshot_id"],
            "revision": persisted["revision"],
            "capture_mode": persisted["capture_mode"],
        }
    else:
        metrics = {**_metrics_from_signals(signals), "source": "live", "as_of": today.isoformat()}
        readiness_snapshot = build_readiness_snapshot(db, as_of=today)
        # Even on the first read, the evidence must use the exact 90-day
        # window. The separate ACWR frame can contain 91 calendar dates.
        signals = project_readiness_snapshot({"signals": signals}, readiness_snapshot)["signals"]
    active_constraints = db.get_coach_constraints(
        start_date=today.isoformat(),
        end_date=(today + timedelta(days=30)).isoformat(),
        active_only=True,
        limit=100,
    )
    calendar = ((selected_checkpoint or {}).get("goal_plan_snapshot") or {}).get("swim_calendar")
    return {
        "metrics": {
            "ctl": round(float(metrics.get("ctl") or 0.0), 1),
            "atl": round(float(metrics.get("atl") or 0.0), 1),
            "tsb": round(float(metrics.get("tsb") or 0.0), 1),
            "form": metrics.get("form", "Недостаточно данных"),
            "source": metrics.get("source", "live"),
            "as_of": metrics.get("as_of", today.isoformat()),
            "observed_at_utc": metrics.get("observed_at_utc"),
            "snapshot_id": metrics.get("snapshot_id"),
            "revision": metrics.get("revision"),
            "capture_mode": metrics.get("capture_mode"),
        },
        "readiness_snapshot": readiness_snapshot,
        "signals": signals,
        "active_constraint_count": len(active_constraints),
        "active_constraints": active_constraints,
        "has_plan": checkpoint is not None,
        "has_actionable_plan": checkpoint is not None and actionable(context),
        **({"has_authored_swim": True} if calendar else {}),
        "cycle_context": context,
        "checkpoint": checkpoint,
        "demand": demand_profile(_persisted_demand_level(db)),
        "demand_options": demand_options(),
    }


def _overview_date(value: Any) -> date | None:
    """Parse a persisted date defensively for the reader-only overview."""
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value or "")[:10])
    except (TypeError, ValueError):
        return None


def _overview_int(value: Any) -> int:
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


def _overview_event_rows(goal_plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Return only stored A/B/C events; this reader path never discovers new ones."""
    rows: List[Dict[str, Any]] = []
    for item in list(goal_plan.get("events") or []):
        if not isinstance(item, dict):
            continue
        event_date = _overview_date(item.get("date"))
        priority = str(item.get("priority") or "").strip().upper()
        if event_date is None or priority not in {"A", "B", "C"}:
            continue
        rows.append(
            {
                "date": event_date.isoformat(),
                "priority": priority,
                "label": str(item.get("label") or f"Старт {priority}").strip() or f"Старт {priority}",
                "confirmed": item.get("confirmed") is not False,
            }
        )
    return rows


_POST_PLAN_EVENT_BRIDGE_DAYS = 7


def _active_plan_roadmap(goal_plan: Dict[str, Any], *, today: date) -> Dict[str, Any]:
    """Build bounded, proportional phase and event data from one checkpoint."""
    weekly_rows = [
        dict(row)
        for row in list(goal_plan.get("weekly_summary") or [])
        if isinstance(row, dict) and _overview_date(row.get("week_start")) is not None
    ]
    weekly_rows.sort(key=lambda row: _overview_date(row["week_start"]) or date.max)
    if not weekly_rows:
        return {
            "state": "data_gap",
            "reason": "В checkpoint нет дат фаз плана.",
            "segments": [],
            "events": [],
            "current_marker": None,
        }

    week_starts = [_overview_date(row["week_start"]) for row in weekly_rows]
    assert all(value is not None for value in week_starts)
    starts = [value for value in week_starts if value is not None]
    horizon_start = starts[0]
    plan_end_raw = _goal_plan_date_bounds(goal_plan)[1]
    horizon_end = _overview_date(plan_end_raw) or (starts[-1] + timedelta(days=6))
    # A race can fall on the Monday immediately after the final scheduled
    # microcycle. Keep its stored marker in the reader horizon rather than
    # silently dropping a valid A/B/C event at that calendar boundary.
    stored_event_dates = [
        _overview_date(event["date"])
        for event in _overview_event_rows(goal_plan)
    ]
    bridge_end = horizon_end + timedelta(days=_POST_PLAN_EVENT_BRIDGE_DAYS)
    bridged_event_dates = [
        event_date
        for event_date in stored_event_dates
        if event_date is not None and horizon_start <= event_date <= bridge_end
    ]
    if bridged_event_dates:
        horizon_end = max(horizon_end, *bridged_event_dates)
    if horizon_end < horizon_start:
        return {
            "state": "data_gap",
            "reason": "Границы горизонта плана некорректны.",
            "segments": [],
            "events": [],
            "current_marker": None,
        }

    weekly_rows = [
        row
        for row in weekly_rows
        if (_overview_date(row["week_start"]) or date.max) <= horizon_end
    ]
    starts = [_overview_date(row["week_start"]) for row in weekly_rows]
    starts = [value for value in starts if value is not None]
    if not starts:
        return {
            "state": "data_gap",
            "reason": "Даты фаз не входят в горизонт сохранённого плана.",
            "segments": [],
            "events": [],
            "current_marker": None,
        }

    span_days = max(1, (horizon_end - horizon_start).days)
    segments: List[Dict[str, Any]] = []
    group_start = 0
    for index in range(1, len(weekly_rows) + 1):
        previous_phase = str(weekly_rows[index - 1].get("phase") or "Не указана").strip() or "Не указана"
        next_phase = (
            str(weekly_rows[index].get("phase") or "Не указана").strip()
            if index < len(weekly_rows)
            else None
        )
        if index < len(weekly_rows) and next_phase == previous_phase:
            continue
        segment_start = starts[group_start]
        segment_end = (starts[index] - timedelta(days=1)) if index < len(starts) else horizon_end
        segment_end = min(segment_end, horizon_end)
        segments.append(
            {
                "phase": previous_phase,
                "start_date": segment_start.isoformat(),
                "end_date": segment_end.isoformat(),
                "duration_days": (segment_end - segment_start).days + 1,
                "start_percent": round(((segment_start - horizon_start).days / span_days) * 100, 2),
                "end_percent": round(((segment_end - horizon_start).days / span_days) * 100, 2),
                "is_current": segment_start <= today <= segment_end,
            }
        )
        group_start = index

    events = []
    for event in _overview_event_rows(goal_plan):
        event_date = _overview_date(event["date"])
        assert event_date is not None
        if horizon_start <= event_date <= horizon_end:
            events.append(
                {
                    **event,
                    "position_percent": round(((event_date - horizon_start).days / span_days) * 100, 2),
                }
            )
    current_marker = None
    if horizon_start <= today <= horizon_end:
        current_marker = {
            "date": today.isoformat(),
            "position_percent": round(((today - horizon_start).days / span_days) * 100, 2),
        }

    return {
        "state": "available",
        "reason": None,
        "horizon_start": horizon_start.isoformat(),
        "horizon_end": horizon_end.isoformat(),
        "segments": segments,
        "events": events,
        "current_marker": current_marker,
    }


def _sample_form_points(
    dates: List[Any],
    ctl: List[float],
    atl: List[float],
    tsb: List[float],
    *,
    required_dates: set[str] | None = None,
) -> List[Dict[str, Any]]:
    """Bound a daily Banister series to weekly points plus explicit boundaries."""
    required_dates = required_dates or set()
    points: List[Dict[str, Any]] = []
    for index, value in enumerate(dates):
        point_date = value.date() if hasattr(value, "date") else _overview_date(value)
        if point_date is None:
            continue
        iso_date = point_date.isoformat()
        if index % 7 != 0 and index != len(dates) - 1 and iso_date not in required_dates:
            continue
        points.append(
            {
                "date": iso_date,
                "ctl": round(float(ctl[index]), 1),
                "atl": round(float(atl[index]), 1),
                "tsb": round(float(tsb[index]), 1),
            }
        )
    return points


def _active_plan_form_projection(
    db: Database,
    goal_plan: Dict[str, Any],
    *,
    today: date,
    planning_mode: str,
    event: Dict[str, Any] | None,
) -> Dict[str, Any]:
    """Return actual and planned form series without provider I/O or writes."""
    activities = db.get_activities(90)
    if activities is None or activities.empty or not {"date", "tss"}.issubset(activities.columns):
        return {
            "state": "data_gap",
            "reason": "Недостаточно локальной истории нагрузок для прогноза формы.",
            "boundary_date": today.isoformat(),
            "actual_points": [],
            "forecast_points": [],
            "summary": None,
        }

    history = activities[["date", "tss"]].copy()
    history["date"] = pd.to_datetime(history["date"], errors="coerce")
    history["tss"] = pd.to_numeric(history["tss"], errors="coerce").fillna(0.0)
    history = history.dropna(subset=["date"])
    history = history[history["date"].dt.date <= today]
    if history.empty:
        return {
            "state": "data_gap",
            "reason": "Локальная история не содержит нагрузок до сегодняшней даты.",
            "boundary_date": today.isoformat(),
            "actual_points": [],
            "forecast_points": [],
            "summary": None,
        }

    daily_history = history.groupby(history["date"].dt.normalize())["tss"].sum().sort_index()
    daily_index = pd.date_range(start=daily_history.index.min(), end=pd.Timestamp(today), freq="D")
    daily_history = daily_history.reindex(daily_index, fill_value=0.0)
    banister = BanisterModel()
    actual_dates, actual_ctl, actual_atl, actual_tsb = banister.calculate_ctl_atl_tsb(
        daily_history.tolist(), daily_history.index.tolist()
    )
    if not actual_dates:
        return {
            "state": "data_gap",
            "reason": "Не удалось построить фактическую траекторию формы.",
            "boundary_date": today.isoformat(),
            "actual_points": [],
            "forecast_points": [],
            "summary": None,
        }

    future_daily = []
    for item in list(goal_plan.get("daily_plan") or []):
        if not isinstance(item, (tuple, list)) or len(item) < 2:
            continue
        planned_date = _overview_date(item[0])
        if planned_date is None or planned_date <= today:
            continue
        try:
            planned_tss = float(item[1] or 0.0)
        except (TypeError, ValueError):
            continue
        future_daily.append((datetime.combine(planned_date, datetime.min.time()), planned_tss, {}))
    future_daily.sort(key=lambda item: item[0])
    if not future_daily:
        return {
            "state": "data_gap",
            "reason": "В checkpoint нет будущих дней плана для прогноза формы.",
            "boundary_date": today.isoformat(),
            "actual_points": [],
            "forecast_points": [],
            "summary": None,
        }

    event_date = _overview_date((event or {}).get("date"))
    target_date = event_date if planning_mode == "event_goal" and event_date else future_daily[-1][0].date()
    final_planned_date = future_daily[-1][0].date()
    # Weekly schedules can end on Sunday while the persisted race sits on the
    # following Monday. Add only that short, zero-load calendar bridge so the
    # existing forecast can include its saved race load at the real target.
    if (
        final_planned_date
        < target_date
        <= final_planned_date + timedelta(days=_POST_PLAN_EVENT_BRIDGE_DAYS)
    ):
        for offset in range(1, (target_date - final_planned_date).days + 1):
            bridge_date = final_planned_date + timedelta(days=offset)
            future_daily.append((datetime.combine(bridge_date, datetime.min.time()), 0.0, {}))
    if target_date < future_daily[0][0].date() or target_date > future_daily[-1][0].date():
        return {
            "state": "data_gap",
            "reason": "Целевая дата не входит в сохранённый будущий горизонт плана.",
            "boundary_date": today.isoformat(),
            "actual_points": [],
            "forecast_points": [],
            "summary": None,
        }
    current_metrics = {
        "ctl": float(actual_ctl[-1]),
        "atl": float(actual_atl[-1]),
        "tsb": float(actual_tsb[-1]),
    }
    # `_forecast` owns the planner's existing Banister simulation. Requesting
    # the target date only adds a sampled point; it does not alter its formula.
    forecast = _forecast(
        banister,
        current_metrics,
        future_daily,
        future_daily[0][0].date(),
        race_forecast_loads=goal_plan.get("race_forecast_loads"),
        required_dates={target_date.isoformat()},
    )
    forecast_points = list(forecast.get("points") or [])
    target_point = next(
        (point for point in forecast_points if point.get("date") == target_date.isoformat()),
        None,
    )
    if not forecast_points or target_point is None:
        return {
            "state": "data_gap",
            "reason": "Недостаточно точек планового прогноза формы.",
            "boundary_date": today.isoformat(),
            "actual_points": [],
            "forecast_points": [],
            "summary": None,
        }

    return {
        "state": "available",
        "reason": None,
        "boundary_date": today.isoformat(),
        "actual_points": _sample_form_points(actual_dates, actual_ctl, actual_atl, actual_tsb),
        "forecast_points": forecast_points,
        "summary": {
            "current_ctl": round(float(actual_ctl[-1]), 1),
            "peak_projected_ctl": round(max(float(point["ctl"]) for point in forecast_points), 1),
            "projected_ctl": float(target_point["ctl"]),
            "projected_tsb": float(target_point["tsb"]),
            "target_date": target_date.isoformat(),
            "target_kind": "event" if planning_mode == "event_goal" and event_date else "horizon_end",
            "days_to_goal": max(0, (target_date - today).days) if planning_mode == "event_goal" and event_date else None,
        },
    }


def _overview_number(value: Any) -> float | None:
    """Return a persisted numeric fact or ``None`` without manufacturing a default."""
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def _active_plan_availability(
    goal_plan: Dict[str, Any],
    *,
    selected_week_start: date | None,
) -> Dict[str, Any]:
    """Describe saved weekly availability and planned session volume.

    Planned values use the same current/nearest/last week selected by the
    overview. The planning checkpoint has a weekly availability contract only;
    it has no persisted daily minute limits, so this reader deliberately
    exposes that absence rather than allocating the weekly total across days.
    """
    daily_gap = {
        "state": "data_gap",
        "reason": "В сохранённом checkpoint нет дневных лимитов доступности.",
        "days": [],
    }
    period = (
        {
            "kind": "selected_week",
            "week_start": selected_week_start.isoformat(),
            "week_end": (selected_week_start + timedelta(days=6)).isoformat(),
        }
        if selected_week_start is not None
        else None
    )
    constraints = dict(goal_plan.get("constraint_summary") or {})
    available_hours = _overview_number(constraints.get("available_hours"))
    raw_labels = constraints.get("available_day_labels")
    available_days = [str(label) for label in raw_labels if str(label).strip()] if isinstance(raw_labels, list) else []
    if not available_days:
        raw_indices = constraints.get("available_day_indices")
        if isinstance(raw_indices, list):
            try:
                indices = [int(index) for index in raw_indices]
            except (TypeError, ValueError):
                indices = []
            if indices and all(0 <= index < len(WEEKDAY_LABELS_RU) for index in indices):
                available_days = [WEEKDAY_LABELS_RU[index] for index in indices]

    if available_hours is None or not available_days:
        return {
            "state": "data_gap",
            "reason": "В сохранённом checkpoint нет недельной доступности.",
            "available_hours": None,
            "available_minutes": None,
            "available_days": [],
            "period": period,
            "planned_minutes": None,
            "planned_hours": None,
            "session_count": None,
            "daily": daily_gap,
        }

    if selected_week_start is None:
        return {
            "state": "data_gap",
            "reason": "В сохранённом checkpoint нет выбранной недели плана.",
            "available_hours": None,
            "available_minutes": None,
            "available_days": [],
            "period": None,
            "planned_minutes": None,
            "planned_hours": None,
            "session_count": None,
            "daily": daily_gap,
        }

    selected_week_end = selected_week_start + timedelta(days=7)
    sessions: List[Dict[str, Any]] = []
    for day in plan_days(goal_plan):
        session_date = _overview_date(day.get("date"))
        if session_date is None or not selected_week_start <= session_date < selected_week_end:
            continue
        sessions.extend(
            session
            for session in list(day.get("sessions") or [])
            if isinstance(session, dict)
        )
    planned_minutes = sum(_overview_int(session.get("duration_minutes")) for session in sessions)
    return {
        "state": "available",
        "reason": None,
        "available_hours": round(available_hours, 1),
        "available_minutes": _overview_int(available_hours * 60),
        "available_days": available_days,
        "period": period,
        "planned_minutes": planned_minutes,
        "planned_hours": round(planned_minutes / 60.0, 1),
        "session_count": len(sessions),
        "daily": daily_gap,
    }


def _active_plan_weekly_target_explanation(goal_plan: Dict[str, Any]) -> Dict[str, Any]:
    """Return the already saved target calculation with its demand multiplier."""
    raw = goal_plan.get("weekly_target_breakdown")
    if not isinstance(raw, dict):
        raw = {}
    availability = raw.get("availability") if isinstance(raw.get("availability"), dict) else {}
    recent_load = raw.get("recent_load") if isinstance(raw.get("recent_load"), dict) else {}
    values = {
        "goal_need_tss": _overview_number(raw.get("goal_need_tss")),
        "availability_cap_tss": _overview_number(availability.get("weekly_capacity_tss")),
        "recent_load_tss": _overview_number(recent_load.get("median_weekly_tss")),
        "base_weekly_tss": _overview_number(raw.get("base_weekly_tss")),
        "final_target_weekly_tss": _overview_number(raw.get("final_target_weekly_tss")),
    }
    raw_demand = raw.get("demand") if isinstance(raw.get("demand"), dict) else {}
    multiplier = _overview_number(raw_demand.get("multiplier"))
    demand = (
        {
            "level": str(raw_demand.get("level") or ""),
            "label": str(raw_demand.get("label") or ""),
            "multiplier": multiplier,
        }
        if raw_demand.get("level") and raw_demand.get("label") and multiplier is not None
        else None
    )
    if any(value is None for value in values.values()) or demand is None:
        return {
            "state": "data_gap",
            "reason": "В сохранённом checkpoint нет разбивки недельной цели.",
            "rows": [],
            **{key: None for key in values},
            "demand": None,
        }

    allowed_keys = {"goal_need", "availability_cap", "recent_load", "base_weekly_tss"}
    rows = [
        {
            "key": str(row.get("key") or ""),
            "label": str(row.get("label") or ""),
            "value": _overview_int(row.get("value")),
            "unit": str(row.get("unit") or ""),
            "detail": str(row.get("detail") or ""),
        }
        for row in list(raw.get("rows") or [])
        if isinstance(row, dict) and str(row.get("key") or "") in allowed_keys
    ]
    if {row["key"] for row in rows} != allowed_keys:
        return {
            "state": "data_gap",
            "reason": "В сохранённом checkpoint нет полной разбивки недельной цели.",
            "rows": [],
            **{key: None for key in values},
            "demand": None,
        }
    return {
        "state": "available",
        "reason": None,
        "rows": rows,
        **{key: _overview_int(value) for key, value in values.items()},
        "demand": demand,
    }


def active_plan_overview(db: Database) -> Dict[str, Any]:
    """Project the active checkpoint into a compact, reader-facing overview.

    This is deliberately a checkpoint-only read. In particular it does not
    discover events or ask an activity provider for new execution evidence.
    """
    context, checkpoint = current_plan_snapshot(db)
    goal_plan = restore_goal_plan_from_checkpoint(checkpoint)
    if not checkpoint or not goal_plan:
        return {"has_plan": False, "has_actionable_plan": False, "cycle_context": context}

    today = date.fromisoformat(context["athlete_day"])
    planning_mode = str(goal_plan.get("planning_mode") or "").strip() or "training_goal"
    events = [dict(item) for item in list(goal_plan.get("events") or []) if isinstance(item, dict)]
    confirmed_a_event = next(
        (
            item
            for item in events
            if str(item.get("priority") or "").upper() == "A"
            and item.get("confirmed") is True
        ),
        None,
    )

    event: Dict[str, Any] | None = None
    if confirmed_a_event is not None:
        event_date = _overview_date(confirmed_a_event.get("date"))
        event = {
            "label": str(confirmed_a_event.get("label") or "A-цель").strip() or "A-цель",
            "priority": "A",
            "date": event_date.isoformat() if event_date else None,
            "confirmed": True,
        }

    weekly_rows = [
        dict(row)
        for row in list(goal_plan.get("weekly_summary") or [])
        if isinstance(row, dict)
    ]
    parsed_week_starts = [_overview_date(row.get("week_start")) for row in weekly_rows]
    current_week = context["current_week"]
    current_index = current_week["number"] - 1 if current_week else None

    completed_weeks = sum(
        1
        for week_start in parsed_week_starts
        if week_start is not None and week_start + timedelta(days=7) <= today
    )
    total_weeks = len(weekly_rows) or _overview_int(goal_plan.get("horizon_weeks"))
    progress_status = "completed" if total_weeks and completed_weeks >= total_weeks else "active"

    checkpoint_summary = summarize_planning_checkpoint(checkpoint) or {}
    execution_summary = checkpoint_summary.get("execution_reconciliation")
    weekly_review = checkpoint_summary.get("execution_weekly_review")
    if isinstance(execution_summary, dict):
        execution = {
            "state": "available",
            "label": str(execution_summary.get("compact_label") or "Статус выполнения доступен"),
            "description": str(execution_summary.get("description") or ""),
        }
    elif isinstance(weekly_review, dict) and weekly_review.get("headline"):
        execution = {
            "state": "available",
            "label": str(weekly_review["headline"]),
            "description": str(weekly_review.get("review_badge") or ""),
        }
    else:
        execution = {
            "state": "data_gap",
            "label": "В последнем checkpoint нет сохранённой сводки выполнения.",
            "description": "Актуальные локальные данные доступны во вкладке «Выполнение».",
        }

    goal = {
        "goal_type": str(goal_plan.get("goal_type") or "").strip() or None,
        "distance": str(goal_plan.get("distance") or "").strip() or None,
        "planning_mode": planning_mode,
        "event": event,
    }
    if planning_mode == "training_goal":
        timeline: Dict[str, Any] = {
            "kind": "rolling",
            "horizon_weeks": _overview_int(goal_plan.get("horizon_weeks") or total_weeks),
        }
    else:
        event_date = _overview_date((event or {}).get("date"))
        timeline = {
            "kind": "event",
            "event": event,
            "days_remaining": max(0, (event_date - today).days) if event_date else None,
            "weeks_remaining": max(0, (event_date - today).days // 7) if event_date else None,
        }

    roadmap = _active_plan_roadmap(goal_plan, today=today)
    form_projection = _active_plan_form_projection(
        db,
        goal_plan,
        today=today,
        planning_mode=planning_mode,
        event=event,
    )
    availability = _active_plan_availability(
        goal_plan,
        selected_week_start=parsed_week_starts[current_index] if current_index is not None else None,
    )
    weekly_target_explanation = _active_plan_weekly_target_explanation(goal_plan)
    stored_science_audit = goal_plan.get("science_audit")
    science_audit = (
        dict(stored_science_audit)
        if isinstance(stored_science_audit, dict)
        else audit_training_plan(goal_plan, source="current_policy")
    )

    return {
        "has_plan": True,
        "has_actionable_plan": actionable(context),
        "cycle_context": context,
        "last_week": context["last_week"],
        "build_readiness": historical_build_readiness(goal_plan),
        "entry_load": historical_entry_load(goal_plan),
        "goal": goal,
        "timeline": timeline,
        "current_week": current_week,
        "progress": {
            "completed_weeks": min(completed_weeks, total_weeks),
            "total_weeks": total_weeks,
            "status": progress_status,
            "status_label": {"period_ended": "Период закончился", "scheduled": "Цикл запланирован", "in_progress": "Подготовка идёт", "indeterminate": "Состояние цикла не определено"}.get(context["state"], "Текущего цикла нет"),
        },
        "execution": execution,
        "roadmap": roadmap,
        "form_projection": form_projection,
        "availability": availability,
        "weekly_target_explanation": weekly_target_explanation,
        "science_audit": science_audit,
        "weeks": [
            {
                "number": index + 1,
                "week_start": week_start.isoformat() if week_start else None,
                "phase": str(row.get("phase") or "").strip() or None,
                "weekly_tss": _overview_int(row.get("weekly_tss")),
            }
            for index, (row, week_start) in enumerate(zip(weekly_rows, parsed_week_starts))
        ],
    }


def target_preview(
    db: Database,
    *,
    goal_type: str,
    distance: str,
    available_hours: float,
    available_days: Optional[List[str]] = None,
    demand: Optional[str] = None,
) -> Dict[str, Any]:
    _metrics, _banister, activities_df = _current_metrics(db)
    gt = _internal_goal_type(goal_type)
    dist = _internal_distance(distance)
    day_indices = _day_indices(available_days)
    demand_level = normalize_demand_level(demand or _persisted_demand_level(db))
    breakdown = build_weekly_target_breakdown(
        goal_type=gt,
        distance=dist,
        activities_df=activities_df,
        available_hours=available_hours,
        available_day_indices=day_indices,
        demand=demand_level,
    )
    return {
        "goal": {"goal_type": gt, "distance": dist},
        "weekly_target": public_weekly_target_payload(breakdown),
        "breakdown": {
            "rows": list(breakdown.get("rows", []) or []),
            "availability": dict(breakdown.get("availability", {}) or {}),
            "recent_load": dict(breakdown.get("recent_load", {}) or {}),
        },
        "demand": dict(breakdown.get("demand", {}) or {}),
        "options": demand_options(),
    }


def _build_activities_frame(payload: Mapping[str, Any]) -> pd.DataFrame:
    frame = pd.DataFrame(payload["data"], columns=payload["columns"])
    if not frame.empty:
        frame["date"] = pd.to_datetime(frame["date"], errors="coerce").dt.normalize()
    return frame


def _manual_planning_lthr(
    db: Database, conn: sqlite3.Connection, profile: Mapping[str, Any],
) -> dict[str, Any]:
    """Capture only active overrides. A reset restores the original inputs."""
    journal = ThresholdOverrideStore(conn)
    slots = {}
    for sport in DISCIPLINES:
        event = journal.current("lthr", sport)
        if not event or event["action"] != "set":
            continue
        resolved = resolve_threshold_contexts(
            db, "lthr", sport, profile=profile, manual_state=event
        )
        if resolved["planning_source"] == "manual":
            # SQLite timestamps have second precision. The id distinguishes
            # reset + set at the same value from an idempotent retry.
            slots[sport] = {
                "status": "valid", "bpm": resolved["planning_value"],
                "source": f"manual.lthr.{sport}", "observed_at": resolved["manual_at"],
                "manual_event_id": event["id"],
            }
    return slots


def _capture_plan_build_inputs(
    db: Database, parameters: BuildParameters, *, conn: sqlite3.Connection | None = None,
    checkpoint_source: str = "initial_plan",
    lifecycle_context: dict[str, Any] | None = None,
    include_entry: bool = True,
) -> BuildInputSnapshot:
    """Capture all calculation dependencies on exactly one explicit read transaction."""
    if conn is None:
        own = db._connect()
        try:
            own.execute("BEGIN")
            return _capture_plan_build_inputs(db, parameters, conn=own, checkpoint_source=checkpoint_source,
                                              lifecycle_context=lifecycle_context, include_entry=include_entry)
        finally:
            own.rollback()
            own.close()

    as_of = athlete_local_date()
    cutoff = db._cutoff_date(90)
    revision_time = datetime.now().isoformat()
    raw = parameters.as_dict()
    lifecycle, ownership = None, None
    if raw.get("action") or lifecycle_context is not None:
        lifecycle, ownership = capture_lifecycle(PlanningCycleStore(conn), raw, as_of, frozen=lifecycle_context)
        raw["start_week"] = ownership["calendar_week_start"]
        latest = db._get_current_planning_checkpoint(conn)
        latest_id = lifecycle["base_checkpoint_id"]
    else:
        latest = db._get_latest_planning_checkpoint(conn)
        latest_id = int((latest or {}).get("id") or 0)
    expected = raw.get("base_checkpoint_id")
    if expected is not None and int(expected) != latest_id:
        raise StalePlanningCheckpointError("Активный план изменился — пересоберите предпросмотр.")
    settings = dict(conn.execute(
        "SELECT key, value FROM user_settings WHERE key IN (?, ?)",
        (PLANNING_DEMAND_SETTING_KEY, "planning_profile"),
    ).fetchall())
    mode = str(raw.get("planning_mode") or "event_goal").strip().lower()
    intent = str(raw.get("intent") or "develop").strip().lower()
    if mode not in PLANNING_MODES or intent not in PLANNING_INTENTS:
        raise ValueError("invalid planning_mode or intent")
    values = {
        "goal_type": _reverse_goal_type(_internal_goal_type(raw["goal_type"])),
        "distance": _reverse_distance(_internal_distance(raw["distance"])),
        "event_date": raw.get("event_date"),
        "start_week": raw.get("start_week") or _start_week(as_of).isoformat(),
        "planning_mode": mode, "intent": intent,
        "focus": str(raw.get("focus") or "balanced_triathlon"),
        "horizon_weeks": int(raw.get("horizon_weeks") or 8),
        "manual_phases": raw.get("manual_phases"), "events": raw.get("events"),
        "available_hours": float(raw.get("available_hours", 10.0)),
        "available_days": [list(DAY_MAP)[index] for index in _day_indices(raw.get("available_days"))],
        "demand": normalize_demand_level(raw.get("demand") or settings.get(PLANNING_DEMAND_SETTING_KEY)),
        "base_checkpoint_id": latest_id,
    }
    values.update(normalize_entry_inputs(raw.get("history_coverage"), raw.get("initial_dose_limits"), as_of=as_of))
    if values["available_hours"] < 0:
        raise ValueError("available_hours must be nonnegative")
    events, _, _, weeks = _plan_build_calendar(values)
    values["events"] = events
    start = date.fromisoformat(values["start_week"])
    end = start + timedelta(days=weeks * 7 - 1)
    if lifecycle is not None:
        actual_start = date.fromisoformat(lifecycle["start_date"])
        if lifecycle["action"] == "start_new":
            if any(date.fromisoformat(event["date"]) < actual_start for event in events):
                raise PlanningBuildPreviewError("invalid_start_date", "В новом цикле есть старт раньше даты начала.", status=422)
        else:
            end = min(end, date.fromisoformat(ownership["cycle"]["end_date"]))
            if end < max(actual_start, as_of):
                raise PlanningBuildPreviewError("invalid_start_date", "В изменении не осталось будущего периода.", status=422)
        lifecycle["end_date"] = end.isoformat()
        if lifecycle_context is not None and lifecycle != lifecycle_context:
            raise PlanningBuildPreviewError("cycle_stale", "Контекст цикла изменился.")
    constraint_start = max(as_of, date.fromisoformat(lifecycle["start_date"])) if lifecycle else start
    constraint_rows = db._get_coach_constraints(conn, constraint_start.isoformat(), end.isoformat(), True, 500)
    known_owners = {row["cycle_id"] for row in constraint_rows
                    if row.get("cycle_id") and PlanningCycleStore(conn).cycle(row["cycle_id"])} if lifecycle else set()
    activities = db._get_activities(conn, cutoff)
    # #887: started_at_proven is write-time provenance metadata, not a build
    # calculation input — excluding it keeps build-input digests (and hence
    # pending-preview validity) stable across the additive column.
    if "started_at_proven" in activities.columns:
        activities = activities.drop(columns=["started_at_proven"])
    # SQL/pandas missing values are absent evidence. Infinity is not missing
    # and canonical serialization rejects it instead of publishing a bad plan.
    frame = activities.astype(object).where(pd.notna(activities), None)
    sources = {
        "activities": {"columns": list(frame.columns), "data": frame.values.tolist()},
        "latest_checkpoint": latest,
        "athlete_profile": db._get_athlete_profile(conn) or {},
        "constraints": scoped_constraints(constraint_rows, lifecycle["target_cycle_id"], known_owners) if lifecycle else constraint_rows,
        "settings": settings,
    }
    # Freeze the FTP source and value in the same transaction as the profile.
    ftp_context = resolve_threshold_contexts(
        db, "ftp", profile=sources["athlete_profile"],
        manual_state=db._get_manual_threshold_state(conn, "ftp", "bike"),
    )
    # The profile is already part of legacy digests. Only an active override
    # adds a dependency, even if its value equals the imported FTP.
    if ftp_context["planning_source"] == "manual":
        sources["planning_ftp"] = {
            "value": ftp_context["planning_value"], "source": ftp_context["planning_source"],
        }
    manual_lthr = _manual_planning_lthr(db, conn, sources["athlete_profile"])
    if manual_lthr:
        sources["planning_lthr"] = manual_lthr
    if lifecycle:
        sources["constraint_ownership"] = constraint_rows
        if include_entry:
            sources["entry_inputs"] = capture_entry_inputs(conn, frame, latest, lifecycle, values)
    sources_json = canonical_json(sources)
    context = {
        "athlete_day": as_of.isoformat(), "athlete_timezone": Settings.ATHLETE_TIMEZONE,
        "activity_cutoff": cutoff, "constraint_start": constraint_start.isoformat(), "constraint_end": end.isoformat(),
        "effective_horizon_weeks": weeks,
        "components": dependency_components(sources_json),
        "versions": {
            "protocol": build_protocol.PROTOCOL_VERSION, "canonical": build_protocol.CANONICAL_VERSION,
            "build": build_protocol.PLANNING_BUILD_RULE_VERSION, "catalog": CATALOG_VERSION,
            "selector": SELECTOR_RULE_VERSION, "materializer": MATERIALIZER_RULE_VERSION,
            "sport_lthr": SPORT_LTHR_RULE_VERSION,
            "overlay": RACE_OVERLAY_RULE_VERSION, "science": SCIENCE_POLICY_VERSION,
            "build_readiness": READINESS_POLICY_VERSION,
            "entry_load": ENTRY_LOAD_POLICY_VERSION,
        },
    }
    if lifecycle:
        context.update(lifecycle=lifecycle, cycle_ownership=ownership)
        context["versions"]["protocol"] = 2
        context["versions"]["cycle_build"] = "cycle-build-v2"
        if include_entry:
            context["versions"]["entry_final"] = "entry-final-v1"
    return BuildInputSnapshot(BuildParameters.from_mapping(values), sources_json,
                              canonical_json(context), revision_time, checkpoint_source)


def prepare_plan_build(
    db: Database, *, parameters: BuildParameters, origin: Literal["planning_ui", "coach"],
) -> dict[str, Any]:
    """Retain a complete, current preview without changing the active plan/settings."""
    if origin not in {"planning_ui", "coach"}:
        raise ValueError("unsupported planning preview origin")
    if parameters.as_dict().get("action") not in {"start_new", "edit_current"}:
        raise PlanningBuildPreviewError("cycle_context_required", "Выберите новый цикл или изменение текущего.")
    try:
        snapshot = _capture_plan_build_inputs(db, parameters)
        prepared = _calculate_plan_build(snapshot)
        require_entry(prepared)
        require_prepared_readiness(prepared)
        values = snapshot.parameters.as_dict()
        writes = {}
        if origin == "planning_ui":
            from services.planning_profile import normalize_profile
            writes["planning_profile"] = normalize_profile({**values, "source": "planning_form"})
        if origin == "planning_ui" or parameters.as_dict().get("demand") is not None:
            writes[PLANNING_DEMAND_SETTING_KEY] = values["demand"]
        prepared = replace(prepared, settings_write_json=canonical_json(writes))

        def dependency_recheck(conn):
            try:
                return _capture_plan_build_inputs(db, snapshot.parameters, conn=conn,
                    lifecycle_context=snapshot.context().get("lifecycle")).dependency_digest
            except (ValueError, TypeError, KeyError):
                return ""  # changed/unusable dependencies, not a second initial request

        row = store_pending(
            db, prepared, origin=origin, now=datetime.now(timezone.utc),
            recheck=dependency_recheck,
        )
    except CycleStateCorrupt as exc:
        raise PlanningBuildPreviewError("cycle_corrupt", "Состояние цикла повреждено; требуется проверка.", status=500) from exc
    except StalePlanningCheckpointError as exc:
        raise PlanningBuildPreviewError("preview_stale", "Данные изменились — пересоберите предпросмотр.") from exc
    except sqlite3.Error as exc:
        busy = isinstance(exc, sqlite3.OperationalError) and any(word in str(exc).lower() for word in ("locked", "busy"))
        raise PlanningBuildPreviewError(
            "planning_busy" if busy else "planning_storage_error",
            "Хранилище занято; повторите запрос." if busy else "Не удалось сохранить предпросмотр; повторите запрос.",
            status=503 if busy else 500, retryable=True,
        ) from exc
    return preview_response(row)


@backup_boundary("planning_mutation")
def confirm_plan_build(
    db: Database, *, preview_id: str, origin: Literal["planning_ui", "coach"],
    proposal_id: int | None = None,
) -> dict[str, Any]:
    """Apply the retained result once; retry returns its durable receipt."""
    from api.planning_build_contract import BuildConfirmResponse, BuildPreviewResponseV2
    from pydantic import ValidationError

    def recheck(conn: sqlite3.Connection, row: dict[str, Any]) -> bool:
        try:
            captured = _capture_plan_build_inputs(db, BuildParameters(row["parameters_json"]), conn=conn,
                lifecycle_context=json.loads(row["cycle_context_json"]) if row["schema_version"] == 2 else None)
            return captured.dependency_digest == row["dependency_digest"]
        except (ValueError, TypeError, KeyError):
            # Current dependencies may have become unusable since preparation.
            return False

    def validate_response(result: dict[str, Any]) -> None:
        try:
            model = BuildPreviewResponseV2 if result["confirmation"]["protocol_version"] == 2 else BuildConfirmResponse
            model.model_validate(result)
            canonical_json(result)
        except (ValidationError, ValueError, TypeError) as exc:
            raise PlanningBuildPreviewError("preview_corrupt", "Предпросмотр повреждён; требуется проверка.", status=500) from exc

    try:
        return apply_preview(db, preview_id, origin=origin, now=lambda: datetime.now(timezone.utc),
                             recheck=recheck, validate_response=validate_response, proposal_id=proposal_id)
    except sqlite3.Error as exc:
        busy = isinstance(exc, sqlite3.OperationalError) and any(word in str(exc).lower() for word in ("locked", "busy"))
        raise PlanningBuildPreviewError(
            "planning_busy" if busy else "planning_storage_error",
            "Хранилище занято; повторите запрос." if busy else "Не удалось подтвердить план; повторите запрос с тем же предпросмотром.",
            status=503 if busy else 500, retryable=True,
        ) from exc
    except PlanningBuildPreviewError:
        raise
    except Exception as exc:
        # The transaction owner has rolled back (or committed before an unknown
        # response failure). Preserve identity so retry can resolve either case.
        raise PlanningBuildPreviewError(
            "planning_storage_error", "Не удалось подтвердить план; повторите запрос с тем же предпросмотром.",
            status=500, retryable=True,
        ) from exc


def build_plan(
    db: Database,
    *,
    goal_type: str,
    distance: str,
    event_date: str | None,
    available_hours: float,
    available_days: Optional[List[str]] = None,
    demand: Optional[str] = None,
    persist: bool = True,
    planning_mode: str = "event_goal",
    intent: str = "develop",
    focus: str = "balanced_triathlon",
    horizon_weeks: int = 8,
    manual_phases: Optional[List[str]] = None,
    events: Optional[List[Dict[str, Any]]] = None,
    expected_base_checkpoint_id: int | None = None,
    start_week: Optional[date] = None,
    checkpoint_source: str = "initial_plan",
    cycle_context: dict | None = None,
) -> Dict[str, Any]:
    """Trusted/internal facade. Public confirmation moves to the new protocol in M3."""
    if persist and cycle_context is None:
        raise PlanningBuildPreviewError("preview_required", "Сохранение требует подтверждённого предпросмотра с контекстом цикла.")
    cycle_fields = {}
    if cycle_context is not None:
        cycle_fields = {"action": "edit_current", "base_cycle_id": cycle_context["cycle_id"],
                        "base_cycle_revision": cycle_context["cycle_revision"],
                        "base_selection_revision": cycle_context["selection_revision"],
                        "base_checkpoint_id": cycle_context["checkpoint_id"],
                        "replace_current_cycle": False, "start_date": cycle_context["start_date"]}
    parameters = BuildParameters.from_mapping({
        "goal_type": goal_type, "distance": distance, "event_date": event_date,
        "available_hours": available_hours, "available_days": available_days,
        "demand": demand, "planning_mode": planning_mode, "intent": intent,
        "focus": focus, "horizon_weeks": horizon_weeks, "manual_phases": manual_phases,
        "events": events, "start_week": start_week,
        "base_checkpoint_id": expected_base_checkpoint_id,
        **cycle_fields,
    })
    # This trusted facade serves existing non-build mutations, not the M4
    # prepare/confirm protocol. Keep their previous numerical policy and CAS.
    snapshot = _capture_plan_build_inputs(db, parameters, checkpoint_source=checkpoint_source, include_entry=False)
    prepared = _calculate_plan_build(snapshot)
    response = json.loads(prepared.response_json)
    if persist:
        # Legacy non-build writers keep their own CAS/confirmation boundary.
        # Their checkpoint is not a publication through the assessed build protocol.
        checkpoint = json.loads(prepared.checkpoint_json)
        checkpoint["goal_plan_snapshot"].pop("build_readiness", None)
        checkpoint["goal_plan_snapshot"].pop("forecast_input", None)
        for field in ("entry_load", "entry_evidence", "entry_adjustments"):
            checkpoint["goal_plan_snapshot"].pop(field, None)
            response.pop(field, None)
        response["entry_load"] = historical_entry_load({})
        response["build_readiness"] = historical_build_readiness({})
        settings_write = {PLANNING_DEMAND_SETTING_KEY: snapshot.parameters.as_dict()["demand"]} if demand is not None else {}
        saved = db.save_planning_checkpoint(checkpoint, cycle_context=cycle_context,
                                             settings_write=settings_write)
        response.update(plan_id=str(saved["id"]), confirmation_required=False)
    return response


def _plan_build_calendar(parameters: Mapping[str, Any]):
    """Resolve effective event horizon once through the established formulas."""
    gt = _internal_goal_type(parameters["goal_type"])
    dist = _internal_distance(parameters["distance"])
    events = parameters.get("events")
    event_date = parameters.get("event_date")
    start_week = date.fromisoformat(parameters["start_week"])
    mode = parameters["planning_mode"]
    horizon_weeks = parameters["horizon_weeks"]
    plan_events = normalized_events(events)
    if not plan_events and event_date:
        legacy_explicit = build_primary_event(event_date, f"{gt} {dist}")
        if legacy_explicit is not None:
            plan_events = [
                {
                    **legacy_explicit,
                    "source": "user",
                    "priority_provenance": "explicit_user",
                    "confirmed": True,
                    "requires_confirmation": False,
                }
            ]

    anchor = macrocycle_event(plan_events) if mode == "event_goal" else None
    if mode == "event_goal" and anchor is None:
        raise ValueError("event_goal requires a confirmed A event")
    goal_dt = date.fromisoformat(anchor["date"]) if anchor is not None else None
    weeks_to_race = max(1, weeks_until(goal_dt, from_date=start_week)) if goal_dt else None
    weeks_total = int(weeks_to_race or max(4, min(8, int(horizon_weeks or 8))))

    return plan_events, goal_dt, weeks_to_race, weeks_total


def _calculate_plan_build(snapshot: BuildInputSnapshot) -> PreparedPlanBuild:
    """Calculate only from immutable inputs: no SQLite, provider or wall-clock reads."""
    params = snapshot.parameters.as_dict()
    inputs = snapshot.sources()
    context = snapshot.context()
    lifecycle = context.get("lifecycle")
    activities_df = _build_activities_frame(inputs["activities"])
    # The unified assembler also runs readiness, which has its own live-day
    # fallback. This build consumes load only: use its existing canonical
    # Banister/daily-series helper with the explicitly captured anchor.
    metrics = _metrics_from_signals({"load": training_load_metrics(
        activities_df=activities_df, as_of=date.fromisoformat(context["athlete_day"]),
    )})
    banister = BanisterModel()
    goal_type = params["goal_type"]
    distance = params["distance"]
    available_days = params["available_days"]
    available_hours = params["available_hours"]
    planning_mode = params["planning_mode"]
    intent = params["intent"]
    focus = params["focus"]
    manual_phases = params["manual_phases"]
    demand = params["demand"]
    expected_base_checkpoint_id = params["base_checkpoint_id"]
    checkpoint_source = snapshot.checkpoint_source
    gt = _internal_goal_type(goal_type)
    dist = _internal_distance(distance)
    day_indices = _day_indices(available_days)

    start_week = date.fromisoformat(params["start_week"])
    mode = str(planning_mode or "event_goal").strip().lower()
    normalized_intent = str(intent or "develop").strip().lower()
    if mode not in PLANNING_MODES:
        raise ValueError("planning_mode must be event_goal, training_goal, or manual")
    if normalized_intent not in PLANNING_INTENTS:
        raise ValueError("intent must be maintain or develop")

    latest_checkpoint = inputs["latest_checkpoint"]
    latest_checkpoint_id = lifecycle["base_checkpoint_id"] if lifecycle else (
        int(latest_checkpoint.get("id"))
        if isinstance(latest_checkpoint, dict) and latest_checkpoint.get("id") is not None
        else 0
    )
    if expected_base_checkpoint_id is not None and latest_checkpoint_id != int(expected_base_checkpoint_id):
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_checkpoint_id or 'none'} no longer matches preview base "
            f"#{int(expected_base_checkpoint_id) or 'none'}"
        )

    plan_events, goal_dt, weeks_to_race, weeks_total = _plan_build_calendar(params)

    start_weekly_tss_guess = int(float(metrics.get("ctl", 50) or 50) * 7)
    demand_level = normalize_demand_level(demand)
    target_breakdown = build_weekly_target_breakdown(
        goal_type=gt,
        distance=dist,
        activities_df=activities_df,
        available_hours=available_hours,
        available_day_indices=day_indices,
        demand=demand_level,
    )
    target_weekly_tss = int(target_breakdown.get("final_target_weekly_tss") or 0)

    base_weekly = create_weekly_tss_plan(
        start_weekly_tss=start_weekly_tss_guess,
        weeks_total=weeks_total,
        target_weekly_tss=target_weekly_tss,
        deload_every=4,
        taper_weeks=2 if mode == "event_goal" else 0,
        max_ramp=0.10,
    )
    phases = compute_event_aware_phase_schedule(
        weeks_total,
        planning_mode=mode,
        intent=normalized_intent,
        manual_phases=manual_phases,
    )

    mix_overrides: Optional[Dict[str, Dict[str, float]]] = None
    if gt == "Бег":
        mix_overrides = {p: {"run": 1.0, "bike": 0.0, "swim": 0.0} for p in phases}
    elif gt == "Вело":
        mix_overrides = {p: {"run": 0.0, "bike": 1.0, "swim": 0.0} for p in phases}

    weekly_tss_plan, constraint_details, constraint_summary = apply_planning_constraints(
        base_weekly,
        phases,
        gt,
        available_hours=available_hours,
        available_day_indices=day_indices,
        current_tsb=float(metrics.get("tsb") or 0.0),
        current_ctl=float(metrics.get("ctl") or 0.0),
        current_atl=float(metrics.get("atl") or 0.0),
    )

    athlete_profile = inputs["athlete_profile"]
    # Issue #554 regression: the scheduler's hours ceiling is enforced on the
    # week the builder persists, so the projection has to materialize with the
    # same athlete zones the builder receives below. A blind projection counted
    # 300 minutes for a 5-hour Taper week whose persisted sessions were 310.
    build_zone_snapshot = {
        "ftp": inputs.get("planning_ftp", {}).get("value", athlete_profile.get("ftp")),
        "lthr": athlete_profile.get("lthr"),
        "lthr_by_sport": athlete_profile.get("lthr_by_sport"),
        # The profile API/storage name pins the canonical unit. The workout
        # catalog's established input key is shorter but means the same
        # seconds-per-kilometre value.
        "threshold_pace": athlete_profile.get("threshold_pace_seconds_per_km"),
        "css": athlete_profile.get("swim_threshold_pace_seconds_per_100m"),
    }

    if "planning_lthr" in inputs:
        slots = athlete_profile.get("lthr_by_sport")
        if slots is None and athlete_profile.get("lthr") is not None:
            # Keep the legacy fallback reason for sports with no override.
            slots = {sport: {"status": "legacy"} for sport in DISCIPLINES}
        build_zone_snapshot["lthr_by_sport"] = {**(slots or {}), **inputs["planning_lthr"]}
    if inputs.get("planning_ftp", {}).get("source") == "manual":
        build_zone_snapshot["zone_snapshot_sources"] = {"ftp": "manual.ftp"}

    daily_plan, weekly_summary = expand_weekly_to_daily_triathlon(
        weekly_tss_plan,
        phases,
        dist,
        start_week,
        mix_overrides=mix_overrides,
        available_day_indices=day_indices,
        goal_type=gt,
        load_state=str(constraint_summary.get("load_state", "balanced")),
        available_weekly_hours=float(available_hours or 0.0) or None,
        zone_snapshot=build_zone_snapshot,
    )
    for week_row, detail in zip(weekly_summary, constraint_details):
        week_row["capacity_tss"] = detail.get("capacity_tss")
        week_row["adjustment_note"] = detail.get("adjustment_note", "—")

    daily_plan, weekly_summary, event_overlay = apply_race_event_overlays(
        daily_plan,
        weekly_summary,
        plan_events,
        goal_type=gt,
        load_state=str(constraint_summary.get("load_state", "balanced")),
        # days_until до старта считает атлетский день: иначе тейпер и
        # гоночная неделя встают не на те даты (issue #601).
        as_of=date.fromisoformat(context["athlete_day"]),
    )
    weekly_tss_plan = [int(row.get("weekly_tss") or 0) for row in weekly_summary]

    protected_dates = set(event_overlay.get("protected_dates") or [])
    brick_allocation = prepare_weekly_brick_allocations(
        daily_plan,
        weekly_summary,
        goal_type=gt,
        protected_dates=protected_dates,
        load_state=str(constraint_summary.get("load_state", "balanced")),
    )
    daily_plan = list(brick_allocation.get("daily_plan") or daily_plan)

    session_templates = build_daily_session_templates(
        daily_plan,
        weekly_summary,
        goal_type=gt,
        distance=dist,
        load_state=str(constraint_summary.get("load_state", "balanced")),
        zone_snapshot=build_zone_snapshot,
        brick_day_indices=set(brick_allocation.get("brick_day_indices") or []),
    )
    event_by_date = {str(event.get("date")): event for event in plan_events}
    for template in session_templates:
        template_date = str(template.get("date") or "")
        if template_date in protected_dates:
            template["protected_by_event"] = True
        if template_date in event_by_date:
            event = event_by_date[template_date]
            for key in (
                "definition_snapshot",
                "parameter_snapshot",
                "materialized_steps",
                "target_provenance",
                "selection_evidence",
                "prescription_fingerprint",
                "legs",
                "transition_minutes",
            ):
                template.pop(key, None)
            template.update(
                {
                    "session_role": "race",
                    "session_focus": f"Старт {event['priority']} · {event.get('label') or ''}".rstrip(" ·"),
                    "sport": "off",
                    "sport_label": "старт",
                    "duration_minutes": 0,
                    "export_name": str(event.get("label") or f"Старт {event['priority']}"),
                    "is_race_event": True,
                    "race_event": dict(event),
                    "protected_by_event": True,
                    "kind": "event",
                    "template_key": f"race_event:{event['priority']}",
                    "materialization_status": "race_event",
                }
            )

    # The scheduler allocates a budget first, but supported steady-state bike
    # prescriptions may expose a lower, power-derived effective TSS. Project
    # that executable truth back before building the persisted plan; historical
    # checkpoints are never modified by this path.
    daily_plan = project_daily_plan_from_session_templates(daily_plan, session_templates)
    for week_index, week_row in enumerate(weekly_summary):
        week_days = daily_plan[week_index * 7 : week_index * 7 + 7]
        week_row["weekly_tss"] = int(round(sum(float(item[1] or 0.0) for item in week_days)))
        for sport in ("bike", "run", "swim"):
            week_row[sport] = round(
                sum(float((item[2] or {}).get(sport, 0.0) or 0.0) for item in week_days),
                1,
            )
    weekly_tss_plan = [int(row.get("weekly_tss") or 0) for row in weekly_summary]

    microcycle_changes = synchronize_microcycle_changes(
        event_overlay["microcycle_changes"],
        daily_plan,
        session_templates,
    )

    goal_plan = synchronize_goal_plan_events({
        "goal_type": gt,
        "distance": dist,
        "planning_mode": mode,
        "planning_intent": normalized_intent,
        "planning_focus": str(focus or "balanced_triathlon"),
        "event_date": goal_dt.isoformat() if goal_dt else "",
        "macrocycle_event_date": goal_dt.isoformat() if goal_dt else "",
        "events": plan_events,
        "weeks_to_race": weeks_to_race,
        "horizon_weeks": weeks_total,
        "start_week": start_week,
        "weekly_tss_plan": weekly_tss_plan,
        "base_weekly_tss_plan": base_weekly,
        "phases": phases,
        "daily_plan": daily_plan,
        "session_templates": session_templates,
        "catalog_version": CATALOG_VERSION,
        "selector_rule_version": SELECTOR_RULE_VERSION,
        "materializer_rule_version": MATERIALIZER_RULE_VERSION,
        "brick_allocation": {
            "status": brick_allocation.get("status"),
            "brick_day_indices": list(brick_allocation.get("brick_day_indices") or []),
            "reason": brick_allocation.get("reason"),
            "evidence": dict(brick_allocation.get("evidence") or {}),
        },
        "weekly_summary": weekly_summary,
        "overlay_rule_version": event_overlay["rule_version"],
        "event_overlays": event_overlay["overlays"],
        "microcycle_changes": microcycle_changes,
        "race_forecast_loads": list(event_overlay.get("race_forecast_loads") or []),
        "protected_dates": event_overlay["protected_dates"],
        "constraint_summary": constraint_summary,
        "demand_level": demand_level,
        "demand_multiplier": float(target_breakdown["demand"]["multiplier"]),
        "weekly_target_breakdown": target_breakdown,
        "planner_mix": mix_overrides,
        "planner_weights": None,
        "plan_revision": snapshot.revision_time,
        "near_term_edit_version": 0,
        "near_term_edit_rollback_target_checkpoint_id": None,
    })
    goal_plan, constraint_application = apply_constraints_to_goal_plan(goal_plan, inputs["constraints"])
    goal_plan["microcycle_changes"] = synchronize_microcycle_changes(
        list(goal_plan.get("microcycle_changes") or []),
        list(goal_plan.get("daily_plan") or []),
        list(goal_plan.get("session_templates") or []),
    )
    event_overlay = {
        **event_overlay,
        "microcycle_changes": list(goal_plan["microcycle_changes"]),
    }
    goal_plan = synchronize_goal_plan_events(goal_plan)
    existing_plan = restore_goal_plan_from_checkpoint(latest_checkpoint)
    if lifecycle:
        if lifecycle["action"] == "start_new":
            goal_plan["identity_namespace"] = lifecycle["target_cycle_id"]
        elif (existing_plan or {}).get("identity_namespace") is not None:
            goal_plan["identity_namespace"] = existing_plan["identity_namespace"]
        goal_plan = bound_prescriptions(goal_plan, lifecycle, existing_plan,
                                         date.fromisoformat(context["athlete_day"]))
        event_overlay = {**event_overlay, "microcycle_changes": goal_plan["microcycle_changes"],
                         "overlays": goal_plan["event_overlays"], "protected_dates": goal_plan["protected_dates"],
                         "race_forecast_loads": goal_plan["race_forecast_loads"]}
    donor = existing_plan if not lifecycle or lifecycle["action"] == "edit_current" else None
    goal_plan = ensure_session_identities(goal_plan, previous_goal_plan=donor)
    if lifecycle and "entry_inputs" in inputs:
        entry_context = {**context, "entry_inputs": inputs["entry_inputs"]}
        entry_assessment = entry_base(entry_context, params)
        execution = execution_partition(entry_context)
        goal_plan = constrain_entry_assignments(goal_plan, entry_assessment, execution, context=entry_context, zones=build_zone_snapshot)
        goal_plan = ensure_session_identities(goal_plan, previous_goal_plan=donor)
        goal_plan["microcycle_changes"] = synchronize_microcycle_changes(
            goal_plan.get("microcycle_changes", []), goal_plan["daily_plan"], goal_plan["session_templates"])
    # Issue #205: the product weekly table is a projection of the materialized
    # leaf sessions (parts → sessions → weekly), computed after constraints and
    # identity stamping so it reflects the final executable truth.
    if not lifecycle:
        goal_plan["weekly_summary"] = derive_weekly_sport_buckets_from_sessions(
            list(goal_plan.get("weekly_summary") or []),
            list(goal_plan.get("session_templates") or []),
        )
    if lifecycle and lifecycle["action"] == "edit_current":
        inherit_calendar(goal_plan, existing_plan or {})
        goal_plan = apply_session_replacements(goal_plan)
    goal_plan = normalize_build_loads(goal_plan, {**context, "parameters": params})
    goal_plan["science_audit"] = audit_training_plan(goal_plan, source="stored")
    goal_plan = with_checkpoint_provenance(
        goal_plan,
        source=checkpoint_source,
        parent_checkpoint_id=(latest_checkpoint_id or None) if not lifecycle or lifecycle["action"] == "edit_current" else None,
    )

    preview = _build_plan_preview(existing_plan, goal_plan)
    preview["base_checkpoint_id"] = latest_checkpoint_id


    forecast_days = goal_plan.get("daily_plan", [])
    forecast_start = start_week
    if lifecycle:
        forecast_start, forecast_days = _cycle_forecast_input(forecast_days, context["athlete_day"], lifecycle["end_date"])
    forecast = _forecast(
        banister,
        metrics,
        forecast_days,
        forecast_start,
        race_forecast_loads=goal_plan.get("race_forecast_loads"),
    )
    weeks = _weeks_payload(
        list(goal_plan.get("weekly_summary", []) or []),
        list(goal_plan.get("phases", []) or []),
    )
    effective_totals = effective_build_totals(goal_plan)
    total_tss, peak_tss = effective_totals["total_tss"], effective_totals["peak_tss"]
    forecast_input = forecast_build_input(goal_plan, context, metrics)
    forecast["input_fingerprint"] = fingerprint(forecast_input)

    response = {
        "plan_id": None,
        "base_checkpoint_id": latest_checkpoint_id,
        "planning_mode": mode,
        "confirmation_required": True,
        "preview": preview,
        "goal": {
            "goal_type": gt,
            "distance": dist,
            "event_date": goal_plan["event_date"],
            "events": goal_plan["events"],
            "weeks_to_race": weeks_to_race,
            "macrocycle_event_date": goal_plan.get("macrocycle_event_date", ""),
        },
        "event_overlay": event_overlay,
        "weekly_target": {
            **public_weekly_target_payload(target_breakdown),
        },
        "totals": {"peak_tss": peak_tss, "total_tss": total_tss},
        "constraint_application": constraint_application,
        "science_audit": goal_plan["science_audit"],
        "weeks": weeks,
        "forecast": forecast,
    }
    if lifecycle:
        response["lifecycle"] = lifecycle

    if lifecycle and lifecycle["action"] == "edit_current":
        if "allowed_sports_by_day" in (existing_plan or {}):
            goal_plan["allowed_sports_by_day"] = existing_plan["allowed_sports_by_day"]
    checkpoint = build_planning_checkpoint(goal_plan)
    checkpoint.update(effective_totals)
    final_plan = checkpoint["goal_plan_snapshot"]
    validate_calendar_dates(final_plan)
    final_plan["forecast_input"] = forecast_input
    if lifecycle and "entry_inputs" in inputs:
        final_plan["entry_evidence"] = inputs["entry_inputs"]
        final_plan["entry_load"] = response["entry_load"] = assess_entry_assignments(final_plan, entry_assessment, execution, context=entry_context)
        final_plan["entry_adjustments"] = goal_plan.get("entry_adjustments", [])
        response["entry_adjustments"] = goal_plan.get("entry_adjustments", [])
    if lifecycle:
        from models.planning_build_comparison import build_plan_comparison
        response["comparison"] = build_plan_comparison(
            latest_checkpoint, json.loads(canonical_json(checkpoint)), params, context,
        )
    assessment = assess_plan_build_readiness(final_plan, response, {**context, "parameters": params})
    final_plan["build_readiness"] = response["build_readiness"] = assessment
    return PreparedPlanBuild(
        snapshot=snapshot,
        checkpoint_json=canonical_json(checkpoint),
        response_json=canonical_json(response),
    )


def _build_plan_preview(
    before: Dict[str, Any] | None,
    after: Dict[str, Any],
) -> Dict[str, Any]:
    """Return a compact deterministic diff for explicit confirmation."""
    before_phases = list((before or {}).get("phases") or [])
    after_phases = list(after.get("phases") or [])
    before_weekly = [int(value or 0) for value in ((before or {}).get("weekly_tss_plan") or [])]
    after_weekly = [int(value or 0) for value in (after.get("weekly_tss_plan") or [])]
    return {
        "events_before": [dict(event) for event in ((before or {}).get("events") or [])],
        "events_after": [dict(event) for event in (after.get("events") or [])],
        "phases_before": before_phases,
        "phases_after": after_phases,
        "weekly_tss_before": before_weekly,
        "weekly_tss_after": after_weekly,
        "total_tss_before": effective_build_totals(before)["total_tss"] if before and before.get("daily_plan") else sum(before_weekly),
        "total_tss_after": effective_build_totals(after)["total_tss"],
        "weekly_tss_delta": effective_build_totals(after)["total_tss"] - (effective_build_totals(before)["total_tss"] if before and before.get("daily_plan") else sum(before_weekly)),
        "microcycle_changes": [dict(row) for row in (after.get("microcycle_changes") or [])],
    }


def _weeks_payload(weekly_summary: List[Dict[str, Any]], phases: List[str]) -> List[Dict[str, Any]]:
    out: List[Dict[str, Any]] = []
    for i, w in enumerate(weekly_summary):
        ws = w.get("week_start")
        out.append(
            {
                "index": i,
                "week_start": ws.isoformat() if hasattr(ws, "isoformat") else str(ws),
                "phase": str(w.get("phase") or (phases[i] if i < len(phases) else "")),
                "weekly_tss": int(float(w.get("weekly_tss") or 0)),
                "capacity_tss": int(float(w.get("capacity_tss") or 0)) if w.get("capacity_tss") is not None else None,
                "bike": round(float(w.get("bike") or 0), 0),
                "run": round(float(w.get("run") or 0), 0),
                "swim": round(float(w.get("swim") or 0), 0),
                # Issue #205 M6: explicit race-effort forecast for the week —
                # shown separately, never folded into weekly_tss or buckets.
                "race_forecast_tss": (
                    round(float(w.get("race_forecast_tss")), 1)
                    if w.get("race_forecast_tss") is not None
                    else None
                ),
                "adjustment_note": str(w.get("adjustment_note") or "—"),
            }
        )
    return out


_TSB_TONE_TO_FORECAST_MESSAGE = {
    "success": "🟢 Отличный прогноз — выход в пиковую форму.",
    "neutral": "🟡 Хорошая нагрузка для поддержания формы.",
    "warning": "🟠 Возможно накопление усталости — следите за восстановлением.",
    "danger": "🔴 Высокий риск переутомления — снизьте нагрузку.",
}


def _cycle_forecast_input(daily_plan: list, athlete_day: str, end_date: str) -> tuple[date, list]:
    start, end = date.fromisoformat(athlete_day), date.fromisoformat(end_date)
    by_day = {row[0].date(): row for row in daily_plan if row[0].date() >= start}
    days = [by_day.get(day, (datetime.combine(day, datetime.min.time()), 0.0, {}))
            for day in (start + timedelta(days=i) for i in range((end - start).days + 1))]
    return start, days


def _forecast(
    banister,
    metrics,
    daily_plan,
    start_week: date,
    race_forecast_loads=None,
    required_dates: set[str] | None = None,
) -> Dict[str, Any]:
    daily_seq = flatten_daily_total(daily_plan)  # list[(datetime, total)]
    # Issue #205 M6: the load model anticipates the race effort. The forecast
    # TSS joins the simulation input only — the plan's daily totals, sessions,
    # and delivery stay untouched (the race day remains protected and empty).
    race_by_date: Dict[str, float] = {}
    for row in list(race_forecast_loads or []):
        day = str(row.get("date") or "")[:10]
        if day:
            race_by_date[day] = race_by_date.get(day, 0.0) + float(row.get("tss") or 0.0)
    if race_by_date:
        daily_seq = [
            (
                dt,
                float(total or 0.0)
                + race_by_date.get(
                    (dt.date() if hasattr(dt, "date") else dt).isoformat(), 0.0
                ),
            )
            for dt, total in daily_seq
        ]
    start_dt = datetime.combine(start_week, datetime.min.time())
    dates, ctl, atl, tsb = banister.simulate_variable_load(metrics, daily_seq, start_date=start_dt)

    points: List[Dict[str, Any]] = []
    required_dates = required_dates or set()
    n = len(dates)
    for i in range(n):
        point_date = (dates[i].date() if hasattr(dates[i], "date") else dates[i]).isoformat()
        # Weekly sampling, caller-requested target dates, and the final point.
        if i % 7 == 0 or i == n - 1 or point_date in required_dates:
            points.append(
                {
                    "date": point_date,
                    "ctl": round(float(ctl[i]), 1),
                    "atl": round(float(atl[i]), 1),
                    "tsb": round(float(tsb[i]), 1),
                }
            )

    final_tsb = round(float(tsb[-1]), 1) if tsb else 0.0
    message = _TSB_TONE_TO_FORECAST_MESSAGE[tsb_zone(final_tsb)["tone"]]

    return {"points": points, "final_tsb": final_tsb, "message": message}


# ---------------------------------------------------------------------------
# Active plan access (restored from the latest persisted checkpoint)
# ---------------------------------------------------------------------------
def get_active_plan(db: Database) -> Optional[Dict[str, Any]]:
    context, checkpoint = current_plan_snapshot(db)
    plan = restore_goal_plan_from_checkpoint(checkpoint) if actionable(context) else None
    return ensure_session_identities(plan) if plan else None


def _recovery_replan_session_ids_from_history(
    db: Database,
    latest: Dict[str, Any],
) -> set[str]:
    """Resolve recovery lineage at leaf granularity from checkpoint ancestry."""
    recovery_session_ids: set[str] = set()
    visited: set[int] = set()
    checkpoint: Dict[str, Any] | None = latest

    while checkpoint:
        try:
            checkpoint_id = int(checkpoint.get("id"))
        except (TypeError, ValueError):
            break
        if checkpoint_id in visited:
            raise ValueError("planning checkpoint ancestry contains a cycle")
        visited.add(checkpoint_id)

        plan = restore_goal_plan_from_checkpoint(checkpoint) or {}
        source = str(
            checkpoint.get("checkpoint_source")
            or plan.get("checkpoint_source")
            or ""
        ).strip()
        near_term_edit = (
            plan.get("constraint_summary", {}) or {}
        ).get("near_term_edit", {}) or {}
        if source == "recovery_replan":
            edited_dates = {
                str(value)[:10]
                for value in list(near_term_edit.get("edited_dates") or [])
                if str(value)[:10]
            }
            for template in list(plan.get("session_templates") or []):
                day = str(template.get("date") or "")[:10]
                if day not in edited_dates:
                    continue
                sessions = list(template.get("sessions") or [])
                candidates = sessions or [template]
                for session in candidates:
                    if not isinstance(session, dict):
                        continue
                    session_id = str(session.get("session_id") or "").strip()
                    if (
                        session_id
                        and str(session.get("template_key") or "").startswith("manual:")
                        and planned_session_requires_repair(session)
                    ):
                        recovery_session_ids.add(session_id)

        parent_id = plan.get("checkpoint_parent_id")
        if parent_id is None:
            parent_id = checkpoint.get("checkpoint_parent_id")
        try:
            parent_id = int(parent_id) if parent_id is not None else None
        except (TypeError, ValueError):
            raise ValueError("planning checkpoint ancestry has an invalid parent id")
        checkpoint = db.get_planning_checkpoint(parent_id) if parent_id is not None and _same_cycle_checkpoint(db, latest["id"], parent_id) else None

    return recovery_session_ids


@backup_boundary("planning_mutation")
def repair_active_plan_materialization(
    db: Database,
    *,
    persist: bool = False,
    cycle_context: dict | None = None,
) -> Dict[str, Any]:
    """Preview or append one checkpoint that repairs non-executable modern leaves."""
    write_context, latest = _write_snapshot(db, expected=cycle_context)
    if not latest:
        raise ValueError("no active plan")
    base_checkpoint_id = int(latest["id"])
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    if not goal_plan:
        raise ValueError("active plan cannot be restored")

    recovery_session_ids = _recovery_replan_session_ids_from_history(db, latest)
    repaired, changed_dates = rematerialize_non_executable_sessions(
        goal_plan,
        recovery_session_ids=recovery_session_ids,
    )
    if not changed_dates:
        return {
            "plan_id": None,
            "base_checkpoint_id": base_checkpoint_id,
            "changed_dates": [],
            "confirmation_required": False,
        }

    repaired = with_checkpoint_provenance(
        repaired,
        source="materialization_repair",
        parent_checkpoint_id=base_checkpoint_id,
    )
    saved = None
    if persist:
        saved = db.save_planning_checkpoint(build_planning_checkpoint(repaired), cycle_context=write_context)
    return {
        "plan_id": str(saved["id"]) if saved else None,
        "base_checkpoint_id": base_checkpoint_id,
        "changed_dates": changed_dates,
        "confirmation_required": not persist,
    }


def _infer_sport(parts: Any, template: Dict[str, Any] | None) -> str:
    sport = str((template or {}).get("sport") or "").strip()
    if sport and sport != "—":
        return sport
    parts = parts or {}
    if parts:
        return max(parts, key=lambda k: float(parts.get(k) or 0.0), default="bike")
    return "bike"


def _steps_payload(session: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "name": step.get("name"),
            "intensity": step.get("intensity"),
            "segment_kind": step.get("segment_kind"),
            "duration_seconds": step.get("duration_seconds"),
            "target": step.get("target"),
        }
        for step in list(session.get("materialized_steps") or [])
    ]


def _legs_payload(session: Dict[str, Any]) -> List[Dict[str, Any]]:
    return [
        {
            "leg_index": leg.get("leg_index"),
            "leg_id": leg.get("leg_id"),
            "sport": leg.get("sport"),
            "template_name": leg.get("template_name"),
            "duration_minutes": leg.get("duration_minutes"),
            "target_tss": leg.get("target_tss"),
            "target_provenance": leg.get("target_provenance"),
            "steps": _steps_payload(dict(leg or {})),
        }
        for leg in list(session.get("legs") or [])
    ]


def _leaf_plan_payload(
    session: Dict[str, Any],
    *,
    phase: str,
) -> Dict[str, Any]:
    return {
        "session_id": session.get("session_id"),
        "replaces_session_id": session.get("replaces_session_id"),
        "sport": session.get("sport"),
        "sport_label": session.get("sport_label"),
        "role": str(session.get("session_role") or ""),
        "tss": float(session.get("total_tss") or 0.0),
        "duration_minutes": int(session.get("duration_minutes") or 0),
        "name": str(
            session.get("export_name")
            or session.get("template_name")
            or session.get("session_focus")
            or "Сессия"
        ),
        "phase": phase,
        "kind": str(session.get("kind") or "single"),
        "catalog_version": session.get("catalog_version"),
        "template_key": session.get("template_key"),
        "template_version": session.get("template_version"),
        "template_name": session.get("template_name"),
        "stimulus": session.get("stimulus"),
        "fatigue_cost": list(session.get("fatigue_cost") or []),
        "expected_recovery_hours": session.get("expected_recovery_hours"),
        "materialization_status": session.get("materialization_status"),
        "target_provenance": session.get("target_provenance"),
        "selection_evidence": session.get("selection_evidence"),
        "executable": not planned_session_requires_repair(session),
        "steps": _steps_payload(session),
        "legs": _legs_payload(session),
    }


def plan_days(goal_plan: Dict[str, Any]) -> List[Dict[str, Any]]:
    """Flat list of plan sessions for the export day-picker."""
    daily_plan = list(goal_plan.get("daily_plan", []) or [])
    templates = list(goal_plan.get("session_templates", []) or [])
    out: List[Dict[str, Any]] = []
    for i, item in enumerate(daily_plan):
        if not isinstance(item, (list, tuple)) or len(item) < 3:
            continue
        dt, total, parts = item
        tpl = templates[i] if i < len(templates) else {}
        total_tss = int(round(float(total or 0)))
        if total_tss <= 0:
            continue  # skip rest days in the export picker
        phase = str((tpl or {}).get("phase") or "")
        leaf_sessions = [
            dict(session or {})
            for session in list((tpl or {}).get("sessions") or [])
        ]
        if not leaf_sessions:
            leaf_sessions = [dict(tpl or {})]
        out.append(
            {
                "index": i,
                "session_id": (tpl or {}).get("session_id"),
                "replaces_session_id": (tpl or {}).get("replaces_session_id"),
                "date": (dt.date() if hasattr(dt, "date") else dt).isoformat(),
                "sport": _infer_sport(parts, tpl),
                "sport_label": str((tpl or {}).get("sport_label") or _infer_sport(parts, tpl)),
                "tss": total_tss,
                "name": str((tpl or {}).get("export_name") or (tpl or {}).get("session_focus") or "Сессия"),
                "phase": phase,
                "kind": str((tpl or {}).get("kind") or "single"),
                "catalog_version": (tpl or {}).get("catalog_version"),
                "template_key": (tpl or {}).get("template_key"),
                "template_version": (tpl or {}).get("template_version"),
                "template_name": (tpl or {}).get("template_name"),
                "stimulus": (tpl or {}).get("stimulus"),
                "fatigue_cost": list((tpl or {}).get("fatigue_cost") or []),
                "expected_recovery_hours": (tpl or {}).get("expected_recovery_hours"),
                "materialization_status": (tpl or {}).get("materialization_status"),
                "target_provenance": (tpl or {}).get("target_provenance"),
                "selection_evidence": (tpl or {}).get("selection_evidence"),
                "executable": not any(
                    planned_session_requires_repair(session)
                    for session in leaf_sessions
                ),
                "steps": _steps_payload(dict(tpl or {})),
                "legs": _legs_payload(dict(tpl or {})),
                "sessions": [
                    _leaf_plan_payload(session, phase=phase)
                    for session in leaf_sessions
                ],
            }
        )
    return out


_WEEK_BY_WEEK_MAX_WEEKS = 16
# The fact window must cover every displayed past week; otherwise a bounded
# reader would turn valid older evidence into fabricated missed sessions.
_WEEK_BY_WEEK_RECONCILIATION_WEEKS = _WEEK_BY_WEEK_MAX_WEEKS


def _week_by_week_number(value: Any) -> float:
    try:
        return round(float(value or 0.0), 1)
    except (TypeError, ValueError):
        return 0.0


def _week_by_week_status(
    match: Dict[str, Any] | None,
    *,
    planned_date: date,
    today: date,
) -> str:
    """Translate existing matching evidence into a reader state, without matching."""
    if planned_date > today:
        return "planned"
    match_status = str((match or {}).get("match_status") or "unmatched")
    if match_status == "ambiguous":
        return "ambiguous"
    if match_status == "matched":
        adherence = str((match or {}).get("adherence") or "unknown")
        return adherence if adherence in {"exact", "substituted", "major_deviation", "unknown"} else "unknown"
    # A calendar day is not over until its local date has passed (#268).
    return "in_progress" if planned_date == today else "missed"


def _week_by_week_window(
    rows: List[tuple[Dict[str, Any], date]],
    *,
    today: date,
) -> List[tuple[Dict[str, Any], date]]:
    """Keep the current week and a bounded surrounding plan window."""
    current_index = next(
        (index for index, (_row, start) in enumerate(rows) if start <= today <= start + timedelta(days=6)),
        None,
    )
    if current_index is None:
        current_index = next((index for index, (_row, start) in enumerate(rows) if start > today), len(rows) - 1)
    start_index = max(0, current_index - 4)
    end_index = min(len(rows), start_index + _WEEK_BY_WEEK_MAX_WEEKS)
    start_index = max(0, end_index - _WEEK_BY_WEEK_MAX_WEEKS)
    return rows[start_index:end_index]


def week_by_week_plan(db: Database) -> Dict[str, Any]:
    """Build one bounded plan/fact reader DTO from saved canonical projections."""
    context, checkpoint = current_plan_snapshot(db)
    goal_plan = restore_goal_plan_from_checkpoint(checkpoint)
    if not goal_plan:
        return {"has_plan": False, "state": "no_plan", "weeks": [], "chart": []}
    if not list(goal_plan.get("daily_plan") or []):
        return {
            "has_plan": True,
            "state": "data_gap",
            "reason": "В checkpoint нет дневного плана для сопоставления недель и сессий.",
            "weeks": [],
            "chart": [],
        }

    today = date.fromisoformat(context["athlete_day"])
    weekly_rows: List[tuple[Dict[str, Any], date]] = []
    for raw_week in list(goal_plan.get("weekly_summary") or []):
        if not isinstance(raw_week, dict):
            continue
        week_start = _overview_date(raw_week.get("week_start"))
        if week_start is not None:
            weekly_rows.append((dict(raw_week), week_start))
    weekly_rows.sort(key=lambda item: item[1])
    if not weekly_rows:
        return {
            "has_plan": True,
            "state": "data_gap",
            "reason": "В checkpoint нет дат недель активного плана.",
            "weeks": [],
            "chart": [],
        }
    selected_weeks = _week_by_week_window(weekly_rows, today=today)
    ordinal_by_week_start = {
        week_start.isoformat(): index + 1
        for index, (_week, week_start) in enumerate(weekly_rows)
    }

    # These two sources already own leaf materialization/exportability and
    # match semantics.  The reader joins their immutable output once here.
    exported_days = {int(item["index"]): item for item in plan_days(goal_plan)}
    authored_calendar = {}
    reconciliation_options = {}
    assignments_by_date: Dict[str, List[Dict[str, Any]]] = {}
    if goal_plan.get("swim_calendar"):
        from models.swim_calendar import calendar_assignments
        from services.swim_calendar import read_calendar

        try:
            assignments = read_calendar(db, checkpoint_id=checkpoint["id"], include_current_protection=True)["assignments"]
            reconciliation_options["authored_assignments"] = calendar_assignments(goal_plan)
            authored_calendar = {"authored_swim": {"state": "available", "assignments": assignments}}
            for assignment in assignments:
                assignments_by_date.setdefault(assignment["date"], []).append(assignment)
        except PlanningBuildPreviewError:
            authored_calendar = {"authored_swim": {"state": "unavailable", "assignments": []}}
    reconciliation = reconciliation_at(
        db,
        weeks=_WEEK_BY_WEEK_RECONCILIATION_WEEKS,
        as_of=today,
        include_provider=False, checkpoint=checkpoint,
        **reconciliation_options,
    )
    authored_facts = reconciliation.get("authored_swim_facts") or {}
    matches = {
        str(row.get("session_id")): dict(row)
        for row in list(reconciliation.get("rows") or [])
        if isinstance(row, dict) and row.get("session_id")
    }
    unplanned_by_date: Dict[str, List[Dict[str, Any]]] = {}
    for raw_activity in list(reconciliation.get("unplanned_activities") or []):
        if not isinstance(raw_activity, dict):
            continue
        activity_date = _overview_date(raw_activity.get("date"))
        if activity_date is not None:
            unplanned_by_date.setdefault(activity_date.isoformat(), []).append(dict(raw_activity))

    daily_rows: Dict[str, tuple[int, Any]] = {}
    for index, item in enumerate(list(goal_plan.get("daily_plan") or [])):
        if not isinstance(item, (tuple, list)) or len(item) < 2:
            continue
        planned_date = _overview_date(item[0])
        if planned_date is not None:
            daily_rows[planned_date.isoformat()] = (index, item)

    events_by_date: Dict[str, List[Dict[str, Any]]] = {}
    for event in _overview_event_rows(goal_plan):
        events_by_date.setdefault(event["date"], []).append(event)

    weeks: List[Dict[str, Any]] = []
    chart_rows: List[Dict[str, Any]] = []
    for week, week_start in selected_weeks:
        week_end = week_start + timedelta(days=6)
        week_state = "past" if week_end < today else "future" if week_start > today else "current"
        if context["state"] == "period_ended":
            week_state = "past"
        elif context["state"] == "scheduled":
            week_state = "future"
        days: List[Dict[str, Any]] = []
        comparable_actual_tss = 0.0
        for offset in range(7):
            day_date = week_start + timedelta(days=offset)
            iso_date = day_date.isoformat()
            entry = daily_rows.get(iso_date)
            parent_day = exported_days.get(entry[0]) if entry else None
            target_tss = _week_by_week_number(parent_day.get("tss") if parent_day else (entry[1][1] if entry else 0))
            unplanned = unplanned_by_date.get(iso_date, [])
            unplanned_tss = round(sum(_week_by_week_number(item.get("tss")) for item in unplanned), 1)
            sessions: List[Dict[str, Any]] = []
            actual_tss = 0.0
            if parent_day:
                for raw_session in list(parent_day.get("sessions") or []):
                    session = dict(raw_session)
                    match = matches.get(str(session.get("session_id") or ""))
                    session_actual = _week_by_week_number((match or {}).get("actual_total_tss"))
                    if match and str(match.get("match_status") or "") == "matched":
                        actual_tss += session_actual
                    sessions.append(
                        {
                            **session,
                            "adherence_status": _week_by_week_status(match, planned_date=day_date, today=today),
                            "actual_tss": session_actual if match and str(match.get("match_status")) == "matched" else None,
                            "actual_duration_minutes": _week_by_week_number((match or {}).get("actual_duration_minutes")) if match and str(match.get("match_status")) == "matched" else None,
                            "actual_activity_ids": list((match or {}).get("actual_activity_ids") or []),
                        }
                    )
            if day_date <= today:
                comparable_actual_tss += round(actual_tss, 1)
            authored = assignments_by_date.get(iso_date, [])
            known_actual_load = any(session["actual_tss"] is not None for session in sessions)
            has_authored_fact = False
            for assignment in authored:
                fact = authored_facts.get(assignment["assignment_id"])
                if fact is not None:
                    assignment["fact"] = fact
                    has_authored_fact = True
                    known_actual_load |= fact["tss"] is not None
                    actual_tss += fact["tss"] or 0
            day_state = "past" if day_date < today else "future" if day_date > today else "current"
            if context["state"] == "period_ended":
                day_state = "past"
            elif context["state"] == "scheduled":
                day_state = "future"
            plan_state = "planned" if target_tss > 0 or authored else "unplanned" if unplanned_tss > 0 else "rest"
            days.append(
                {
                    "index": entry[0] if entry else None,
                    "date": iso_date,
                    "state": day_state,
                    "plan_state": plan_state,
                    "target_tss": target_tss,
                    "actual_tss": round(actual_tss, 1) if day_date <= today and (
                        known_actual_load or not has_authored_fact
                    ) else None,
                    "unplanned_tss": unplanned_tss,
                    "unplanned_activities": unplanned,
                    "sessions": sessions,
                    "events": events_by_date.get(iso_date, []),
                }
            )

        target_tss = _week_by_week_number(week.get("weekly_tss"))
        actual_tss = round(sum(float(day["actual_tss"] or 0.0) for day in days), 1) if week_state != "future" else None
        unplanned_tss = round(sum(float(day["unplanned_tss"] or 0.0) for day in days), 1)
        statuses = [
            str(session["adherence_status"])
            for day in days
            for session in list(day["sessions"])
        ]
        completion_percent = (
            round((comparable_actual_tss / target_tss) * 100, 1)
            if week_state != "future" and target_tss > 0
            else None
        )
        week_events = [event for day in days for event in list(day["events"])]
        week_out = {
            "number": ordinal_by_week_start[week_start.isoformat()],
            "week_start": week_start.isoformat(),
            "week_end": week_end.isoformat(),
            "state": week_state,
            "is_current": week_state == "current",
            "phase": str(week.get("phase") or "Не указана"),
            "target_tss": target_tss,
            "actual_tss": actual_tss,
            "unplanned_tss": unplanned_tss,
            "completion_percent": completion_percent,
            "remaining_tss": round(max(0.0, target_tss - comparable_actual_tss), 1) if week_state == "current" else None,
            "adherence": {
                "exact": statuses.count("exact"),
                "substituted": statuses.count("substituted"),
                "major_deviation": statuses.count("major_deviation"),
                "ambiguous": statuses.count("ambiguous"),
                "missed": statuses.count("missed"),
                "in_progress": statuses.count("in_progress"),
            },
            "focus": [
                {
                    "sport": session.get("sport_label") or session.get("sport") or "—",
                    "role": session.get("role") or "",
                    "tss": session.get("tss") or 0,
                    "name": session.get("name") or "Сессия",
                }
                for day in days
                for session in list(day["sessions"])
                if str(session.get("role") or "") in {"quality", "long", "race"}
            ][:3],
            "events": week_events,
            "days": days,
        }
        weeks.append(week_out)
        chart_rows.append(
            {
                "number": week_out["number"],
                "week_start": week_out["week_start"],
                "phase": week_out["phase"],
                "state": week_state,
                "is_current": week_state == "current",
                "target_tss": target_tss,
                "actual_tss": actual_tss,
                "events": week_events,
            }
        )

    chart_maximum = max(
        (
            max(float(row["target_tss"] or 0.0), float(row["actual_tss"] or 0.0))
            for row in chart_rows
        ),
        default=0.0,
    )
    for row in chart_rows:
        row["target_percent"] = round((float(row["target_tss"]) / chart_maximum) * 100, 1) if chart_maximum else 0.0
        row["actual_percent"] = round((float(row["actual_tss"] or 0.0) / chart_maximum) * 100, 1) if row["actual_tss"] is not None and chart_maximum else None
    return {
        "has_plan": True,
        "state": "available",
        "as_of": today.isoformat(),
        "window": {"returned_weeks": len(weeks), "total_weeks": len(weekly_rows), "max_weeks": _WEEK_BY_WEEK_MAX_WEEKS},
        "chart": {"metric": "tss", "maximum_tss": chart_maximum, "weeks": chart_rows},
        "weeks": weeks,
        "data_quality": dict(reconciliation.get("data_quality") or {}),
        **authored_calendar,
    }


# ---------------------------------------------------------------------------
# Export (ICS calendar + single-workout TCX / FIT-CSV)
# ---------------------------------------------------------------------------
def export_ics(goal_plan: Dict[str, Any]) -> str:
    return create_ics_from_daily(
        list(goal_plan.get("daily_plan", []) or []),
        title_prefix=f"{goal_plan.get('goal_type', '')} {goal_plan.get('distance', '')}".strip(),
        session_templates=list(goal_plan.get("session_templates", []) or []),
    )


def export_workout(
    goal_plan: Dict[str, Any],
    index: int,
    fmt: str,
    leg: int | None = None,
    session_id: str | None = None,
) -> Dict[str, str]:
    """Return {filename, mimetype, content} for a single planned session."""
    daily_plan = list(goal_plan.get("daily_plan", []) or [])
    templates = list(goal_plan.get("session_templates", []) or [])
    if index < 0 or index >= len(daily_plan):
        raise ValueError("day index out of range")

    dt, total, parts = daily_plan[index]
    tpl = templates[index] if index < len(templates) else {}
    sessions = [
        dict(session or {})
        for session in list((tpl or {}).get("sessions") or [])
    ]
    selected = dict(tpl or {})
    selected_position = 0
    if sessions:
        if session_id:
            selected_position = next(
                (
                    position
                    for position, session in enumerate(sessions)
                    if str(session.get("session_id") or "") == str(session_id)
                ),
                -1,
            )
            if selected_position < 0:
                raise ValueError(f"day has no session_id={session_id}")
            selected = sessions[selected_position]
        else:
            selected = sessions[0]
    elif session_id and str(selected.get("session_id") or "") != str(session_id):
        raise ValueError(f"day has no session_id={session_id}")

    kind = str(selected.get("kind") or "single")
    suffix = ""
    if kind == "composite":
        if leg not in {1, 2}:
            raise ValueError("composite session requires leg=1 or leg=2")
        require_executable_planned_session(selected)
        resolved_leg = next(
            (
                item
                for item in list(selected.get("legs") or [])
                if int(item.get("leg_index") or 0) == leg
            ),
            None,
        )
        if not resolved_leg:
            raise ValueError(f"composite session has no leg={leg}")
        sport = str(resolved_leg.get("sport") or "")
        steps = list(resolved_leg.get("materialized_steps") or [])
        suffix = f"_leg{leg}_{sport}"
    else:
        if leg is not None:
            raise ValueError("leg is only valid for composite sessions")
        sport = str(selected.get("sport") or "").strip() or _infer_sport(parts, tpl)
        steps = list(selected.get("materialized_steps") or [])
        if not steps:
            require_executable_planned_session(selected)
            steps = build_steps_for_sport(
                float(
                    selected.get("total_tss")
                    if selected.get("total_tss") is not None
                    else total or 0
                ),
                sport,
                session_role=str(selected.get("session_role", "easy")),
                phase=selected.get("phase") or (tpl or {}).get("phase"),
            )
        if session_id and len(sessions) > 1:
            suffix = f"_session{selected_position + 1}_{sport}"
    name = str(
        selected.get("export_name")
        or selected.get("template_name")
        or (tpl or {}).get("export_name")
        or f"{goal_plan.get('goal_type','')} — {dt.strftime('%Y-%m-%d')}"
    )
    stamp = dt.strftime("%Y%m%d")

    if fmt == "fit_csv":
        return {
            "filename": f"workout_{stamp}{suffix}.csv",
            "mimetype": "text/csv",
            "content": generate_fit_csv(name, sport, steps, created=dt),
        }
    if fmt == "tcx_activity":
        content = generate_tcx_activity(
            name, sport, steps, start_time=datetime.combine(dt.date(), datetime.min.time())
        )
        return {
            "filename": f"activity_{stamp}{suffix}.tcx",
            "mimetype": "application/vnd.garmin.tcx+xml",
            "content": content,
        }
    # default: structured TCX workout
    return {
        "filename": f"workout_{stamp}{suffix}.tcx",
        "mimetype": "application/vnd.garmin.tcx+xml",
        "content": generate_tcx_workout(name, sport, steps, created=dt),
    }


# ---------------------------------------------------------------------------
# Adjust mode (execution feedback → rebuilt plan)
# ---------------------------------------------------------------------------
def reconciliation(db: Database, weeks: int = 1) -> Dict[str, Any]:
    return reconciliation_at(db, weeks=weeks)


def _rebalance_protected_dates(
    db: Database,
    goal_plan: Dict[str, Any],
    *,
    as_of: date,
) -> set[str]:
    protected = {str(value)[:10] for value in goal_plan.get("protected_dates", []) or []}
    constraints = db.get_coach_constraints(
        start_date=(as_of + timedelta(days=1)).isoformat(),
        end_date=(as_of + timedelta(days=7)).isoformat(),
        active_only=True,
        limit=100,
    )
    # #473: a per-sport constraint (``sport`` set) cancels one leg, not the whole
    # day — only whole-day constraints remove the date from rebalance, so load
    # can still be redistributed into the surviving legs of that day.
    protected.update(
        str(item.get("date") or "")[:10]
        for item in constraints
        if not item.get("sport")
    )
    near_term = dict((goal_plan.get("constraint_summary") or {}).get("near_term_edit") or {})
    edited_dates = {str(value)[:10] for value in near_term.get("edited_dates", []) or []}
    protected.update(edited_dates)
    if near_term.get("is_active") and not edited_dates:
        legacy_horizon = max(0, int(near_term.get("horizon_days") or 0))
        for item in list(goal_plan.get("daily_plan") or [])[:legacy_horizon]:
            if isinstance(item, (list, tuple)) and item:
                item_date = item[0].date() if hasattr(item[0], "date") else item[0]
                protected.add(str(item_date)[:10])
    return {value for value in protected if value}


def preview_weekly_rebalance(
    db: Database,
    *,
    weeks: int = 1,
    as_of: date | str | None = None,
    include_provider: bool = True,
) -> Dict[str, Any]:
    write_context, latest = _write_snapshot(db, allow_inactive=True)
    if write_context["state"] not in {"scheduled", "in_progress"}:
        return {"has_plan": bool(latest), "reconciliation": {"has_plan": bool(latest)},
                "preview": {"status": "no_change", "reason": "no_eligible_future_sessions", "changes": []}}
    reconciliation_payload = reconciliation_at(
        db,
        weeks=weeks,
        as_of=as_of,
        include_provider=include_provider,
        checkpoint=latest,
    )
    if not reconciliation_payload.get("has_plan"):
        return {"has_plan": False, "reconciliation": reconciliation_payload, "preview": None}
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    assert goal_plan is not None
    resolved_as_of = _parse_as_of(as_of)
    preview = build_weekly_rebalance_preview(
        goal_plan,
        reconciliation_payload,
        as_of=resolved_as_of,
        protected_dates=_rebalance_protected_dates(db, goal_plan, as_of=resolved_as_of),
    )
    return {"has_plan": True, "reconciliation": reconciliation_payload, "preview": _bind_cycle_fingerprint(preview, write_context)}


@backup_boundary("planning_mutation")
def confirm_weekly_rebalance(
    db: Database,
    *,
    base_checkpoint_id: int,
    preview_fingerprint: str,
    weeks: int = 1,
    as_of: date | str | None = None,
    include_provider: bool = True,
) -> Dict[str, Any]:
    write_context, latest = _write_snapshot(db, base=base_checkpoint_id)
    latest_id = int(latest.get("id")) if latest and latest.get("id") is not None else 0
    if latest_id != int(base_checkpoint_id):
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id or 'none'} no longer matches preview base #{base_checkpoint_id}"
        )
    current = preview_weekly_rebalance(
        db,
        weeks=weeks,
        as_of=as_of,
        include_provider=include_provider,
    )
    preview = dict(current.get("preview") or {})
    if preview.get("preview_fingerprint") != str(preview_fingerprint):
        raise StalePlanningCheckpointError("reconciliation evidence changed; request a fresh preview")
    if preview.get("status") != "proposal":
        raise ValueError("weekly rebalance preview has no applicable changes")
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    assert goal_plan is not None
    updated = apply_weekly_rebalance_preview(goal_plan, preview)
    updated = with_checkpoint_provenance(
        updated,
        source="weekly_rebalance",
        parent_checkpoint_id=latest_id,
    )
    saved = db.save_planning_checkpoint(build_planning_checkpoint(updated), cycle_context=write_context)
    return {
        "plan_id": str(saved.get("id")),
        "applied_checkpoint_id": int(saved.get("id")),
        "base_checkpoint_id": latest_id,
        "checkpoint_source": "weekly_rebalance",
        "preview": preview,
    }


def preview_bike_tss_rebalance(
    db: Database,
    *,
    as_of: date | str | None = None,
) -> Dict[str, Any]:
    """Preview future-only bike volume corrections without saving a checkpoint."""
    write_context, latest = _write_snapshot(db)
    if not latest:
        return {"has_plan": False, "preview": None}
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    if goal_plan is None:
        return {"has_plan": False, "preview": None}
    resolved_as_of = _parse_as_of(as_of)
    preview = build_bike_tss_rebalance_preview(
        goal_plan,
        as_of=resolved_as_of,
        base_checkpoint_id=int(latest.get("id") or 0),
    )
    return {"has_plan": True, "preview": _bind_cycle_fingerprint(preview, write_context)}


@backup_boundary("planning_mutation")
def confirm_bike_tss_rebalance(
    db: Database,
    *,
    base_checkpoint_id: int,
    preview_fingerprint: str,
    as_of: date | str | None = None,
) -> Dict[str, Any]:
    """Apply a previously previewed future-only bike correction."""
    write_context, latest = _write_snapshot(db, base=base_checkpoint_id)
    latest_id = int(latest.get("id")) if latest and latest.get("id") is not None else 0
    if latest_id != int(base_checkpoint_id):
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id or 'none'} no longer matches preview base #{base_checkpoint_id}"
        )
    current = preview_bike_tss_rebalance(db, as_of=as_of)
    preview = dict(current.get("preview") or {})
    if preview.get("preview_fingerprint") != str(preview_fingerprint):
        raise StalePlanningCheckpointError("active plan changed; request a fresh bike TSS preview")
    if preview.get("status") != "proposal":
        raise ValueError("bike TSS preview has no applicable changes")
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    assert goal_plan is not None
    updated = apply_bike_tss_rebalance_preview(goal_plan, preview)
    updated = with_checkpoint_provenance(
        updated,
        source="bike_tss_rebalance",
        parent_checkpoint_id=latest_id,
    )
    saved = db.save_planning_checkpoint(build_planning_checkpoint(updated), cycle_context=write_context)
    return {
        "plan_id": str(saved.get("id")),
        "applied_checkpoint_id": int(saved.get("id")),
        "base_checkpoint_id": latest_id,
        "checkpoint_source": "bike_tss_rebalance",
        "preview": preview,
    }


def _match_owner_session_id(match: Mapping[str, Any]) -> str:
    session_id = str(match.get("session_id") or "").strip()
    if session_id:
        return session_id
    target_key = str(match.get("target_key") or "").strip()
    if target_key.startswith("session:"):
        return target_key.split(":", 1)[1]
    return ""


def _match_descends_from(
    db: Database,
    match: Mapping[str, Any] | None,
    ancestor_id: Any,
) -> bool:
    """Whether ``match`` already retires ``ancestor_id`` in its saved lineage."""
    try:
        expected_id = int(ancestor_id)
    except (TypeError, ValueError):
        return False
    current = match
    seen: set[int] = set()
    for _ in range(100):
        if not isinstance(current, Mapping):
            return False
        try:
            current_id = int(current.get("id"))
        except (TypeError, ValueError):
            return False
        if current_id in seen:
            return False
        seen.add(current_id)
        if current_id == expected_id:
            return True
        try:
            parent_id = int(current.get("supersedes_match_id"))
        except (TypeError, ValueError):
            return False
        current = db.get_plan_actual_match(parent_id)
    return False


def _refresh_match_recovery(db: Database, session_id: str) -> None:
    """Replay best-effort derived-state repair after a match commit or retry."""
    from services.recovery_analytics import refresh_recovery_episodes_best_effort

    refresh_recovery_episodes_best_effort(
        db,
        as_of=athlete_local_date(),
        target_session_ids=[session_id],
    )


@backup_boundary("planning_mutation")
def record_plan_actual_match(
    db: Database,
    *,
    base_checkpoint_id: int,
    session_id: str,
    activity_ids: List[str],
    actual_role: str | None,
    action: str,
    client_request_id: str | None = None,
    today_match_token: str | None = None,
) -> Dict[str, Any]:
    # A factual correction is explicitly checkpoint-bound, even after closing.
    latest_id = int(base_checkpoint_id)
    latest = db.get_planning_checkpoint(latest_id)
    if latest is None:
        raise ValueError("planning checkpoint not found")
    goal_plan = ensure_session_identities(restore_goal_plan_from_checkpoint(latest) or {})
    template, session = find_planned_session(goal_plan.get("session_templates", []) or [], session_id)
    if template is None or session is None:
        raise ValueError("planned session not found")
    normalized_action = str(action or "confirm").strip().lower()
    if normalized_action not in {"confirm", "reject", "unmatch"}:
        raise ValueError("action must be confirm, reject or unmatch")
    normalized_actual_role = str(actual_role or "").strip().lower()
    if normalized_actual_role and normalized_actual_role not in ACTUAL_SESSION_ROLES:
        raise ValueError(
            f"actual_role must be one of {sorted(ACTUAL_SESSION_ROLES)}"
        )
    if normalized_action == "confirm" and not activity_ids:
        raise ValueError("confirm requires at least one activity")
    normalized_request_id = str(client_request_id or "").strip()
    if client_request_id is not None and not normalized_request_id:
        raise ValueError("client_request_id must not be blank")
    if len(normalized_request_id) > 128:
        raise ValueError("client_request_id must not exceed 128 characters")
    activities = db.get_activities_by_ids(activity_ids if normalized_action == "confirm" else [])
    if normalized_action == "confirm" and len(activities) != len(set(activity_ids)):
        raise ValueError("one or more activities were not found")
    session_date = str(template.get("date") or "")[:10]
    if any(str(item.get("date") or "")[:10] != session_date for item in activities):
        raise ValueError("confirmed activities must share the planned session date")
    existing_matches = db.get_latest_plan_actual_matches(
        start_date=session_date,
        end_date=session_date,
    )
    parent_sessions = iter_parent_sessions(goal_plan.get("session_templates", []) or [])
    current_session_ids = {
        str(entry["session"].get("session_id") or "").strip()
        for entry in parent_sessions
        if str(entry["session"].get("session_id") or "").strip()
    }
    replacement_claim_counts: dict[str, int] = {}
    for entry in parent_sessions:
        predecessor_id = str(
            entry["session"].get("replaces_session_id") or ""
        ).strip()
        if predecessor_id:
            replacement_claim_counts[predecessor_id] = (
                replacement_claim_counts.get(predecessor_id, 0) + 1
            )
    predecessor_id = str(session.get("replaces_session_id") or "").strip()
    confirmed_predecessor = resolve_confirmed_replacement_ledger(
        {"date": session_date, "sport": session.get("sport")},
        {
            str(item.get("target_key") or ""): item
            for item in existing_matches
            if item.get("target_key")
        },
        predecessor_id=predecessor_id,
        current_session_ids=current_session_ids,
        replacement_claim_counts=replacement_claim_counts,
    )
    target_key = f"session:{session_id}"
    current_target_match = next(
        (item for item in existing_matches if item.get("target_key") == target_key),
        None,
    )
    reassignable_stale_match: Mapping[str, Any] | None = None
    if normalized_action == "confirm":
        requested_ids = {str(value) for value in activity_ids}
        shadowed_predecessor_target = (
            str(confirmed_predecessor.get("target_key") or "")
            if confirmed_predecessor is not None
            else ""
        )
        competing_matches = [
            item
            for item in existing_matches
            if item.get("target_key") != target_key
            and item.get("target_key") != shadowed_predecessor_target
            and str(item.get("match_status") or "") == "matched"
            and requested_ids.intersection(str(value) for value in item.get("actual_activity_ids", []) or [])
            and not _match_descends_from(db, current_target_match, item.get("id"))
        ]
        inactive_explicit_matches = [
            item
            for item in competing_matches
            if _match_owner_session_id(item) not in current_session_ids
            and str(item.get("match_method") or "")
            in {"user_confirmed", "admin_resolve"}
            and list(item.get("actual_activity_ids") or [])
        ]
        hard_conflicts = [
            item for item in competing_matches if item not in inactive_explicit_matches
        ]
        if hard_conflicts:
            raise ValueError("one or more activities are already matched to another planned session")
        if len(inactive_explicit_matches) > 1:
            raise ValueError(
                "selected activities belong to multiple historical matches"
            )
        if inactive_explicit_matches:
            candidate = inactive_explicit_matches[0]
            stale_selected_ids = {
                str(value) for value in candidate.get("actual_activity_ids", []) or []
            }
            if not stale_selected_ids.issubset(requested_ids):
                raise ValueError(
                    "all activities from the historical match must be reassigned together"
                )
            if current_target_match is not None:
                raise ValueError(
                    "one or more activities are already matched to another planned session; "
                    "clear the current target history before reassigning a historical match"
                )
            reassignable_stale_match = candidate
    sports = {str(item.get("sport") or "") for item in activities if item.get("sport")}
    actual_snapshot = {
        "tss": round(sum(float(item.get("tss") or 0.0) for item in activities), 1),
        "duration_minutes": round(sum(float(item.get("duration_minutes") or 0.0) for item in activities), 1),
        "sport": next(iter(sports)) if len(sports) == 1 else "",
        # #401 review P1: the executed role is user-supplied evidence, never
        # copied from the plan. Confirmation establishes WHICH activity matches
        # the session; what the athlete actually did stays as given (None → the
        # adherence stays "не оценено" honestly).
        "role": normalized_actual_role or None,
    }
    if (
        normalized_action == "confirm"
        and current_target_match is not None
        and str(current_target_match.get("match_status") or "") == "matched"
        and str(current_target_match.get("match_method") or "") == "user_confirmed"
        and {
            str(value)
            for value in current_target_match.get("actual_activity_ids", []) or []
        }
        == {str(item["activity_id"]) for item in activities}
        and dict(current_target_match.get("actual_snapshot") or {}) == actual_snapshot
        and int(current_target_match.get("base_checkpoint_id") or 0) == latest_id
    ):
        _refresh_match_recovery(db, session_id)
        return dict(current_target_match)
    previous_row = (
        current_target_match
        or confirmed_predecessor
        or reassignable_stale_match
    )
    payload = {
        "target_key": target_key,
        "session_id": session_id,
        "base_checkpoint_id": latest_id,
        "session_date": session_date,
        "match_status": "matched" if normalized_action == "confirm" else "unmatched",
        "match_method": {
            "confirm": "user_confirmed",
            "reject": "user_rejected",
            "unmatch": "user_unmatched",
        }[normalized_action],
        "confidence": 1.0,
        "planned_snapshot": {
            "date": session_date,
            "sport": session.get("sport"),
            "role": session.get("session_role"),
            "session_id": session_id,
        },
        "actual_activity_ids": [str(item["activity_id"]) for item in activities],
        "actual_snapshot": actual_snapshot,
        "evidence": [
            {
                "confirm": "Пользователь явно подтвердил соответствие активности",
                "reject": "Пользователь явно отклонил кандидатную активность",
                "unmatch": "Пользователь отменил сопоставление",
            }[normalized_action]
        ],
        "rule_version": MATCH_RULE_VERSION,
        "supersedes_match_id": previous_row.get("id") if previous_row else None,
    }
    fingerprint_payload = payload
    if normalized_request_id:
        fingerprint_payload = {
            "client_request_id": normalized_request_id,
            "target_key": target_key,
            "base_checkpoint_id": latest_id,
            "action": normalized_action,
            "activity_ids": sorted(str(value) for value in activity_ids),
            "actual_role": normalized_actual_role or None,
        }
    fingerprint_source = json.dumps(
        fingerprint_payload,
        ensure_ascii=False,
        sort_keys=True,
        default=str,
    )
    payload["fingerprint"] = hashlib.sha256(fingerprint_source.encode("utf-8")).hexdigest()

    def validate_today(conn) -> None:
        # BEGIN IMMEDIATE excludes competing writes while the bounded, local
        # reader checks the last committed evidence. No provider is contacted.
        from data.planning_cycle_writes import read_write_context

        context = read_write_context(conn)
        if (context["checkpoint_id"] != latest_id or session_date != context["athlete_day"]
                or normalized_action != "confirm" or not normalized_request_id):
            raise StalePlanningCheckpointError("Обновите план на сегодня.")
        current = reconciliation_at(
            db, weeks=1, as_of=session_date, checkpoint=latest, include_provider=False, include_calendar=True,
        )
        eligible = [row for row in current["rows"] if row["session_id"] == session_id
                    and row.get("today_match_token") == today_match_token]
        if len(eligible) != 1 or not set(activity_ids) <= {
            item["activity_id"] for item in eligible[0]["candidate_activities"]
        }:
            raise StalePlanningCheckpointError("Список активностей изменился. Уточните выбор.")

    saved = db.save_plan_actual_match(
        payload,
        **({"validate_before_append": validate_today} if today_match_token is not None else {}),
        require_unsuperseded_match_id=(
            reassignable_stale_match.get("id")
            if reassignable_stale_match is not None
            else None
        ),
    )
    if normalized_action == "unmatch":
        # #405 review P1: feedback derived from the superseded match must not
        # stay active — including feedback linked to an older match revision
        # before a role correction. The latest feedback is the active state for
        # this session, so this lookup also makes repeated unmatch calls safe.
        from api.session_feedback import (
            StaleFeedbackError,
            tombstone_session_feedback,
        )

        feedback = db.get_latest_session_feedback(session_id)
        if feedback is not None and feedback.get("status") == "active":
            try:
                tombstone_session_feedback(
                    db,
                    int(feedback["id"]),
                    client_submission_fingerprint=(
                        f"unmatch:{target_key}:{feedback['id']}"
                    ),
                )
            except StaleFeedbackError:
                pass
    _refresh_match_recovery(db, session_id)
    return saved


@backup_boundary("planning_mutation")
def apply_adjustment(
    db: Database,
    *,
    rows: List[Dict[str, Any]],
    weeks: int = 1,
    persist: bool = True,
    cycle_context: dict | None = None,
) -> Dict[str, Any]:
    if persist and cycle_context is None:
        raise PlanningBuildPreviewError("cycle_context_required", "Обновите контекст корректировки.")
    write_context, latest = _write_snapshot(db, expected=cycle_context)
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    if not goal_plan or not goal_plan.get("daily_plan"):
        raise ValueError("no active plan to adjust")

    previous_weekly_tss_plan = list(goal_plan.get("weekly_tss_plan", []) or [])
    previous_totals = {
        "peak_tss": int(max(previous_weekly_tss_plan) if previous_weekly_tss_plan else 0),
        "total_tss": int(sum(int(w or 0) for w in previous_weekly_tss_plan)),
    }

    adjustment = build_execution_plan_adjustment(goal_plan, rows, weeks=weeks)
    rebuilt_goal_plan = rebuild_goal_plan_with_adjustment(goal_plan, adjustment)
    rebuilt_goal_plan = bound_prescriptions(rebuilt_goal_plan, {
        "action": "edit_current", "start_date": write_context["start_date"], "end_date": write_context["end_date"],
    }, goal_plan, date.fromisoformat(write_context["athlete_day"]))
    if goal_plan.get("identity_namespace") is not None:
        rebuilt_goal_plan["identity_namespace"] = goal_plan["identity_namespace"]
    rebuilt_goal_plan, constraint_application = _apply_active_coach_constraints(db, rebuilt_goal_plan, write_context)
    rebuilt_goal_plan = ensure_session_identities(rebuilt_goal_plan, previous_goal_plan=goal_plan)
    rebuilt_goal_plan["science_audit"] = audit_training_plan(rebuilt_goal_plan, source="stored")
    new_goal_plan = with_checkpoint_provenance(rebuilt_goal_plan, source="execution_adjustment", parent_checkpoint_id=write_context["checkpoint_id"])

    plan_id: Optional[str] = None
    if persist:
        saved = db.save_planning_checkpoint(build_planning_checkpoint(new_goal_plan), cycle_context=write_context)
        plan_id = str((saved or {}).get("id") or (saved or {}).get("checkpoint_id") or "")

    metrics, banister, _df = _current_metrics(db)
    start_week, forecast_days = _cycle_forecast_input(list(new_goal_plan.get("daily_plan") or []),
                                                       write_context["athlete_day"], write_context["end_date"])
    forecast = _forecast(
        banister,
        metrics,
        forecast_days,
        start_week,
        race_forecast_loads=new_goal_plan.get("race_forecast_loads"),
    )
    weeks_payload = _weeks_payload(
        list(new_goal_plan.get("weekly_summary", []) or []),
        list(new_goal_plan.get("phases", []) or []),
    )
    weekly_tss_plan = list(new_goal_plan.get("weekly_tss_plan", []) or [])
    return {
        "plan_id": plan_id,
        "adjustment": {
            "status": adjustment.get("status"),
            "label": adjustment.get("label"),
            "missed_sessions": adjustment.get("missed_sessions"),
            "completion_share": round(float(adjustment.get("completion_share") or 0.0), 2),
        },
        "totals": {
            "peak_tss": int(max(weekly_tss_plan) if weekly_tss_plan else 0),
            "total_tss": int(sum(int(w or 0) for w in weekly_tss_plan)),
        },
        "previous_totals": previous_totals,
        "constraint_application": constraint_application,
        "weeks": weeks_payload,
        "forecast": forecast,
    }


@backup_boundary("planning_mutation")
def apply_recovery_replan(
    db: Database,
    proposal_params: Dict[str, Any],
    *,
    persist: bool = True,
) -> Dict[str, Any]:
    """Apply one confirmed recovery draft against its exact base checkpoint."""
    if not isinstance(proposal_params, dict):
        raise ValueError("recovery proposal params are invalid")
    try:
        base_checkpoint_id = int(proposal_params.get("base_checkpoint_id"))
    except (TypeError, ValueError):
        raise ValueError("recovery proposal base checkpoint is invalid")

    if persist and not proposal_params.get("cycle_context"):
        raise PlanningBuildPreviewError("cycle_context_required", "Нужен новый recovery-предпросмотр.")
    write_context, latest = _write_snapshot(db, base=base_checkpoint_id, expected=proposal_params.get("cycle_context"))
    latest_id = int(latest.get("id")) if isinstance(latest, dict) and latest.get("id") else None
    if latest_id != base_checkpoint_id:
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id} no longer matches proposal base #{base_checkpoint_id}"
        )

    goal_plan = restore_goal_plan_from_checkpoint(latest)
    if not goal_plan or not goal_plan.get("daily_plan"):
        raise ValueError("active plan cannot be restored")
    draft_rows = proposal_params.get("draft_rows") or []
    if not isinstance(draft_rows, list) or not draft_rows:
        raise ValueError("recovery proposal draft rows are invalid")

    horizon_days = int(proposal_params.get("horizon_days") or 7)
    strategy = str(proposal_params.get("post_edit_strategy") or "protect_recovery")
    updated = apply_near_term_day_edits(
        goal_plan,
        draft_rows,
        horizon_days=horizon_days,
        post_edit_strategy=strategy,
        # Mirror the variant builder: the window must include the conflict
        # day itself, even when it lies beyond the fourteen-row backing cap
        # (plan older than fourteen days with today's session in conflict).
        max_horizon_days=max(RECOVERY_BACKING_HORIZON_MAX, horizon_days),
    )
    changed_indices: list[int] = []
    daily_plan = list(goal_plan.get("daily_plan") or [])
    templates = list(goal_plan.get("session_templates") or [])
    for row in draft_rows:
        try:
            index = int(row.get("index", -1))
        except (TypeError, ValueError):
            continue
        if index < 0 or index >= len(daily_plan):
            continue
        current_total = round(float(daily_plan[index][1] or 0.0), 1)
        template = dict(templates[index] or {}) if index < len(templates) else {}
        current_role = str(
            template.get("session_role")
            or ("off" if current_total <= 0 else "easy")
        ).strip().lower()
        current_sport = str(template.get("sport") or "off").strip().lower()
        target_total = round(float(row.get("total_tss") or 0.0), 1)
        target_role = str(row.get("session_role") or "easy").strip().lower()
        target_sport = str(row.get("sport") or "off").strip().lower()
        if (
            current_total != target_total
            or current_role != target_role
            or current_sport != target_sport
        ):
            changed_indices.append(index)
    assert_recovery_replan_safety(
        goal_plan,
        updated,
        target_indices=sorted(set(changed_indices)),
        expected_guard=proposal_params.get("safety_guard"),
    )
    constraint_summary = dict(updated.get("constraint_summary") or {})
    near_term_edit = dict(constraint_summary.get("near_term_edit") or {})
    selected_conflict = dict(proposal_params.get("selected_conflict") or {})
    near_term_edit.update(
        {
            "origin_kind": "recovery_replan",
            "origin_checkpoint_id": base_checkpoint_id,
            "origin_label": "Recovery Replan по salience-gate",
            "origin_description": str(selected_conflict.get("kind") or "readiness conflict"),
        }
    )
    constraint_summary["near_term_edit"] = near_term_edit
    updated["constraint_summary"] = constraint_summary
    updated["near_term_edit_rollback_target_checkpoint_id"] = base_checkpoint_id
    updated = with_checkpoint_provenance(
        updated,
        source="recovery_replan",
        parent_checkpoint_id=base_checkpoint_id,
    )

    saved = None
    plan_id = None
    if persist:
        saved = db.save_planning_checkpoint(build_planning_checkpoint(updated), cycle_context=write_context)
        plan_id = str((saved or {}).get("id") or "")

    weekly_tss_plan = list(updated.get("weekly_tss_plan") or [])
    summary = summarize_near_term_edit(updated.get("constraint_summary") or {}) or {}
    affected_dates = sorted(
        {str(value)[:10] for value in near_term_edit.get("edited_dates", []) or []}
    )
    return {
        "cycle_context": write_token({**write_context, "checkpoint_id": int(plan_id) if plan_id else write_context["checkpoint_id"],
                                      "cycle_revision": write_context["cycle_revision"] + (1 if plan_id else 0)}),
        "plan_id": plan_id,
        "applied_checkpoint_id": int(plan_id) if plan_id else None,
        "rollback_checkpoint_id": base_checkpoint_id,
        "checkpoint_source": "recovery_replan",
        "affected_dates": affected_dates,
        "near_term_edit": summary,
        "totals": {
            "peak_tss": int(max(weekly_tss_plan) if weekly_tss_plan else 0),
            "total_tss": int(sum(int(value or 0) for value in weekly_tss_plan)),
        },
    }


def _recovery_transfer_session_label(session: Dict[str, Any]) -> str:
    """Human-readable label for a transferred session (Issue #223).

    Athlete-facing summaries must not read raw content-derived `ats_...`
    session ids (`models/session_identity.py`). Prefers the session's own
    `export_name`; falls back to its role + sport label when unset, and
    always carries TSS so the athlete sees what actually moved.
    """
    role_label = SESSION_ROLE_LABELS_RU.get(str(session.get("session_role") or ""), "")
    sport_label = str(session.get("sport_label") or "").strip()
    name = str(session.get("export_name") or "").strip() or " • ".join(
        part for part in (role_label, sport_label) if part
    ) or "Сессия"
    try:
        tss = int(round(float(session.get("total_tss") or 0.0)))
    except (TypeError, ValueError):
        tss = 0
    return f"{name} ({tss} TSS)"


@backup_boundary("planning_mutation")
def apply_recovery_replan_transfer(
    db: Database,
    *,
    base_checkpoint_id: int,
    session_id: str,
    target_date: str,
    persist: bool = True,
    cycle_context: dict | None = None,
) -> Dict[str, Any]:
    """Apply a confirmed `transfer_1_3d` variant against its exact base checkpoint.

    Routes ONLY through the shared atomic primitive
    `models/session_transfer.py::apply_session_transfer` — never the
    near-term editor — reusing the preview's own `session_id`/`target_date`
    so the ranker's promise and the applied result cannot diverge (Issue
    #209 M4).
    """
    if persist and not cycle_context:
        raise PlanningBuildPreviewError("cycle_context_required", "Обновите контекст recovery-команды.")
    write_context, latest = _write_snapshot(db, base=base_checkpoint_id, expected=cycle_context)
    latest_id = int(latest.get("id")) if isinstance(latest, dict) and latest.get("id") else None
    if latest_id != base_checkpoint_id:
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id} no longer matches proposal base #{base_checkpoint_id}"
        )

    goal_plan = restore_goal_plan_from_checkpoint(latest)
    if not goal_plan or not goal_plan.get("daily_plan"):
        raise ValueError("active plan cannot be restored")

    wanted = str(session_id or "").strip()
    source_date = None
    for template in list(goal_plan.get("session_templates") or []):
        if not isinstance(template, dict):
            continue
        for session in list(template.get("sessions") or []):
            if isinstance(session, dict) and str(session.get("session_id") or "") == wanted:
                source_date = str(template.get("date") or "")[:10]
                break
        if source_date is not None:
            break

    applied = apply_session_transfer(goal_plan, session_id=session_id, target_date=target_date)
    moved_plan = with_checkpoint_provenance(
        applied["goal_plan"],
        source="recovery_replan_transfer",
        parent_checkpoint_id=base_checkpoint_id,
    )

    new_session_label = ""
    target_date_iso = str(target_date)[:10]
    for template in list(applied["goal_plan"].get("session_templates") or []):
        if not isinstance(template, dict) or str(template.get("date") or "")[:10] != target_date_iso:
            continue
        for session in list(template.get("sessions") or []):
            if isinstance(session, dict) and str(session.get("session_id") or "") == applied["new_session_id"]:
                new_session_label = _recovery_transfer_session_label(session)
                break
        if new_session_label:
            break

    saved = None
    plan_id = None
    if persist:
        saved = db.save_planning_checkpoint(build_planning_checkpoint(moved_plan), cycle_context=write_context)
        plan_id = str((saved or {}).get("id") or "")

    affected_dates = sorted({d for d in (source_date, target_date_iso) if d})
    return {
        "cycle_context": write_token({**write_context, "checkpoint_id": int(plan_id) if plan_id else write_context["checkpoint_id"],
                                      "cycle_revision": write_context["cycle_revision"] + (1 if plan_id else 0)}),
        "plan_id": plan_id,
        "applied_checkpoint_id": int(plan_id) if plan_id else None,
        "rollback_checkpoint_id": base_checkpoint_id,
        "checkpoint_source": "recovery_replan_transfer",
        "old_session_id": applied["old_session_id"],
        "new_session_id": applied["new_session_id"],
        "new_session_label": new_session_label,
        "affected_dates": affected_dates,
    }


@backup_boundary("planning_mutation")
def rollback_recovery_replan(
    db: Database,
    proposal_result: Dict[str, Any],
    *,
    persist: bool = True,
) -> Dict[str, Any]:
    """Restore a recovery proposal's base as a new append-only checkpoint."""
    if not isinstance(proposal_result, dict):
        raise ValueError("recovery proposal result is invalid")
    try:
        applied_checkpoint_id = int(
            proposal_result.get("applied_checkpoint_id") or proposal_result.get("plan_id")
        )
        rollback_checkpoint_id = int(proposal_result.get("rollback_checkpoint_id"))
    except (TypeError, ValueError):
        raise ValueError("recovery rollback checkpoint ids are invalid")

    cycle_context = proposal_result.get("cycle_context")
    if persist and not cycle_context:
        raise PlanningBuildPreviewError("cycle_context_required", "Обновите контекст recovery-команды.")
    write_context, latest = _write_snapshot(db, base=applied_checkpoint_id, expected=cycle_context)
    latest_id = int(latest.get("id")) if isinstance(latest, dict) and latest.get("id") else None
    if latest_id != applied_checkpoint_id:
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id} no longer matches recovery checkpoint #{applied_checkpoint_id}"
        )

    rollback_checkpoint = db.get_planning_checkpoint(rollback_checkpoint_id)
    conn = db._connect()
    try:
        check_restore_owner(conn, write_context, rollback_checkpoint_id)
    finally:
        conn.close()
    restored = restore_goal_plan_from_checkpoint(rollback_checkpoint)
    if not restored or not restored.get("daily_plan"):
        raise ValueError("recovery rollback checkpoint cannot be restored")
    inherit_calendar(restored, latest["goal_plan_snapshot"])
    restored = apply_session_replacements(restored)
    restored = with_checkpoint_provenance(
        restored,
        source="restore_version",
        parent_checkpoint_id=applied_checkpoint_id,
        restored_from_checkpoint_id=rollback_checkpoint_id,
    )

    saved = None
    plan_id = None
    if persist:
        saved = db.save_planning_checkpoint(build_planning_checkpoint(restored), cycle_context=write_context, cycle_action="restore")
        plan_id = str((saved or {}).get("id") or "")
    return {
        "plan_id": plan_id,
        "checkpoint_source": "restore_version",
        "replaced_checkpoint_id": applied_checkpoint_id,
        "restored_from_checkpoint_id": rollback_checkpoint_id,
        "affected_dates": list(proposal_result.get("affected_dates") or []),
    }


def deliver_intervals_plan(
    db: Database,
    *,
    days: int,
    today: date | None = None,
) -> Dict[str, Any]:
    """Deliver a future slice through the shared headless provider boundary."""
    from services.intervals_plan_delivery import safe_deliver_active_plan

    return safe_deliver_active_plan(
        db,
        days=days,
        today=today,
        source="manual",
    )


def planning_history(db: Database, limit: int = 10) -> Dict[str, Any]:
    context, rows = checkpoint_history(db, limit=max(1, min(int(limit or 10), 50)))
    items: List[Dict[str, Any]] = []
    for row in rows:
        checkpoint = row["checkpoint"]
        summary = summarize_planning_checkpoint(checkpoint)
        if not summary:
            continue
        provenance = summary.get("provenance") or {}
        source = str(provenance.get("source") or "")
        plan_adjustment_label = str(summary.get("plan_adjustment_label") or "Нет")
        if source in {"execution_feedback", "execution_adjustment"}:
            item_type = "reduce" if plan_adjustment_label != "Нет" else "regenerate"
        elif source == "manual_edit":
            item_type = "swap"
        elif source == "initial_plan":
            item_type = "regenerate"
        else:
            item_type = "regenerate"
        outcome = plan_adjustment_label
        transition = summary.get("execution_weekly_review") or {}
        if isinstance(transition, dict) and transition.get("headline"):
            outcome = f"{outcome} · {transition['headline']}" if outcome != "Нет" else str(transition["headline"])
        if outcome == "Нет":
            outcome = str(summary.get("headline") or provenance.get("detail") or "План сохранён")
        authored_rows = (checkpoint.get("goal_plan_snapshot") or {}).get("swim_calendar")
        items.append(
            {
                "cycle_id": row["cycle_id"],
                **({"has_authored_swim": True} if isinstance(authored_rows, list) and authored_rows else {}),
                "can_restore": row["can_restore"],
                "restore_action": row["restore_action"],
                "checkpoint_id": summary.get("checkpoint_id"),
                "date": str(checkpoint.get("created_at") or ""),
                "date_label": summary.get("created_at_label") or "",
                "type": item_type,
                "type_label": {
                    "reduce": "Снижение",
                    "swap": "Замена",
                    "regenerate": "Пересборка",
                }.get(item_type, "Пересборка"),
                "source": source,
                "source_label": provenance.get("label") or "",
                "outcome_note": outcome,
                "title": summary.get("title") or "",
                "total_tss": summary.get("total_tss"),
                "peak_tss": summary.get("peak_tss"),
            }
        )
    return {"has_history": bool(items), "items": items, "cycle_context": context}


@backup_boundary("planning_mutation")
def restore_history_version(
    db: Database,
    *,
    checkpoint_id: int,
    base_checkpoint_id: int,
    expected_cycle_id: str | None = None,
    expected_cycle_revision: int | None = None,
    expected_selection_revision: int | None = None,
    action: str = "restore_version",
) -> Dict[str, Any]:
    """Restore a saved plan version as a NEW checkpoint on top of the active one.

    The active checkpoint is never overwritten: restoring creates a child
    checkpoint with `restore_version` provenance (parent = current,
    restored_from = chosen id), so the rollback itself stays reversible.
    Stale base raises :class:`StalePlanningCheckpointError` (HTTP 409);
    the active version itself or an unknown id raises ``ValueError`` (422).
    """
    write_context, latest = _write_snapshot(db, base=base_checkpoint_id)
    if (expected_cycle_id, expected_cycle_revision, expected_selection_revision) != (
            write_context["cycle_id"], write_context["cycle_revision"], write_context["selection_revision"]):
        raise PlanningBuildPreviewError("cycle_stale", "Обновите контекст цикла перед восстановлением.")
    if action not in {"restore_version", "restore_legacy_version"}:
        raise PlanningBuildPreviewError("invalid_cycle_request", "Проверьте действие восстановления.", status=422)
    conn = db._connect()
    try:
        check_restore_owner(conn, write_context, int(checkpoint_id), legacy=action == "restore_legacy_version")
    finally:
        conn.close()
    latest_id = int(latest.get("id")) if isinstance(latest, dict) and latest.get("id") is not None else 0
    if latest_id != int(base_checkpoint_id):
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id or 'none'} no longer matches history base "
            f"#{int(base_checkpoint_id) or 'none'}"
        )
    wanted = int(checkpoint_id)
    if wanted == latest_id:
        raise ValueError("cannot restore the active version itself")
    target = db.get_planning_checkpoint(wanted)
    if not isinstance(target, dict) or not target.get("goal_plan_snapshot"):
        raise ValueError("checkpoint not found")
    restored = restore_goal_plan_from_checkpoint(target)
    if restored is None or not restored.get("daily_plan"):
        raise ValueError("checkpoint cannot be restored")
    inherit_calendar(restored, latest["goal_plan_snapshot"])
    restored = apply_session_replacements(restored)
    restored = with_checkpoint_provenance(
        restored,
        source="restore_version",
        parent_checkpoint_id=latest_id,
        restored_from_checkpoint_id=wanted,
    )
    saved = db.save_planning_checkpoint(build_planning_checkpoint(restored), cycle_context=write_context,
                                        cycle_action="restore", restore_legacy=action == "restore_legacy_version")
    saved_id = int(saved.get("id") or saved.get("checkpoint_id") or 0)
    return {
        "plan_id": str(saved_id or ""),
        "applied_checkpoint_id": saved_id,
        "base_checkpoint_id": latest_id,
        "checkpoint_source": "restore_version",
        "restored_from_checkpoint_id": wanted,
    }


@backup_boundary("planning_mutation")
def apply_constraint_to_active_plan(
    db: Database,
    constraint: Dict[str, Any],
    *,
    base_checkpoint_id: Optional[int] = None,
    plan_id: Optional[str] = None,
    session_id: Optional[str] = None,
) -> Dict[str, Any]:
    """Apply an already-saved constraint to the active plan as a new child checkpoint.

    Issue #473: creating a scoped (per-sport) constraint must take effect on the
    live plan immediately, not only at the next build/rebuild — otherwise the
    day keeps showing cancelled legs and the "Сегодня" feedback loop goes blind.
    The active checkpoint is never mutated in place; we restore it, apply only
    this constraint's scope delta and save a ``coach_constraint``-provenanced
    child (same shape the AI tool uses), so the change stays reversible through
    history. A stale ``base_checkpoint_id`` raises StalePlanningCheckpointError.
    """
    params = {
        **dict(constraint or {}),
        "plan_id": plan_id,
        "session_id": session_id,
    }
    if base_checkpoint_id is not None:
        params["base_checkpoint_id"] = int(base_checkpoint_id)
    proposal = preview_coach_constraint_mutation(
        db,
        action="create_plan_constraint",
        params=params,
    )
    result = confirm_coach_constraint_mutation(
        db,
        action="create_plan_constraint",
        params=proposal["params"],
        preview_fingerprint=str(proposal["preview"]["preview_fingerprint"]),
    )
    saved_row = dict(result.get("constraint") or {})
    return {
        **saved_row,
        "active_plan_present": bool(result.get("active_plan_present")),
        "active_plan_updated": bool(result.get("active_plan_updated")),
        "saved_checkpoint_id": result.get("applied_checkpoint_id"),
        "constraint_application": {
            "applied_count": int(result.get("applied_count") or 0),
            "protected_dates": list(result.get("protected_dates") or []),
        },
    }


# --- Constraint retraction / day repair (issue #473, M3) -------------------


def _goal_plan_day_index(goal_plan: Dict[str, Any], the_date: str) -> Optional[int]:
    """Locate the (row, template) index pair of a single date inside a goal plan.

    ``daily_plan`` and ``session_templates`` share positional alignment by build
    convention — we prefer the row whose own date matches and fall back to the
    template index so legacy misaligned snapshots still resolve.
    """
    daily_rows = list(goal_plan.get("daily_plan") or [])
    for index, item in enumerate(daily_rows):
        if isinstance(item, (list, tuple)) and len(item) >= 3 and str(item[0])[:10] == the_date:
            return index
    templates = list(goal_plan.get("session_templates") or [])
    for index, item in enumerate(templates):
        if isinstance(item, dict) and str(item.get("date") or "")[:10] == the_date:
            if index < len(daily_rows):
                return index
    return None


def _template_executable_legs(template: Optional[Dict[str, Any]]) -> List[Dict[str, Any]]:
    if not isinstance(template, dict):
        return []
    if str(template.get("materialization_status") or "") == "constraint_off":
        return []
    return [
        session
        for session in list(template.get("sessions") or [])
        if isinstance(session, dict) and session.get("session_id")
    ]


def scoped_manual_delete_has_no_target(
    goal_plan: Dict[str, Any] | None, constraint: Mapping[str, Any],
) -> bool:
    """Check whether a one-off sport cancellation can remove a current session."""
    sport = constraint.get("sport")
    if not goal_plan or constraint.get("kind") != "manual_delete" or not sport:
        return False

    index = _goal_plan_day_index(goal_plan, str(constraint.get("date") or "")[:10])
    templates = goal_plan.get("session_templates") or []
    if index is None or index >= len(templates):
        return True

    template = templates[index]
    return not any(session["sport"] == sport for session in iter_leaf_sessions(template))


@backup_boundary("planning_mutation")
def recover_day_after_constraint_retraction(
    db: Database,
    *,
    base_checkpoint_id: int,
    date: str,
    exclude_sports: Sequence[str] = (),
    persist: bool = True,
) -> Dict[str, Any]:
    """Restore one day from the newest ancestor that carried it as executable (#473).

    Walks ``checkpoint_parent_id`` from the base parent upward looking for a
    donor whose template for the date has at least one session. That single
    template plus its daily row are spliced into a deep copy of the base plan;
    every session whose sport is in ``exclude_sports`` stays removed (its audit
    trail already lives as ``canceled_legs`` in older snapshots), while ALL
    other donor legs come back with their original ``session_id``/steps so plan-vs-fact
    matches bind again automatically (matches key off the session id).
    No donor anywhere in the chain → :class:`NoDonorCheckpointError`, nothing
    persisted. Idempotent: a day that already carries a donor-lineage session
    is returned untouched (``changed=False``).
    """
    the_date = str(date or "").strip()[:10]
    if not the_date:
        raise ValueError("date must be YYYY-MM-DD")
    excluded = {normalize_constraint_sport(sport) for sport in (exclude_sports or [])}

    # Stale base FIRST (same order as restore_history_version): a request pinning
    # an outdated lineage must fail fast on its own terms, whatever else holds.
    write_context, latest = _write_snapshot(db, base=base_checkpoint_id)
    latest_id = int(latest.get("id")) if isinstance(latest, dict) and latest.get("id") is not None else 0
    if latest_id != int(base_checkpoint_id):
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id or 'none'} no longer matches repair base #{int(base_checkpoint_id)}"
        )
    base_row = db.get_planning_checkpoint(int(base_checkpoint_id))
    if not isinstance(base_row, dict) or not base_row.get("goal_plan_snapshot"):
        raise ValueError("base checkpoint not found")

    base_plan = restore_goal_plan_from_checkpoint(base_row)
    if base_plan is None:
        raise ValueError("base checkpoint cannot be restored")
    base_idx = _goal_plan_day_index(base_plan, the_date)
    if base_idx is None:
        raise ValueError(f"day {the_date} is absent from the base checkpoint")

    # Idempotence (ExecPlan M3): a day that already carries an executable leg
    # OUTSIDE the excluded set (e.g. repaired before) is left untouched — a
    # re-run must be a no-op. A day holding ONLY excluded-sport legs still gets
    # its other legs restored from a donor.
    existing_template = base_plan["session_templates"][base_idx]  # type: ignore[index]
    non_excluded_legs = [
        s
        for s in _template_executable_legs(existing_template)
        if str(s.get("sport") or "").strip().lower() not in excluded
    ]
    if non_excluded_legs:
        return {
            "changed": False,
            "reason": "day already carries executably-materialized sessions",
            "applied_checkpoint_id": None,
            "donor_checkpoint_id": None,
            "restored_session_ids": sorted(
                {str(s.get("session_id")) for s in _template_executable_legs(existing_template)}
            ),
            "changed_date": the_date,
        }

    donor_row = _find_day_donor(db, base_row, the_date)
    if donor_row is None:
        raise NoDonorCheckpointError(
            f"{the_date}: no executable ancestor found in the checkpoint lineage"
        )
    donor_plan = restore_goal_plan_from_checkpoint(donor_row)
    assert donor_plan is not None
    donor_idx = _goal_plan_day_index(donor_plan, the_date)
    if donor_idx is None:
        raise NoDonorCheckpointError(
            f"{the_date}: donor checkpoint #{int(donor_row.get('id') or 0)} lacks the day"
        )

    from copy import deepcopy

    updated = deepcopy(base_plan)
    donor_template = deepcopy(donor_plan["session_templates"][donor_idx])  # type: ignore[index]
    kept_sessions = [
        dict(session)
        for session in list(donor_template.get("sessions") or [])
        if isinstance(session, dict)
        and str(session.get("sport") or "").strip().lower() not in excluded
    ]
    donor_template["sessions"] = kept_sessions
    donor_template.pop("constraint", None)
    donor_template.pop("protected_by_constraint", None)
    donor_parts_tmpl = donor_template.get("allocated_parts")
    if isinstance(donor_parts_tmpl, Mapping):
        for sport_key in [k for k in list(donor_parts_tmpl.keys()) if str(k).strip().lower() in excluded]:
            donor_parts_tmpl[sport_key] = 0.0
    donor_template["repair_evidence"] = {
        "donor_checkpoint_id": int(donor_row.get("id") or 0),
        "recovered_date": the_date,
        "excluded_sports": sorted(excluded),
    }
    updated["session_templates"][base_idx] = donor_template  # type: ignore[call-overload]

    donor_totals = donor_plan["daily_plan"][donor_idx]  # type: ignore[index]
    donor_parts = donor_totals[2] if isinstance(donor_totals[2], Mapping) else {}
    merged_parts = {str(key): 0.0 for key in donor_parts.keys()} if donor_parts else {}
    for session in kept_sessions:
        sport_key = str(session.get("sport") or "").strip().lower()
        if sport_key:
            merged_parts[sport_key] = round(merged_parts.get(sport_key, 0.0) + _float_total(session), 1)
    new_total = round(sum(merged_parts.values()), 1)
    base_dt = updated["daily_plan"][base_idx][0]  # type: ignore[index]
    updated["daily_plan"][base_idx] = (base_dt, float(new_total), merged_parts)  # type: ignore[call-overload]
    recalc_goal_plan_weekly_totals(updated)

    restored_source_ids = sorted(
        {str(s.get("session_id")) for s in kept_sessions if s.get("session_id")}
    )
    updated = with_checkpoint_provenance(
        updated,
        source="constraint_repair",
        parent_checkpoint_id=int(base_checkpoint_id),
    )
    updated["plan_revision"] = datetime.now().isoformat()
    checkpoint_data = build_planning_checkpoint(updated)
    saved = db.save_planning_checkpoint(checkpoint_data, cycle_context=write_context) if persist else checkpoint_data
    saved_id = int((saved or {}).get("id") or (saved or {}).get("checkpoint_id") or 0) if persist else 0

    # Authoritative answer: the finally stamped identities, read back. The #205
    # engine stamps every persisted plan, so a leg-shrunk (2->1) day gets a fresh
    # day-based id while whole-day restorations keep their original content ids.
    saved_row = db.get_planning_checkpoint(saved_id) if persist else checkpoint_data
    saved_plan = restore_goal_plan_from_checkpoint(saved_row)
    final_legs_by_sport: Dict[str, str] = {}
    final_idx_check = _goal_plan_day_index(saved_plan, the_date) if saved_plan is not None else None
    if saved_plan is not None and final_idx_check is not None:
        for s in list(
            saved_plan["session_templates"][final_idx_check].get("sessions") or []  # type: ignore[arg-type,index]
        ):
            if isinstance(s, dict) and s.get("session_id"):
                final_legs_by_sport[str(s.get("sport") or "").strip().lower()] = str(s.get("session_id"))
    final_ids = sorted(final_legs_by_sport.values()) or list(restored_source_ids)
    # Identity hand-offs: donor leg id -> finally-stamped id. The #205 engine
    # re-stamps every persisted plan, so a leg that shrank its day (2->1) gets a
    # new id while whole-day restorations keep theirs. Always reported so the
    # lineage is visible even when no historical match needed re-pointing.
    handoffs: Dict[str, str] = {}
    for src in kept_sessions:
        donor_sid = str(src.get("session_id") or "").strip()
        if not donor_sid:
            continue
        stamped = final_legs_by_sport.get(str(src.get("sport") or "").strip().lower())
        if stamped and stamped != donor_sid:
            handoffs[donor_sid] = stamped
    # Side effect: re-point any SAVED plan-vs-fact matches onto the new ids so
    # previously confirmed activities stop showing «вне плана» again (#473/M1).
    if persist:
        _rebind_restored_leg_matches(
            db,
            the_date=the_date,
            pairs=list(handoffs.items()),
            repair_checkpoint_id=saved_id,
        )
    result = {
        "changed": True,
        "applied_checkpoint_id": saved_id or None,
        "donor_checkpoint_id": int(donor_row.get("id") or 0),
        "restored_session_ids": final_ids,
        "session_id_handoffs": handoffs,
        "changed_date": the_date,
        "excluded_sports": sorted(excluded),
    }
    if not persist:
        result["_checkpoint_data"] = checkpoint_data
    return result


_CONSTRAINT_ID_SENTINEL = "__coach_constraint_id__"
_COACH_MUTATION_ACTIONS = {
    "create_plan_constraint",
    "retract_plan_constraint",
    "repair_plan_day",
}
NO_MATCHING_PLANNED_WORKOUT = "no_matching_planned_workout"


def _coach_mutation_fingerprint(
    action: str,
    params: Mapping[str, Any],
    preview: Mapping[str, Any],
) -> str:
    stable_params = {
        key: value
        for key, value in params.items()
        if key not in {"preview_fingerprint"}
    }
    stable_preview = {
        key: value
        for key, value in preview.items()
        if not str(key).startswith("_") and key != "preview_fingerprint"
    }
    encoded = json.dumps(
        {"action": action, "params": stable_params, "preview": stable_preview},
        ensure_ascii=False,
        sort_keys=True,
        default=str,
        separators=(",", ":"),
    )
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def preview_coach_constraint_mutation(
    db: Database,
    *,
    action: str,
    params: Mapping[str, Any],
) -> Dict[str, Any]:
    """Build a bounded, write-free proposal for a coach plan mutation."""
    action = str(action or "").strip()
    if action not in _COACH_MUTATION_ACTIONS:
        raise ValueError(f"unsupported coach mutation action: {action}")
    raw = dict(params or {})
    write_context, latest = _write_snapshot(db, expected=raw.get("cycle_context"), allow_inactive=True)
    actionable = write_context["state"] in {"scheduled", "in_progress"}
    if action == "repair_plan_day" and not actionable:
        from data.planning_cycle_writes import require_actionable
        require_actionable(write_context)
    if not actionable:
        latest = None
    latest_id = int(write_context["checkpoint_id"] or 0)
    requested_base = raw.get("base_checkpoint_id")
    if requested_base is not None and int(requested_base or 0) != latest_id:
        raise StalePlanningCheckpointError(
            f"active checkpoint #{latest_id or 'none'} no longer matches request base "
            f"#{int(requested_base or 0) or 'none'}"
        )
    base_checkpoint_id = int(write_context["checkpoint_id"] or 0)
    checkpoint_data = None
    session_id_handoffs: Dict[str, str] = {}

    if action == "create_plan_constraint":
        constraint = {
            "id": _CONSTRAINT_ID_SENTINEL,
            "date": str(raw.get("date") or "").strip()[:10],
            "kind": str(raw.get("kind") or "").strip(),
            "status": "active",
            "source": str(raw.get("source") or "coach").strip() or "coach",
            "note": str(raw.get("note") or "").strip() or None,
            "sport": normalize_constraint_sport(raw.get("sport")),
            "metadata": dict(raw.get("metadata") or {}),
            "plan_id": raw.get("plan_id"),
            "session_id": raw.get("session_id"),
        }
        scope = raw.get("cycle_scope") or ("athlete" if constraint["kind"] in {"sick", "unavailable", "forced_rest"} else "cycle")
        if scope not in {"athlete", "cycle"}:
            raise PlanningBuildPreviewError("constraint_scope_required", "Укажите принадлежность ограничения.")
        if scope == "cycle" and not actionable:
            raise PlanningBuildPreviewError("cycle_not_current", "Нет цикла для этого ограничения.")
        constraint.update(cycle_scope=scope, cycle_id=write_context["cycle_id"] if scope == "cycle" else None)
        if raw.get("cycle_id") not in {None, constraint["cycle_id"]}:
            raise PlanningBuildPreviewError("cycle_not_current", "Ограничение относится к другому циклу.")
        if constraint["plan_id"] is not None:
            conn = db._connect()
            try:
                try:
                    bound_id = int(constraint["plan_id"])
                except (ValueError, TypeError):
                    raise PlanningBuildPreviewError("constraint_scope_required", "Не удалось проверить привязку ограничения.")
                if PlanningCycleStore(conn).version_cycle(bound_id) != write_context["cycle_id"] or not actionable:
                    raise PlanningBuildPreviewError("cycle_not_current", "Привязка относится к другому циклу.")
            finally:
                conn.close()
        if constraint["session_id"] and (not latest or constraint["session_id"] not in _checkpoint_session_ids(latest)):
            raise PlanningBuildPreviewError("constraint_scope_required", "Не удалось проверить тренировку ограничения.")
        if not constraint["date"]:
            raise ValueError("date must be non-empty")
        if constraint["kind"] not in {
            "sick",
            "unavailable",
            "forced_rest",
            "manual_delete",
            "disabled_plan_day",
        }:
            raise ValueError("unknown constraint kind")
        goal_plan = restore_goal_plan_from_checkpoint(latest) if latest_id else None
        if scoped_manual_delete_has_no_target(goal_plan, constraint):
            raise PlanningBuildPreviewError(
                NO_MATCHING_PLANNED_WORKOUT,
                f"На {constraint['date']} в текущем плане нет тренировки «{sport_label(constraint['sport'])}». "
                "Подтверждение не требуется.",
            )
        application = {"applied_count": 0, "protected_dates": [], "constraints": []}
        if goal_plan and goal_plan.get("daily_plan"):
            updated, application = apply_constraints_to_goal_plan(goal_plan, [constraint])
            if int(application.get("applied_count") or 0) > 0:
                # Issue #529: a scoped constraint can change a day from two
                # parent sessions to one. Stamp while the prior plan is still
                # available so the unchanged survivor keeps its own identity,
                # rather than inheriting the old day-level projection.
                updated = ensure_session_identities(
                    updated,
                    previous_goal_plan=goal_plan,
                )
                updated["plan_revision"] = datetime.now().isoformat()
                updated = with_checkpoint_provenance(
                    updated,
                    source="coach_constraint",
                    parent_checkpoint_id=latest_id,
                )
                checkpoint_data = build_planning_checkpoint(updated)
        normalized_params = {
            "date": constraint["date"],
            "kind": constraint["kind"],
            "source": constraint["source"],
            "note": constraint["note"],
            "sport": constraint["sport"],
            "metadata": constraint["metadata"],
            "plan_id": constraint["plan_id"],
            "session_id": constraint["session_id"],
            "base_checkpoint_id": base_checkpoint_id,
            "cycle_scope": constraint["cycle_scope"], "cycle_id": constraint["cycle_id"],
        }
        preview = {
            "date": constraint["date"],
            "kind": constraint["kind"],
            "sport": constraint["sport"],
            "note": constraint["note"],
            "active_plan_present": bool(goal_plan and goal_plan.get("daily_plan")),
            "active_plan_updated": int(application.get("applied_count") or 0) > 0,
            "applied_count": int(application.get("applied_count") or 0),
            "protected_dates": list(application.get("protected_dates") or []),
        }

    else:
        if action == "retract_plan_constraint":
            constraint_id = int(raw.get("constraint_id") or raw.get("id") or 0)
            constraint = db.get_coach_constraint(constraint_id) if constraint_id else None
            if not constraint or constraint.get("status") != "active":
                raise ValueError("active constraint not found")
            if constraint.get("cycle_scope") != "athlete" and (constraint.get("cycle_scope") != "cycle" or constraint.get("cycle_id") != write_context["cycle_id"]):
                raise PlanningBuildPreviewError("constraint_scope_required", "Уточните принадлежность ограничения.")
            row_sport = str(constraint.get("sport") or "").strip().lower() or None
            requested_sport = normalize_constraint_sport(raw.get("sport"))
            excluded = [row_sport] if row_sport else ([requested_sport] if requested_sport else [])
            the_date = str(constraint.get("date") or "")[:10]
            normalized_params = {
                "constraint_id": constraint_id,
                "date": the_date,
                "sport": requested_sport,
                "exclude_sports": excluded,
                "base_checkpoint_id": base_checkpoint_id,
            }
        else:
            if not base_checkpoint_id:
                raise ValueError("нет активного плана для восстановления")
            the_date = str(raw.get("date") or "").strip()[:10]
            if not the_date:
                raise ValueError("date must be YYYY-MM-DD")
            excluded = [
                normalize_constraint_sport(sport)
                for sport in list(raw.get("exclude_sports") or [])
                if normalize_constraint_sport(sport)
            ]
            normalized_params = {
                "date": the_date,
                "exclude_sports": sorted(set(excluded)),
                "base_checkpoint_id": base_checkpoint_id,
            }

        if actionable:
            recovery = recover_day_after_constraint_retraction(
                db,
                base_checkpoint_id=base_checkpoint_id,
                date=the_date,
                exclude_sports=excluded,
                persist=False,
            )
            checkpoint_data = recovery.pop("_checkpoint_data", None)
            session_id_handoffs = dict(recovery.get("session_id_handoffs") or {})
        else:
            recovery = {
                "changed": False,
                "reason": "no active plan; constraint ledger only",
                "changed_date": the_date,
                "restored_session_ids": [],
                "donor_checkpoint_id": None,
            }
        preview = {
            "date": the_date,
            "exclude_sports": list(excluded),
            "changed": bool(recovery.get("changed")),
            "donor_checkpoint_id": recovery.get("donor_checkpoint_id"),
            "restored_session_ids": list(recovery.get("restored_session_ids") or []),
            "reason": recovery.get("reason"),
        }
        if action == "retract_plan_constraint":
            preview["constraint"] = {
                "id": constraint.get("id"),
                "date": constraint.get("date"),
                "kind": constraint.get("kind"),
                "sport": constraint.get("sport"),
                "note": constraint.get("note"),
            }

    normalized_params["cycle_context"] = write_token(write_context)
    fingerprint = _coach_mutation_fingerprint(action, normalized_params, preview)
    normalized_params["preview_fingerprint"] = fingerprint
    return {
        "is_proposal": True,
        "action": action,
        "params": normalized_params,
        "preview": {**preview, "preview_fingerprint": fingerprint},
        "_checkpoint_data": checkpoint_data,
        "_session_id_handoffs": session_id_handoffs,
    }


@backup_boundary("planning_mutation")
def confirm_coach_constraint_mutation(
    db: Database,
    *,
    action: str,
    params: Mapping[str, Any],
    preview_fingerprint: str,
) -> Dict[str, Any]:
    """Recompute and atomically apply an explicitly approved mutation proposal."""
    proposal = preview_coach_constraint_mutation(db, action=action, params=params)
    actual_fingerprint = str(proposal["preview"].get("preview_fingerprint") or "")
    if not preview_fingerprint or actual_fingerprint != str(preview_fingerprint):
        raise StalePlanningCheckpointError("coach mutation preview is stale")
    normalized = proposal["params"]
    try:
        committed = db.commit_coach_plan_mutation(
            action=action,
            cycle_context=normalized["cycle_context"],
            base_checkpoint_id=int(normalized.get("base_checkpoint_id") or 0),
            checkpoint_data=proposal.get("_checkpoint_data"),
            constraint_payload=normalized if action == "create_plan_constraint" else None,
            constraint_id=normalized.get("constraint_id"),
        )
    except ValueError as exc:
        if "active checkpoint" in str(exc) and "request base" in str(exc):
            raise StalePlanningCheckpointError(str(exc)) from exc
        raise

    saved = committed.get("checkpoint") or {}
    checkpoint_id = int(saved.get("id") or saved.get("checkpoint_id") or 0) or None
    result = {
        "action": action,
        "base_checkpoint_id": int(normalized.get("base_checkpoint_id") or 0),
        "applied_checkpoint_id": checkpoint_id,
        "changed": checkpoint_id is not None or action in {
            "create_plan_constraint",
            "retract_plan_constraint",
        },
    }
    if committed.get("constraint") is not None:
        result["constraint"] = committed["constraint"]
    result.update({key: value for key, value in proposal["preview"].items() if key != "constraint"})
    result["applied_checkpoint_id"] = checkpoint_id
    result["changed"] = bool(
        checkpoint_id
        or action in {"create_plan_constraint", "retract_plan_constraint"}
    )

    if checkpoint_id and action in {"retract_plan_constraint", "repair_plan_day"}:
        preview = proposal["preview"]
        handoffs = dict(proposal.get("_session_id_handoffs") or {})
        if handoffs:
            try:
                _rebind_restored_leg_matches(
                    db,
                    the_date=str(preview.get("date") or "")[:10],
                    pairs=list(handoffs.items()),
                    repair_checkpoint_id=checkpoint_id,
                )
            except Exception as exc:  # append-only evidence must not falsify apply status
                result["warnings"] = [f"plan/fact rebind deferred: {exc}"]
    return result


def _rebind_restored_leg_matches(
    db: Database,
    *,
    the_date: str,
    pairs: List[tuple],
    repair_checkpoint_id: int,
) -> Dict[str, str]:
    """Repoint preserved plan-vs-fact matches onto repaired legs' re-stamped ids.

    Reconciliation binds by ``target_key=session:{id}``; when leg shrinkage
    re-stamps a survivor (#205: a single-session day inherits the DAY identity),
    its historical confirmed matches would dangle and the session would show up
    as «вне плана» again. Each such ledger row gets one NEW immutable revision
    under the new id (``supersedes_match_id`` links the lineage) so user
    confirmations and activity links survive intact — append-only, same
    discipline as the checkpoint tree.
    Returns ``{new_id: old_id}`` for every leg whose matches were rebound.
    """
    import hashlib

    changed = {old: new for old, new in pairs}
    if not changed:
        return {}
    rebindings: Dict[str, str] = {}
    rows = db.get_latest_plan_actual_matches(start_date=the_date, end_date=the_date)
    for row in rows:
        target_key = str(row.get("target_key") or "")
        old_id = target_key.split(":", 1)[-1] if ":" in target_key else target_key
        new_id = changed.get(old_id)
        if not new_id:
            continue
        planned = dict(row.get("planned_snapshot") or {})
        planned["session_id"] = new_id
        evidence = [dict(e) for e in (row.get("evidence") or []) if isinstance(e, Mapping)]
        evidence.append(
            {
                "type": "constraint_repair_rebind",
                "from_session": old_id,
                "to_session": new_id,
                "repair_checkpoint": int(repair_checkpoint_id),
                "note": f"leg re-stamped after constraint retraction ({the_date}); matched activity preserved",
            }
        )
        fingerprint_src = f"repair-rebind:{int(row.get('id') or 0)}:{new_id}:{int(repair_checkpoint_id)}"
        fingerprint = hashlib.sha256(fingerprint_src.encode("utf-8")).hexdigest()
        try:
            db.save_plan_actual_match(
                {
                    "fingerprint": fingerprint,
                    "target_key": f"session:{new_id}",
                    "base_checkpoint_id": int(row.get("base_checkpoint_id") or 0),
                    "session_date": str(row.get("session_date") or the_date)[:10],
                    "match_status": str(row.get("match_status") or "matched"),
                    "match_method": str(row.get("match_method") or "user_confirmed"),
                    "confidence": float(row.get("confidence") or 0.0),
                    "planned_snapshot": planned,
                    "actual_activity_ids": list(row.get("actual_activity_ids") or []),
                    "actual_snapshot": dict(row.get("actual_snapshot") or {}),
                    "evidence": evidence,
                    "rule_version": str(row.get("rule_version") or MATCH_RULE_VERSION),
                    "supersedes_match_id": int(row.get("id") or 0),
                    "session_id": new_id,
                }
            )
        except (ValueError, TypeError):
            continue
        rebindings[new_id] = old_id
    return rebindings


def _same_cycle_checkpoint(db: Database, base: int, target: int) -> bool:
    conn = db._connect()
    try:
        store = PlanningCycleStore(conn)
        owner = store.version_cycle(base)
        return owner is not None and store.version_cycle(target) == owner
    finally:
        conn.close()


def _find_day_donor(
    db: Database,
    base_row: Dict[str, Any],
    the_date: str,
) -> Optional[Dict[str, Any]]:
    """First ancestor above the base whose day carried >=1 executable session."""
    seen = {int(base_row.get("id") or 0)}
    cursor_id = _coerce_base_parent(base_row)
    while cursor_id is not None and cursor_id not in seen:
        seen.add(cursor_id)
        if not _same_cycle_checkpoint(db, base_row["id"], cursor_id):
            return None
        candidate = db.get_planning_checkpoint(cursor_id)
        if not isinstance(candidate, dict) or not candidate.get("goal_plan_snapshot"):
            return None
        plan = restore_goal_plan_from_checkpoint(candidate)
        if plan is not None:
            idx = _goal_plan_day_index(plan, the_date)
            if idx is not None and _template_executable_legs(plan["session_templates"][idx]):  # type: ignore[arg-type]
                return candidate
        cursor_id = _coerce_base_parent(candidate)
    return None


def _coerce_base_parent(checkpoint_row: Optional[Dict[str, Any]]) -> Optional[int]:
    if not isinstance(checkpoint_row, dict):
        return None
    try:
        value = checkpoint_row.get("checkpoint_parent_id")
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _float_total(session: Dict[str, Any]) -> float:
    try:
        return float(session.get("total_tss") or 0.0)
    except (TypeError, ValueError):
        return 0.0
