"""Headless composition of the versioned daily decision snapshot."""
from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from math import isfinite
from typing import Any, Mapping, Sequence

from api.briefing_settings import get_briefing_frequency, is_quiet_day
from api.operational_state import build_operational_state
from api.planning_service import reconciliation_at
from api.readiness_snapshot import build_readiness_snapshot
from api.recovery_replan_loop import run_recovery_replan_loop
from api.session_feedback import (
    feedback_from_today_evidence,
    project_predictions_with_evaluations,
)
from api.session_quality_forecast import _forecast_lifecycle_reason
from data.database import Database
from services.planning_cycles import current_plan_snapshot, actionable
from utils.athlete_time import athlete_local_date
from models.planning_build_confirmation import PlanningBuildPreviewError
from models.planning_checkpoints import (
    restore_goal_plan_from_checkpoint,
    summarize_checkpoint_provenance,
)
from models.readiness_conflicts import (
    ROLE_LABELS_RU, READINESS_CONFLICT_RULE_VERSION, RECOVERY_EVIDENCE_COMPATIBLE_RULE_VERSIONS,
)
from models.plan_actual_reconciliation import iter_parent_sessions
from models.today_decision_story import compose_today_decision_story
from services.swim_calendar import read_calendar
from services.session_projection import (
    session_projection_at, session_projection_from_reconciliation,
    session_projection_revision_heads,
)

TODAY_SNAPSHOT_VERSION = "today_decision_snapshot_v2"

_KEY_ROLES = {"quality", "long"}
_ACTIVE_PROPOSAL_STATUSES = {"pending", "applying"}
_HANDLED_PROPOSAL_STATUSES = {"approved", "rejected", "rolled_back"}
_FORECAST_HORIZON_DAYS = 7

_NO_PLAN_REASON = (
    "Нет активного плана — контуру не с чем сверять готовность. "
    "Построй план, и экран оживёт."
)


def _device_sync_hint(
    checkpoint: Mapping[str, Any] | None,
    as_of: str,
    deliveries: Sequence[Mapping[str, Any]],
) -> dict[str, str] | None:
    """Напоминание синхронизировать устройство (#397).

    План на сегодня был перепланирован сегодня (recovery_replan) — доставка в
    Intervals.icu прошла, но на устройство Garmin воркаут попадает только после
    синка часов. Возвращаем подсказку только когда переплан свежий И успешно
    доставлен именно на сегодня (review P1/P2) — иначе синк не принесёт
    обновлённую тренировку.
    """
    if not isinstance(checkpoint, dict):
        return None
    source = str(checkpoint.get("checkpoint_source") or "").strip().lower()
    # #411 review P2: перенос сессии тоже меняет план на сегодня (checkpoint
    # recovery_replan_transfer) — подсказка синка должна срабатывать и для него.
    if source not in {"recovery_replan", "recovery_replan_transfer"}:
        return None
    created_at = str(checkpoint.get("created_at") or "").strip()
    try:
        checkpoint_created_at = datetime.fromisoformat(created_at.replace(" ", "T"))
        if checkpoint_created_at.tzinfo is None:
            checkpoint_created_at = checkpoint_created_at.replace(tzinfo=timezone.utc)
        checkpoint_local_date = athlete_local_date(checkpoint_created_at).isoformat()
    except (TypeError, ValueError):
        return None
    checkpoint_id = checkpoint.get("id")
    if (
        checkpoint_id is None
        or not created_at
        or checkpoint_local_date != str(as_of)[:10]
    ):
        return None
    delivery = next(
        (
            item
            for item in deliveries
            if item.get("checkpoint_id") == int(checkpoint_id)
            and str(as_of)[:10]
            in [str(value) for value in (item.get("dates") or [])]
            and str(item.get("status") or "") == "success"
        ),
        None,
    )
    if delivery is None:
        return None
    return {
        "reason": "recovery_replan",
        "at": created_at,
        "delivered_at": delivery.get("created_at"),
    }


