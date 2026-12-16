"""Plan-vs-actual reconciliation ownership (Issue #194).

This module owns `reconciliation_at`, the canonical `as_of` parser, and the
provider-evidence orchestration for plan/actual reconciliation. It was
extracted out of `api/planning_service.py`, which historically hosted this
orchestration logic even though the surrounding module exists to be the API
contract layer, not a home for service-layer business logic.
`api/planning_service.py::reconciliation_at` re-exports this module's
function directly (the same object, not a copy) so every existing caller
keeps working unchanged.
"""
from __future__ import annotations

from datetime import date, timedelta
from typing import Any, Dict

from data.database import Database
from services.planning_cycles import current_plan_snapshot
from models.plan_actual_reconciliation import build_reconciliation
from models.planning_checkpoints import restore_goal_plan_from_checkpoint
from models.session_identity import ensure_session_identities
from models.swim_calendar import SwimCalendarAssignment, calendar_assignments
from models.planning_build_confirmation import PlanningBuildPreviewError, fingerprint
from services.swim_workout_fact import read_authored_swim_matches
from utils.athlete_time import athlete_local_date
from utils.product_semantics import normalize_sport_key


_UNSET = object()
_MAX_LOCAL_RECONCILIATION_WEEKS = 16
_MAX_PROVIDER_RECONCILIATION_WEEKS = 12


def _parse_as_of(value: date | str | None) -> date:
    """Resolve an explicit as_of, defaulting to the athlete's calendar day."""
    if isinstance(value, date):
        return value
    if value:
        try:
            return date.fromisoformat(str(value)[:10])
        except ValueError as exc:
            raise ValueError("as_of must be YYYY-MM-DD") from exc
    return athlete_local_date()


def _provider_reconciliation_evidence(
    start: date,
    end: date,
    *,
    include_provider: bool,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], dict[str, Any]]:
    if not include_provider:
        return [], [], {"status": "disabled"}
    from services.intervals_icu import IntervalsICUError, get_client

    client = get_client()
    if not client.is_configured():
        return [], [], {"status": "not_configured"}
    try:
        activities = client.list_activities(start, end)
        events = client.list_workout_events(start, end)
    except IntervalsICUError as exc:
        return [], [], {"status": "unavailable", "error": str(exc)}
    return activities, events, {
        "status": "available",
        "activity_count": len(activities),
        "workout_event_count": len(events),
    }


def reconciliation_at(
    db: Database,
    *,
    weeks: int = 1,
    as_of: date | str | None = None,
    include_provider: bool = True,
    checkpoint: dict[str, Any] | None | object = _UNSET,
    authored_assignments: list[SwimCalendarAssignment] | None = None,
    include_calendar: bool = False,
) -> Dict[str, Any]:
    latest = current_plan_snapshot(db)[1] if checkpoint is _UNSET else checkpoint
    goal_plan = restore_goal_plan_from_checkpoint(latest)
    if not goal_plan or not goal_plan.get("daily_plan"):
        return {"has_plan": False, "rows": [], "unplanned_activities": []}
    goal_plan = ensure_session_identities(goal_plan)
    resolved_as_of = _parse_as_of(as_of)
    max_weeks = (
        _MAX_PROVIDER_RECONCILIATION_WEEKS
        if include_provider
        else _MAX_LOCAL_RECONCILIATION_WEEKS
    )
    resolved_weeks = max(1, min(max_weeks, int(weeks or 1)))
    start = resolved_as_of - timedelta(days=resolved_weeks * 7 - 1)
    provider_activities, provider_events, provider = _provider_reconciliation_evidence(
        start,
        resolved_as_of,
        include_provider=include_provider,
    )
    ledger_rows = db.get_latest_plan_actual_matches(
        start_date=start.isoformat(),
        end_date=resolved_as_of.isoformat(),
    )
    activity_rows = db.get_activities_between(start.isoformat(), resolved_as_of.isoformat())
    # Daily readers need the same ownership as Weeks, including when a
    # generated swim shares the date. Derive assignments from this checkpoint.
    if include_calendar and goal_plan.get("swim_calendar"):
        authored_assignments = calendar_assignments(goal_plan)
    authored_matches = None
    if authored_assignments:
        swim_dates = {
            str(row["activity_id"]): str(row["date"])
            for row in activity_rows if normalize_sport_key(row.get("sport")) == "swim"
        }
        try:
            authored_matches = read_authored_swim_matches(
                db, authored_assignments, swim_dates=swim_dates, first=start, last=resolved_as_of,
            )
        except PlanningBuildPreviewError:
            if include_calendar:
                raise  # Never fall back to a heuristic feedback target on a failed read.
            # The ordinary plan remains available when authored evidence cannot be read.
            pass
    payload = build_reconciliation(
        goal_plan,
        activity_rows,
        as_of=resolved_as_of,
        weeks=resolved_weeks,
        base_checkpoint_id=int(latest.get("id")),
        provider_activities=provider_activities,
        provider_events=provider_events,
        ledger_rows=ledger_rows,
        authored_matches=authored_matches,
    )
    if include_calendar and not include_provider:
        for row in payload["rows"]:
            if (row["date"] == resolved_as_of.isoformat() and row["match_status"] == "ambiguous"
                    and row.get("kind") != "composite" and not row["actual_activity_ids"]
                    and row["candidate_activities"]):
                row["today_match_token"] = fingerprint({
                    "checkpoint": payload["base_checkpoint_id"], "session": row["session_id"],
                    "date": row["date"], "candidates": row["candidate_activities"],
                    "revisions": [entry.get("id") for entry in ledger_rows
                                  if entry.get("session_date") == row["date"]],
                })
    if include_calendar and payload.get("authored_swim_facts"):
        # Keep dates for per-day totals without changing the public fact shape.
        dates = {str(item.assignment_id): item.date.isoformat() for item in authored_assignments or []}
        payload["_authored_activities"] = [
            {**fact, "date": dates[key], "sport": "swim"}
            for key, fact in payload["authored_swim_facts"].items()
        ]
    if provider.get("status") == "unavailable":
        quality = dict(payload.get("data_quality") or {})
        reasons = list(quality.get("reasons") or [])
        if "provider_unavailable" not in reasons:
            reasons.append("provider_unavailable")
        quality["status"] = "data_gap"
        quality["reasons"] = reasons
        payload["data_quality"] = quality
    return {"has_plan": True, **payload, "provider": provider}