def build_today_decision_snapshot(
    db: Database,
    *,
    demo: bool = False,
    today: date | None = None,
) -> dict[str, Any]:
    """Build one fail-open daily snapshot without delegating decisions to a UI."""
    generated_at_utc = datetime.now(timezone.utc).replace(microsecond=0)
    generated_at = generated_at_utc.isoformat()
    cycle_context, selected_checkpoint = current_plan_snapshot(db)
    checkpoint = selected_checkpoint if actionable(cycle_context) else None
    goal_plan = restore_goal_plan_from_checkpoint(checkpoint) if checkpoint else None
    loop_result = _run_loop(db, today=today)
    report = dict(loop_result.get("readiness_conflicts") or {})
    if checkpoint is None:
        report.update(evaluated_sessions=[], conflicts=[])
        loop_result = {**loop_result, "proposal": None}

    fallback_date = (today or athlete_local_date()).isoformat()
    as_of = str(report.get("as_of") or fallback_date)[:10]
    snapshot, readiness_error = _readiness_snapshot(db, as_of=date.fromisoformat(as_of))
    readiness = _project_readiness(snapshot)
    session = _day_session(report, goal_plan, as_of)
    proposal = _resolve_proposal(db, loop_result, checkpoint)
    forecast = _resolve_forecast(db, loop_result, checkpoint, goal_plan, as_of)
    shared_reconciliation: dict[str, Any] = {}
    yesterday = _yesterday_reconciliation(
        db, as_of, checkpoint is not None, reconciliation_out=shared_reconciliation,
        story_session_ids=day_parent_session_ids(goal_plan, as_of)
    )
    authored_swim = _authored_swim_for_day(
        db, checkpoint, goal_plan, as_of, reconciliation=shared_reconciliation,
    )
    feedback = _feedback_block(
        db,
        yesterday=yesterday,
        current_day={
            "status": yesterday.get("status"),
            "rows": yesterday.get("current_day_rows") or [],
        },
        goal_plan=goal_plan,
        forecast=forecast,
        now_utc=generated_at_utc,
        as_of=as_of,
    )
    state, reason, primary_action = _resolve_state(
        checkpoint=checkpoint,
        report=report,
        outcome=loop_result.get("outcome"),
        proposal=proposal,
        readiness_error=readiness_error,
    )
    gate = _project_gate(loop_result, report)
    decision_story = build_today_decision_story_from_sources(
        db,
        as_of=as_of,
        session_id=(session or {}).get("session_id"),
        session_ids=day_parent_session_ids(goal_plan, as_of),
        reconciliation_snapshot=shared_reconciliation,
        readiness=snapshot,
        subjective_wellness=snapshot.get("subjective_wellness"),
        primary_action=primary_action,
        expected_checkpoint_id=checkpoint.get("id") if checkpoint else None,
        rule_versions={
            "readiness": snapshot.get("rule_version"),
            "gate": report.get("rule_version"),
        },
    )

    has_data = checkpoint is not None or readiness is not None
    checkpoint_provenance = summarize_checkpoint_provenance(checkpoint)
    active_proposal = (
        proposal.get("proposal")
        if proposal.get("relation") == "current"
        and (proposal.get("proposal") or {}).get("status") in _ACTIVE_PROPOSAL_STATUSES
        else None
    )
    briefing = {
        "frequency": get_briefing_frequency(db),
        "is_quiet_day": is_quiet_day(gate, proposal.get("proposal")
            if (proposal.get("proposal") or {}).get("status") in _ACTIVE_PROPOSAL_STATUSES else None),
    }
    authored_review = report.get("authored_swim_review") or {}
    review_dates = authored_review.get("dates") if checkpoint and authored_review.get("checkpoint_id") == checkpoint.get("id") else None
    return {
        "snapshot_version": TODAY_SNAPSHOT_VERSION,
        "cycle_context": cycle_context,
        "has_plan": selected_checkpoint is not None,
        "has_actionable_plan": checkpoint is not None,
        "date": as_of,
        "state": state,
        "reason": reason,
        "primary_action": primary_action,
        "decision_story": decision_story,
        "readiness": readiness,
        "readiness_source": "canonical_snapshot",
        "subjective_wellness": snapshot.get("subjective_wellness"),
        "session": session,
        **({"authored_swim": authored_swim} if authored_swim else {}),
        **({"authored_swim_review_dates": review_dates} if review_dates else {}),
        "device_sync_hint": _device_sync_hint(
            checkpoint, as_of, db.get_approved_recovery_replan_deliveries()
        ),
        "gate": gate,
        "briefing": briefing,
        "proposal": proposal,
        "forecast": forecast,
        "pending_proposal": active_proposal,
        "yesterday": yesterday,
        "feedback": feedback,
        "loop_outcome": loop_result.get("outcome"),
        "provenance": {
            "generated_at": generated_at,
            "as_of": as_of,
            "checkpoint": {
                "id": _checkpoint_id(checkpoint),
                "created_at": (checkpoint or {}).get("created_at"),
                "source": (checkpoint_provenance or {}).get("source"),
            },
            "readiness": {
                "source": "canonical_snapshot",
                "computed_at": snapshot.get("computed_at") if snapshot else None,
                "error": readiness_error,
            },
            "gate": {
                "decision_id": (loop_result.get("decision") or {}).get("id"),
                "fingerprint": (loop_result.get("decision") or {}).get("fingerprint"),
            },
            "forecast": {
                "prediction_id": (forecast.get("prediction") or {}).get("id"),
                "rule_version": (forecast.get("prediction") or {}).get("rule_version"),
            },
            "reconciliation": {
                "rule_version": yesterday.get("rule_version"),
                "base_checkpoint_id": yesterday.get("base_checkpoint_id"),
            },
            "feedback": {
                "rule_version": feedback.get("rule_version"),
                "status": feedback.get("status"),
            },
        },
        "operational_state": build_operational_state(
            db,
            demo=demo,
            has_data=has_data,
            latest_data_at=as_of if has_data else None,
            stale_after_days=2,
        ),
    }


def _feedback_block(
    db: Database,
    *,
    yesterday: Mapping[str, Any],
    current_day: Mapping[str, Any],
    goal_plan: Mapping[str, Any] | None,
    forecast: Mapping[str, Any],
    now_utc: datetime,
    as_of: str,
) -> dict[str, Any]:
    prediction = forecast.get("prediction")
    forecasts = [dict(prediction)] if isinstance(prediction, Mapping) else []
    try:
        return feedback_from_today_evidence(
            db,
            yesterday=yesterday,
            current_day=current_day,
            goal_plan=goal_plan,
            forecasts=forecasts,
            now_utc=now_utc,
            as_of=as_of,
        )
    except Exception as exc:  # feedback must not take down the daily decision shell
        return {
            "status": "unavailable",
            "reason": str(exc),
            "rule_version": None,
            "prompts": [],
            "primary": None,
            "metrics": {},
        }


def build_readonly_today_decision_story(
    db: Database, *, as_of: date, readiness: Mapping[str, Any],
) -> dict[str, Any]:
    """Overview projects the same gate without publishing recovery events/proposals.

    A pending card is reviewable only on the persisted current evidence head,
    matching the freshly evaluated report; otherwise route to Today to evaluate.
    No caller of this read path may run the write-capable recovery loop.
    """
    from api import recovery_replan_loop as loop

    anchor = as_of.isoformat()
    try:
        context, selected = current_plan_snapshot(db)
        checkpoint = selected if actionable(context) else None
        if checkpoint is None:
            return compose_today_decision_story(
                as_of=anchor, session_projection=None, readiness=readiness,
                subjective_wellness=readiness.get("subjective_wellness"),
                primary_action={"kind": "open_planning", "enabled": True, "reason": _NO_PLAN_REASON},
                rule_versions={"readiness": readiness.get("rule_version")},
            )
        checkpoint_id = _checkpoint_id(checkpoint)
        if checkpoint_id is None:
            raise ValueError("Missing checkpoint identity")
        goal_plan = restore_goal_plan_from_checkpoint(checkpoint)
        if not isinstance(goal_plan, Mapping) or not goal_plan:
            raise ValueError("Selected plan could not be restored")
        report = loop.build_readiness_conflict_report(db, today=as_of, checkpoint=checkpoint)
        if str(report.get("as_of") or "")[:10] != anchor:
            raise ValueError("Recovery report belongs to another day")
        outcome = loop._outcome(report)
        fingerprint = loop._fingerprint(report, checkpoint_id)
        head = db.get_recovery_evidence_head(checkpoint_id)
        comparable = bool(head and head["fingerprint"] == fingerprint and head["outcome"] == outcome)
        linked = db.get_coach_proposal(head["proposal_id"]) if comparable and head and head.get("proposal_id") else None
        loop_result = {
            "outcome": outcome,
            "decision": {"fingerprint": fingerprint, "plan_checkpoint_id": checkpoint_id},
            "evidence_revision": head["revision"] if comparable and head else None,
            "proposal": linked,
            "proposal_gap": "No evaluation of the current evidence" if not comparable else None,
        }
        proposal = _resolve_proposal(db, loop_result, checkpoint)
        _state, _reason, action = _resolve_state(
            checkpoint=checkpoint, report=report, outcome=outcome,
            proposal=proposal, readiness_error=None if readiness else "Снимок готовности недоступен.",
        )
        session = _day_session(report, goal_plan, anchor)
        story = build_today_decision_story_from_sources(
            db, as_of=anchor, session_id=(session or {}).get("session_id"),
            session_ids=day_parent_session_ids(goal_plan, anchor),
            readiness=readiness, subjective_wellness=readiness.get("subjective_wellness"),
            primary_action=action, expected_checkpoint_id=checkpoint_id,
            rule_versions={"readiness": readiness.get("rule_version"), "gate": report.get("rule_version")},
        )
        # Do not publish an action composed across changed proposal/evidence or
        # planning selection boundaries. Display the frozen explanation only
        # when the relevant identity is still current.
        if (db.get_recovery_evidence_head(checkpoint_id) != head
                or _checkpoint_id(db.get_current_planning_checkpoint()) != checkpoint_id
                or _resolve_proposal(db, loop_result, checkpoint) != proposal):
            raise ValueError("Recovery or plan evidence changed during read")
        return story
    except Exception:
        return compose_today_decision_story(
            as_of=anchor, session_projection=None, readiness=readiness,
            subjective_wellness=readiness.get("subjective_wellness"),
            primary_action={"kind": "inspect_evidence", "enabled": True,
                            "reason": "Не удалось подтвердить актуальное решение. Откройте Сегодня для проверки."},
            rule_versions={"readiness": readiness.get("rule_version")},
        )


def build_today_decision_story_from_sources(
    db: Database,
    *,
    as_of: str,
    session_id: Any,
    readiness: Mapping[str, Any] | None,
    subjective_wellness: Mapping[str, Any] | None,
    primary_action: Mapping[str, Any] | None,
    expected_checkpoint_id: Any = None,
    session_ids: Sequence[str] | None = None,
    reconciliation_snapshot: Mapping[str, Any] | None = None,
    rule_versions: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Read the local session projection and compose the shared story.

    This adapter is provider-free and read-only. It does not run the recovery
    loop; callers remain responsible for supplying the action already chosen
    by their own lifecycle.
    """
    if session_ids is not None:
        return _build_parent_story_from_sources(
            db, as_of=as_of, session_ids=session_ids, readiness=readiness,
            subjective_wellness=subjective_wellness, primary_action=primary_action,
            expected_checkpoint_id=expected_checkpoint_id, rule_versions=rule_versions,
            reconciliation_snapshot=reconciliation_snapshot,
        )
    projection = None
    if session_id:
        try:
            projection = session_projection_at(
                db, session_id=str(session_id), as_of=as_of, weeks=1
            )
        except Exception:
            projection = {
                "session_id": str(session_id),
                "projection_status": "data_gap",
                "fact": {"completion_status": "not_observed"},
            }
        evidence_revision = (
            projection.get("evidence_revision")
            if isinstance(projection, Mapping)
            else None
        )
        actual_checkpoint_id = (
            evidence_revision.get("planning_checkpoint_id")
            if isinstance(evidence_revision, Mapping)
            else None
        )
        if (
            expected_checkpoint_id is not None
            and actual_checkpoint_id != expected_checkpoint_id
        ):
            # The projection path may observe a checkpoint created after the
            # caller froze its plan/action context. Do not combine evidence
            # from those two boundaries.
            projection = {
                "session_id": str(session_id),
                "projection_status": "data_gap",
                "evidence_revision": {
                    "planning_checkpoint_id": actual_checkpoint_id,
                    "as_of": as_of,
                },
                "fact": {"completion_status": "not_observed"},
            }
    versions = dict(rule_versions or {})
    versions["story"] = "today_decision_story_v1"
    evidence_revision = (projection or {}).get("evidence_revision")
    versions["session"] = (
        evidence_revision.get("reconciliation_rule_version")
        if isinstance(evidence_revision, Mapping)
        else None
    )
    return compose_today_decision_story(
        as_of=as_of,
        session_projection=projection,
        readiness=readiness,
        subjective_wellness=subjective_wellness,
        primary_action=primary_action,
        rule_versions=versions,
    )


def day_parent_session_ids(goal_plan: Mapping[str, Any] | None, as_of: str) -> list[str]:
    """Read executable parents from the caller's frozen plan, never day buckets/legs."""
    return [str(entry["session"]["session_id"])
            for entry in iter_parent_sessions((goal_plan or {}).get("session_templates") or [])
            if entry["date"] == as_of]


def _build_parent_story_from_sources(
    db: Database, *, as_of: str, session_ids: Sequence[str],
    readiness: Mapping[str, Any] | None,
    subjective_wellness: Mapping[str, Any] | None,
    primary_action: Mapping[str, Any] | None,
    expected_checkpoint_id: Any,
    rule_versions: Mapping[str, Any] | None,
    reconciliation_snapshot: Mapping[str, Any] | None,
) -> dict[str, Any]:
    projections = []
    snapshot = reconciliation_snapshot
    if session_ids and snapshot is None:
        try:
            heads = session_projection_revision_heads(db, list(session_ids))
            snapshot = dict(reconciliation_at(db, weeks=1, as_of=as_of, include_provider=False))
            snapshot["_story_revision_heads"] = heads
        except Exception:
            pass  # each requested parent remains an explicit failed read
    frozen_heads = (snapshot or {}).get("_story_revision_heads") or {}
    current_heads = session_projection_revision_heads(db, list(session_ids))
    for sid in session_ids:
        projection = None
        if (snapshot is not None and frozen_heads.get(sid) is not None
                and frozen_heads.get(sid) == current_heads.get(sid)):
            try:
                projection = session_projection_from_reconciliation(db, snapshot, session_id=sid)
            except Exception:
                pass
        revision = (projection or {}).get("evidence_revision")
        observed_checkpoint = revision.get("planning_checkpoint_id") if isinstance(revision, Mapping) else None
        if projection is None or (expected_checkpoint_id is not None and observed_checkpoint != expected_checkpoint_id):
            projection = {
                "session_id": sid, "projection_status": "data_gap",
                "evidence_revision": {"as_of": as_of, "planning_checkpoint_id": observed_checkpoint},
                "fact": {"completion_status": "not_observed"},
            }
        projections.append(projection)
    final_heads = session_projection_revision_heads(db, list(session_ids))
    for index, sid in enumerate(session_ids):
        if frozen_heads.get(sid) is None or frozen_heads.get(sid) != final_heads.get(sid):
            projections[index] = {"session_id": sid, "projection_status": "data_gap",
                                  "evidence_revision": {"as_of": as_of},
                                  "fact": {"completion_status": "not_observed"}}
    # The service reads revision metadata separately; reject a changed plan boundary.
    if projections and expected_checkpoint_id is not None:
        try:
            unchanged = (db.get_current_planning_checkpoint() or {}).get("id") == expected_checkpoint_id
        except Exception:
            unchanged = False
        if not unchanged:
            projections = [{"session_id": sid, "projection_status": "data_gap",
                            "fact": {"completion_status": "not_observed"}}
                           for sid in session_ids]
    versions = dict(rule_versions or {})
    versions["session"] = (snapshot or {}).get("rule_version")
    return compose_today_decision_story(
        as_of=as_of, session_projection=None, session_projections=projections,
        readiness=readiness, subjective_wellness=subjective_wellness,
        primary_action=primary_action, rule_versions=versions,
    )


def _latest_checkpoint(db: Database) -> dict[str, Any] | None:
    try:
        checkpoint = db.get_current_planning_checkpoint()
    except Exception:
        return None
    return checkpoint if isinstance(checkpoint, dict) and checkpoint.get("id") else None


def _checkpoint_id(checkpoint: Mapping[str, Any] | None) -> int | None:
    try:
        return int((checkpoint or {}).get("id"))
    except (TypeError, ValueError):
        return None


def _run_loop(db: Database, *, today: date | None = None) -> dict[str, Any]:
    try:
        return run_recovery_replan_loop(db, today=today)
    except Exception as exc:  # the daily shell must survive a contour outage
        return {
            "outcome": None,
            "decision": None,
            "proposal": None,
            "proposal_gap": None,
            "session_quality_forecast": None,
            "session_quality_forecast_error": None,
            "readiness_conflicts": {
                "data_gap": True,
                "reason": f"Контур недоступен: {exc}",
            },
        }


def _readiness_snapshot(
    db: Database, *, as_of: date,
) -> tuple[dict[str, Any], str | None]:
    try:
        value = build_readiness_snapshot(db, as_of=as_of, prefer_persisted_load=True)
    except Exception as exc:
        return {}, str(exc)
    return (dict(value), None) if isinstance(value, Mapping) else ({}, "invalid snapshot")


def _project_readiness(snapshot: Mapping[str, Any]) -> dict[str, Any] | None:
    if not isinstance(snapshot, Mapping) or snapshot.get("score") is None:
        return None
    return {
        # Legacy descriptive channel: unchanged semantics.
        "score": snapshot.get("score"),
        "status": snapshot.get("status"),
        "confidence": snapshot.get("confidence"),
        "computed_at": snapshot.get("computed_at"),
        "source_completeness": snapshot.get("source_completeness"),
        "drivers": list(snapshot.get("drivers") or []),
        "factors": list(snapshot.get("factors") or []),
        "missing_inputs": list(snapshot.get("missing_inputs") or []),
        "tsb": snapshot.get("tsb"),
        "stale": bool(snapshot.get("stale")),
        "reason": snapshot.get("reason"),
        # Issue #557: additive freshness/intervention channel. The browser only
        # renders these server-owned values, it never derives them itself.
        "is_provisional": bool(snapshot.get("is_provisional")),
        "freshness": snapshot.get("freshness"),
        "intervention_score": snapshot.get("intervention_score"),
        "intervention_confidence": snapshot.get("intervention_confidence"),
        "eligible_inputs": list(snapshot.get("eligible_inputs") or []),
        "ineligible_inputs": list(snapshot.get("ineligible_inputs") or []),
        "intervention_blocked_reason": snapshot.get("intervention_blocked_reason"),
    }


def _resolve_state(
    *,
    checkpoint: Mapping[str, Any] | None,
    report: Mapping[str, Any],
    outcome: Any,
    proposal: Mapping[str, Any],
    readiness_error: str | None,
) -> tuple[str, str, dict[str, Any]]:
    report_reason = str(report.get("reason") or "")
    relation = str(proposal.get("relation") or "none")
    proposal_status = str((proposal.get("proposal") or {}).get("status") or "")

    if checkpoint is None:
        state = "no_plan"
        reason = _NO_PLAN_REASON
        action = "open_planning"
    elif report.get("data_gap") or readiness_error:
        state = "data_gap"
        reason = report_reason or (
            f"Снимок готовности недоступен: {readiness_error}"
            if readiness_error
            else "Недостаточно данных о восстановлении."
        )
        reason = f"{reason.rstrip('. ')}. Синхронизируйте данные или дождитесь их появления."
        action = "sync_or_wait"
    elif relation == "current":
        state = "conflict_actionable"
        reason = report_reason or "Есть актуальное предложение по корректировке нагрузки."
        action = "review_proposal"
    elif relation == "stale":
        state = "conflict_unactionable"
        reason = "Предложение относится к прежней ревизии. Проверьте текущее решение."
        action = "inspect_evidence"
    elif outcome not in {"conflict", "silence"}:
        state = "conflict_unactionable"
        reason = "Не удалось подтвердить актуальное решение. Проверьте данные на Сегодня."
        action = "inspect_evidence"
    elif outcome == "conflict":
        if relation == "resolved" and proposal_status in _HANDLED_PROPOSAL_STATUSES:
            state = "silence"
            reason = report_reason
            action = "follow_plan"
        else:
            state = "conflict_unactionable"
            reason = report_reason or "Конфликт обнаружен, но безопасного предложения нет."
            action = "inspect_evidence"
    else:
        state = "silence"
        reason = report_reason
        action = "follow_plan"
    result = {"kind": action, "enabled": True, "reason": reason}
    if action == "review_proposal":
        item = proposal.get("proposal") or {}
        params = item.get("params") or {}
        result["proposal_ref"] = {
            "id": item.get("id"), "checkpoint_id": proposal.get("active_checkpoint_id"),
            "evidence_fingerprint": params.get("evidence_fingerprint"),
            "evidence_revision": params.get("evidence_revision"),
        }
    return state, reason, result


def _project_gate(
    loop_result: Mapping[str, Any],
    report: Mapping[str, Any],
) -> dict[str, Any]:
    decision = loop_result.get("decision") if isinstance(loop_result.get("decision"), Mapping) else {}
    return {
        "outcome": loop_result.get("outcome"),
        "reason": report.get("reason"),
        "data_gap": bool(report.get("data_gap")),
        "silence": bool(report.get("silence")),
        "conflicts": list(report.get("conflicts") or []),
        "sessions_evaluated": list(report.get("sessions_evaluated") or []),
        "readiness": report.get("readiness"),
        "proposal_gap": loop_result.get("proposal_gap"),
        "decision": {
            "id": decision.get("id"),
            "fingerprint": decision.get("fingerprint"),
            "plan_checkpoint_id": decision.get("plan_checkpoint_id"),
        },
        "forecast_error": loop_result.get("session_quality_forecast_error"),
    }


def _resolve_proposal(
    db: Database,
    loop_result: Mapping[str, Any],
    checkpoint: Mapping[str, Any] | None,
) -> dict[str, Any]:
    active_checkpoint_id = _checkpoint_id(checkpoint)
    try:
        proposals = db.get_coach_proposals(days=36500, limit=500)
    except Exception as exc:
        return {
            "relation": "unavailable",
            "proposal": None,
            "base_checkpoint_id": None,
            "active_checkpoint_id": active_checkpoint_id,
            "reason": str(exc),
        }
    recovery = [
        item
        for item in proposals
        if isinstance(item, Mapping)
        and (item.get("action") == "recovery_replan" or item.get("source") == "recovery_replan")
    ]
    active = [item for item in recovery if item.get("status") in _ACTIVE_PROPOSAL_STATUSES]
    current = next(
        (
            item
            for item in active
            if active_checkpoint_id is not None
            and _coerce_int((item.get("params") or {}).get("base_checkpoint_id")) == active_checkpoint_id
        ),
        None,
    )
    # A card on the same checkpoint can still be stale (readiness revision,
    # outcome or rule changes). The publishing loop and read-only projection
    # both provide the evaluated fingerprint and durable revision. Data-gap
    # never enables the card, but keeps it inspectable as historical evidence.
    decision = loop_result.get("decision") or {}
    try:
        head = (db.get_recovery_evidence_head(active_checkpoint_id)
                if active_checkpoint_id is not None and loop_result.get("outcome") == "conflict" else None)
    except Exception:
        head = None

    def matches_evidence(item: Mapping[str, Any]) -> bool:
        params = item.get("params") or {}
        return bool(
            loop_result.get("outcome") == "conflict"
            and head is not None
            and head.get("outcome") == "conflict"
            and head.get("fingerprint") == decision.get("fingerprint")
            and head.get("revision") == loop_result.get("evidence_revision")
            and head.get("proposal_id") == item.get("id")
            and active_checkpoint_id is not None
            and decision.get("plan_checkpoint_id") == active_checkpoint_id
            and _coerce_int(params.get("base_checkpoint_id")) == active_checkpoint_id
            and params.get("rule_version") in (READINESS_CONFLICT_RULE_VERSION, *RECOVERY_EVIDENCE_COMPATIBLE_RULE_VERSIONS)
            and decision.get("fingerprint")
            and params.get("evidence_fingerprint") == decision.get("fingerprint")
            and type(loop_result.get("evidence_revision")) is int
            and params.get("evidence_revision") == loop_result.get("evidence_revision")
        )
    valid = next((item for item in active if matches_evidence(item)), None)
    if valid or (current and loop_result.get("outcome") == "data_gap"):
        return _proposal_block("current", valid or current, active_checkpoint_id, "active checkpoint/evidence")

    stale = next(iter(active), None)
    loop_proposal = loop_result.get("proposal")
    if (isinstance(loop_proposal, Mapping) and loop_proposal.get("status") not in _ACTIVE_PROPOSAL_STATUSES
            and (matches_evidence(loop_proposal)
                 or loop_proposal.get("status") not in _HANDLED_PROPOSAL_STATUSES)):
        return _proposal_block(
            "resolved",
            dict(loop_proposal),
            active_checkpoint_id,
            "proposal lifecycle is terminal",
        )
    if stale:
        return _proposal_block(
            "stale",
            stale,
            active_checkpoint_id,
            "proposal belongs to another planning checkpoint or evidence revision",
        )
    return {
        "relation": "none",
        "proposal": None,
        "base_checkpoint_id": None,
        "active_checkpoint_id": active_checkpoint_id,
        "reason": loop_result.get("proposal_gap") or "no proposal",
    }


def _proposal_block(
    relation: str,
    proposal: Mapping[str, Any],
    active_checkpoint_id: int | None,
    reason: str,
) -> dict[str, Any]:
    return {
        "relation": relation,
        "proposal": dict(proposal),
        "base_checkpoint_id": _coerce_int((proposal.get("params") or {}).get("base_checkpoint_id")),
        "active_checkpoint_id": active_checkpoint_id,
        "reason": reason,
    }


def _resolve_forecast(
    db: Database,
    loop_result: Mapping[str, Any],
    checkpoint: Mapping[str, Any] | None,
    goal_plan: Mapping[str, Any] | None,
    as_of: str,
) -> dict[str, Any]:
    active_checkpoint_id = _checkpoint_id(checkpoint)
    try:
        anchor = date.fromisoformat(as_of)
    except ValueError:
        anchor = athlete_local_date()
    end = anchor + timedelta(days=_FORECAST_HORIZON_DAYS)
    try:
        rows = db.get_session_quality_predictions(days=36500, limit=1000)
    except Exception as exc:
        return _forecast_block(None, "unavailable", None, error=str(exc))
    candidates = [
        row
        for row in rows
        if isinstance(row, Mapping)
        and _date_in_range(row.get("target_date"), anchor, end)
    ]
    try:
        relevant = [
            row
            for row in project_predictions_with_evaluations(db, candidates)
            if row.get("status") == "pending"
        ]
    except Exception as exc:
        return _forecast_block(None, "unavailable", None, error=str(exc))

    plan_cache: dict[int, Mapping[str, Any] | None] = {}
    lifecycle_cache: dict[str, str | None] = {}

    def lifecycle_reason(row: Mapping[str, Any]) -> str | None:
        checkpoint_id = _coerce_int(row.get("plan_checkpoint_id"))
        if checkpoint_id is None:
            return None
        if checkpoint_id == active_checkpoint_id:
            candidate_plan = goal_plan
        elif checkpoint_id not in plan_cache:
            try:
                historical_checkpoint = db.get_planning_checkpoint(checkpoint_id)
                plan_cache[checkpoint_id] = restore_goal_plan_from_checkpoint(
                    historical_checkpoint
                )
            except Exception:
                plan_cache[checkpoint_id] = None
            candidate_plan = plan_cache[checkpoint_id]
        else:
            candidate_plan = plan_cache[checkpoint_id]
        session_id = _forecast_session_id(row, candidate_plan)
        if not session_id:
            return None
        if session_id in lifecycle_cache:
            return lifecycle_cache[session_id]
        reason = _forecast_lifecycle_reason(
            db,
            {"session_id": session_id},
            now_utc=datetime.now(timezone.utc),
        )
        lifecycle_cache[session_id] = reason
        return reason

    relevant = [row for row in relevant if lifecycle_reason(row) is None]
    current = [
        row for row in relevant if _coerce_int(row.get("plan_checkpoint_id")) == active_checkpoint_id
    ]
    pool = current or relevant
    prediction = min(pool, key=_forecast_sort_key) if pool else None
    if prediction is None:
        loop_prediction = (loop_result.get("session_quality_forecast") or {}).get("prediction")
        if isinstance(loop_prediction, Mapping):
            if loop_prediction.get("id") is not None:
                try:
                    projected_loop = project_predictions_with_evaluations(db, [loop_prediction])
                except Exception:
                    projected_loop = []
                loop_candidate = projected_loop[0] if projected_loop else None
            else:
                loop_candidate = loop_prediction
            if isinstance(loop_candidate, Mapping) and (
                loop_candidate.get("status", "pending") == "pending"
                and lifecycle_reason(loop_candidate) is None
            ):
                prediction = dict(loop_candidate)
    if prediction is None:
        return _forecast_block(
            None,
            "none",
            None,
            error=loop_result.get("session_quality_forecast_error"),
        )
    relation = (
        "current_checkpoint"
        if _coerce_int(prediction.get("plan_checkpoint_id")) == active_checkpoint_id
        else "stale_checkpoint"
    )
    session_id = _forecast_session_id(prediction, goal_plan) if relation == "current_checkpoint" else None
    return _forecast_block(
        dict(prediction),
        relation,
        session_id,
        error=loop_result.get("session_quality_forecast_error"),
    )


def _forecast_sort_key(row: Mapping[str, Any]) -> tuple[str, int, str, int]:
    """Nearest target first, latest immutable revision first within that target."""
    return (
        str(row.get("target_date") or "9999-12-31")[:10],
        -_timestamp_rank(row.get("created_at")),
        str(row.get("target_key") or ""),
        -int(row.get("id") or 0),
    )


def _timestamp_rank(value: Any) -> int:
    try:
        parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return 0
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return int(parsed.timestamp())


def _forecast_block(
    prediction: dict[str, Any] | None,
    relation: str,
    session_id: str | None,
    *,
    error: Any = None,
) -> dict[str, Any]:
    return {
        "mode": "shadow",
        "affects_decision": False,
        "relation": relation,
        "prediction": prediction,
        "session_id": session_id,
        "target_time_provenance": "date_only",
        "prestart_status": "unverified_date_only" if prediction else "not_applicable",
        "error": str(error) if error else None,
    }


def _forecast_session_id(
    prediction: Mapping[str, Any],
    goal_plan: Mapping[str, Any] | None,
) -> str | None:
    planned = prediction.get("planned_session")
    if isinstance(planned, Mapping) and planned.get("session_id"):
        return str(planned.get("session_id") or "") or None
    inputs = prediction.get("inputs")
    input_session = inputs.get("planned_session") if isinstance(inputs, Mapping) else None
    if isinstance(input_session, Mapping) and input_session.get("session_id"):
        return str(input_session.get("session_id") or "") or None
    index = _coerce_int(prediction.get("plan_session_index"))
    templates = list((goal_plan or {}).get("session_templates") or [])
    if index is None or index < 0 or index >= len(templates):
        return None
    template = templates[index]
    return str(template.get("session_id") or "") or None if isinstance(template, Mapping) else None


def _date_in_range(value: Any, start: date, end: date) -> bool:
    try:
        candidate = date.fromisoformat(str(value)[:10])
    except ValueError:
        return False
    return start <= candidate <= end


def _yesterday_reconciliation(
    db: Database,
    as_of: str,
    has_plan: bool,
    *, reconciliation_out: dict[str, Any] | None = None,
    story_session_ids: Sequence[str] = (),
) -> dict[str, Any]:
    try:
        anchor = date.fromisoformat(as_of)
    except ValueError:
        anchor = athlete_local_date()
    target = anchor - timedelta(days=1)
    empty = _empty_yesterday(target)
    if not has_plan:
        return empty
    try:
        heads = (session_projection_revision_heads(db, list(story_session_ids))
                 if reconciliation_out is not None else {})
        payload = reconciliation_at(
            db,
            weeks=1,
            as_of=anchor,
            include_provider=False,
            include_calendar=True,
        )
    except Exception as exc:
        return {**empty, "status": "unavailable", "reason": str(exc)}
    if reconciliation_out is not None:
        reconciliation_out.update(payload)
        reconciliation_out["_story_revision_heads"] = heads
    if not payload.get("has_plan"):
        return empty
    target_text = target.isoformat()
    all_rows = [
        dict(row)
        for row in payload.get("rows") or []
        if isinstance(row, Mapping)
    ]
    rows = [row for row in all_rows if str(row.get("date") or "")[:10] == target_text]
    current_day_rows = [
        row for row in all_rows if str(row.get("date") or "")[:10] == anchor.isoformat()
    ]
    unplanned = [
        dict(row)
        for row in payload.get("unplanned_activities") or []
        if isinstance(row, Mapping) and str(row.get("date") or "")[:10] == target_text
    ]
    actual_rows = [
        dict(activity)
        for row in rows
        for activity in row.get("actual_activities") or []
        if isinstance(activity, Mapping)
    ]
    swims = [item for item in payload.get("_authored_activities") or [] if item["date"] == target_text]
    actual = actual_rows + swims + unplanned
    adherence = {
        key: sum(1 for row in rows if row.get("adherence") == key)
        for key in ("exact", "substituted", "major_deviation", "unknown")
    }
    matched_actual_tss = round(
        sum(_float(row.get("actual_total_tss")) for row in rows)
        + sum(_float(item.get("tss")) for item in swims), 1,
    )
    unplanned_tss = round(sum(_float(row.get("tss")) for row in unplanned), 1)
    sports = sorted({_legacy_sport(row.get("sport")) for row in actual if row.get("sport")})
    return {
        "status": "available" if rows or actual else "empty",
        "reason": None,
        "date": target_text,
        "planned_sessions": len(rows),
        "matched_sessions": sum(1 for row in rows if row.get("match_status") == "matched"),
        "adherence": adherence,
        "planned_tss": round(sum(_float(row.get("tss")) for row in rows), 1),
        "matched_actual_tss": matched_actual_tss,
        "unplanned_tss": unplanned_tss,
        "total_actual_tss": round(matched_actual_tss + unplanned_tss, 1),
        "rows": rows,
        "current_day_rows": current_day_rows,
        "unplanned_activities": unplanned,
        "data_quality": payload.get("data_quality") or {},
        "rule_version": payload.get("rule_version"),
        "base_checkpoint_id": payload.get("base_checkpoint_id"),
        "activities": len(actual),
        "minutes": int(round(sum(_float(row.get("duration_minutes")) for row in actual))),
        "tss": int(round(matched_actual_tss + unplanned_tss)),
        "sports": sports,
    }


def build_coach_session_evidence(
    db: Database,
    *,
    as_of: date,
) -> dict[str, Any]:
    """Reuse the bounded read-only yesterday projection for coach validation."""
    evidence = _yesterday_reconciliation(
        db,
        as_of.isoformat(),
        _latest_checkpoint(db) is not None,
    )
    rows = [dict(row) for row in evidence.get("rows") or [] if isinstance(row, Mapping)]
    try:
        feedback_rows = db.get_latest_session_feedbacks()
    except Exception:
        feedback_rows = []
    feedback_by_session = {
        str(row.get("session_id")): dict(row)
        for row in feedback_rows
        if isinstance(row, Mapping)
        and row.get("session_id")
        and row.get("status") != "tombstone"
    }
    for row in rows:
        feedback = feedback_by_session.get(str(row.get("session_id") or ""))
        if feedback is not None:
            row["completion_status"] = feedback.get("completion_status")
            row["feedback_rule_version"] = feedback.get("rule_version")
    return {**evidence, "rows": rows}


def _empty_yesterday(target: date) -> dict[str, Any]:
    return {
        "status": "empty",
        "reason": None,
        "date": target.isoformat(),
        "planned_sessions": 0,
        "matched_sessions": 0,
        "adherence": {"exact": 0, "substituted": 0, "major_deviation": 0, "unknown": 0},
        "planned_tss": 0.0,
        "matched_actual_tss": 0.0,
        "unplanned_tss": 0.0,
        "total_actual_tss": 0.0,
        "rows": [],
        "current_day_rows": [],
        "unplanned_activities": [],
        "data_quality": {},
        "rule_version": None,
        "base_checkpoint_id": None,
        "activities": 0,
        "minutes": 0,
        "tss": 0,
        "sports": [],
    }


def _coerce_int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


def _float(value: Any) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _legacy_sport(value: Any) -> str:
    normalized = str(value or "")
    return {"bike": "cycling", "run": "running", "swim": "swimming"}.get(
        normalized,
        normalized,
    )


def _authored_swim_for_day(
    db: Database, checkpoint: Mapping[str, Any] | None,
    goal_plan: Mapping[str, Any] | None, as_of: str,
    *, reconciliation: Mapping[str, Any],
) -> dict[str, Any] | None:
    if not checkpoint or not goal_plan or not goal_plan.get("swim_calendar"):
        return None
    try:
        assignments = read_calendar(
            db, checkpoint_id=checkpoint["id"], on_date=date.fromisoformat(as_of),
            include_current_protection=True,
        )["assignments"]
    except (PlanningBuildPreviewError, ValueError, KeyError):
        return {"state": "unavailable", "assignments": []}
    # Same ownership decision as Weeks. A coach assignment is not an
    # executable auto-plan session and must never acquire its feedback prompt.
    if (reconciliation.get("base_checkpoint_id") == checkpoint["id"]
            and reconciliation.get("as_of") == as_of):
        facts = reconciliation.get("authored_swim_facts") or {}
        for row in assignments:
            fact = facts.get(row["assignment_id"])
            if fact is not None:
                row["fact"] = fact
    return {"state": "available", "assignments": assignments} if assignments else None


def _day_session(
    report: Mapping[str, Any],
    goal_plan: Mapping[str, Any] | None = None,
    as_of: str = "",
) -> dict[str, Any] | None:
    for session in report.get("sessions_evaluated") or []:
        if not isinstance(session, Mapping):
            continue
        try:
            if int(session.get("days_until", -1)) != 0:
                continue
        except (TypeError, ValueError):
            continue
        session_date = str(session.get("date") or "")[:10]
        if _is_confirmed_empty_plan_day(
            goal_plan,
            session_date,
            evaluated_session=session,
            expected_date=as_of,
        ):
            return None
        return _project_session(dict(session), _template_for_date(goal_plan, session_date))

    template = _template_for_date(goal_plan, as_of)
    if (
        not template
        or str(template.get("session_role") or "") == "off"
        or _is_confirmed_empty_plan_day(goal_plan, as_of)
    ):
        return None
    return _project_session(
        {
            "date": as_of,
            "role": template.get("session_role"),
            "tss": _planned_tss_for_date(goal_plan, as_of),
            "name": template.get("session_focus") or template.get("export_name"),
            "sport_label": template.get("sport_label") or template.get("sport"),
        },
        template,
    )


def _is_confirmed_empty_plan_day(
    goal_plan: Mapping[str, Any] | None,
    session_date: str,
    *,
    evaluated_session: Mapping[str, Any] | None = None,
    expected_date: str | None = None,
) -> bool:
    """Recognize only a complete, internally consistent persisted empty day."""
    if not goal_plan or not session_date or (expected_date is not None and session_date != expected_date):
        return False

    dated_rows = [
        row
        for row in list(goal_plan.get("daily_plan") or [])
        if isinstance(row, (list, tuple))
        and len(row) == 3
        and str(row[0])[:10] == session_date
    ]
    if len(dated_rows) != 1:
        return False
    daily_row = dated_rows[0]
    if not _is_explicit_finite_zero(daily_row[1]):
        return False
    if not isinstance(daily_row[2], Mapping) or daily_row[2]:
        return False

    dated_templates = [
        template
        for template in list(goal_plan.get("session_templates") or [])
        if isinstance(template, Mapping) and str(template.get("date") or "")[:10] == session_date
    ]
    if len(dated_templates) != 1:
        return False
    template = dict(dated_templates[0])
    role = template.get("session_role")
    if not isinstance(role, str) or not role.strip() or role.strip().lower() == "race":
        return False
    if template.get("is_race_event"):
        return False
    sport = template.get("sport")
    if not isinstance(sport, str) or sport.strip().lower() not in {"off", "rest"}:
        return False
    if str(template.get("sport_label") or "").strip().lower() not in {"off", "rest", "отдых"}:
        return False
    if "total_tss" in template and not _is_explicit_finite_zero(template["total_tss"]):
        return False
    if not _is_explicit_finite_zero(template.get("duration_minutes")):
        return False
    if not isinstance(template.get("allocated_parts"), Mapping) or template.get("allocated_parts"):
        return False
    if not isinstance(template.get("sessions"), list) or template["sessions"]:
        return False
    for field in ("materialized_steps", "legs"):
        if field in template and (
            not isinstance(template[field], list) or template[field]
        ):
            return False
    if evaluated_session is not None:
        if not _is_explicit_finite_zero(evaluated_session.get("tss")):
            return False
        if str(evaluated_session.get("sport_label") or "").strip().lower() not in {
            "off",
            "rest",
            "отдых",
        }:
            return False

    return True


def _is_explicit_finite_zero(value: Any) -> bool:
    if isinstance(value, bool):
        return False
    if isinstance(value, int):
        return value == 0
    return isinstance(value, float) and isfinite(value) and value == 0.0


def _project_session(
    session: Mapping[str, Any],
    template: Mapping[str, Any],
) -> dict[str, Any]:
    role = str(session.get("role") or template.get("session_role") or "")
    session_date = str(session.get("date") or template.get("date") or "")[:10]
    from models.training_planner import iter_leaf_sessions

    return {
        "session_id": template.get("session_id"),
        # Issue #205 milestone 2.6: every executable leaf session of the day, in
        # order, brick legs listed separately; a rest/race day yields none.
        "sessions": iter_leaf_sessions(template),
        "date": session_date,
        "name": str(
            template.get("template_name")
            or template.get("export_name")
            or session.get("name")
            or "Сессия"
        ),
        "role": role,
        "role_label": ROLE_LABELS_RU.get(role, role),
        "tss": int(round(_float(session.get("tss")))),
        "duration_minutes": template.get("duration_minutes"),
        "phase": template.get("phase") or session.get("phase"),
        "sport_label": str(
            session.get("sport_label")
            or template.get("sport_label")
            or template.get("sport")
            or ""
        ),
        "is_key": role in _KEY_ROLES,
        "kind": str(template.get("kind") or "single"),
        "catalog_version": template.get("catalog_version"),
        "template_key": template.get("template_key"),
        "template_version": template.get("template_version"),
        "template_name": template.get("template_name"),
        "stimulus": template.get("stimulus"),
        "fatigue_cost": list(template.get("fatigue_cost") or []),
        "expected_recovery_hours": template.get("expected_recovery_hours"),
        "materialization_status": template.get("materialization_status"),
        "target_provenance": template.get("target_provenance"),
        "transition_minutes": template.get("transition_minutes"),
        "steps": _compact_steps(template.get("materialized_steps")),
        "legs": [
            {
                "leg_index": leg.get("leg_index"),
                "leg_id": leg.get("leg_id"),
                "sport": leg.get("sport"),
                "template_name": leg.get("template_name"),
                "duration_minutes": leg.get("duration_minutes"),
                "target_tss": leg.get("target_tss"),
                "target_provenance": leg.get("target_provenance"),
                "steps": _compact_steps(leg.get("materialized_steps")),
            }
            for leg in list(template.get("legs") or [])
            if isinstance(leg, Mapping)
        ],
    }


def _planned_tss_for_date(
    goal_plan: Mapping[str, Any] | None,
    session_date: str,
) -> float:
    for row in list((goal_plan or {}).get("daily_plan") or []):
        if not isinstance(row, (list, tuple)) or len(row) < 2:
            continue
        if str(row[0])[:10] == session_date:
            return _float(row[1])
    return 0.0


def _template_for_date(
    goal_plan: Mapping[str, Any] | None,
    session_date: str,
) -> dict[str, Any]:
    for template in list((goal_plan or {}).get("session_templates") or []):
        if isinstance(template, Mapping) and str(template.get("date") or "")[:10] == session_date:
            return dict(template)
    return {}


def _compact_steps(value: Any) -> list[dict[str, Any]]:
    return [
        {
            "name": step.get("name"),
            "intensity": step.get("intensity"),
            "segment_kind": step.get("segment_kind"),
            "duration_seconds": step.get("duration_seconds"),
            "target": step.get("target"),
        }
        for step in list(value or [])
        if isinstance(step, Mapping)
    ]


__all__ = [
    "TODAY_SNAPSHOT_VERSION",
    "build_today_decision_story_from_sources",
    "build_coach_session_evidence",
    "build_today_decision_snapshot",
]
