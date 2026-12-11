"""Produce a swim fact comparison from the stored delivery and activity evidence."""

from datetime import date
from typing import Any, Mapping

from data.database import Database
from models.activity_intervals import normalize_garmin_splits_payload
from models.garmin_swim_delivery import project_garmin_swim
from data.swim_program_store import get_version
from models.planning_build_confirmation import PlanningBuildPreviewError
from models.swim_delivery import SwimDeliveryRound, project_swim_delivery
from models.swim_program_documents import validate_program_document
from models.swim_series_fact import SwimSeriesFact, compare_garmin_series, compare_swim_series, swim_observations
from services import garmin_swim_mcp
from services.garmin_swim_delivery import fact_delivery_candidates
from services.swim_delivery import read_verified_swim_assignment


def _rounds(items: tuple[SwimDeliveryRound, ...]) -> list[dict[str, Any]]:
    return [
        {
            "group_id": item.group_id,
            "number": item.number,
            "total": item.total,
            "name": item.name,
            "instructions": item.instructions,
            "effort": item.effort.model_dump(mode="json") if item.effort else None,
        }
        for item in items
    ]


def _coverage(result: SwimSeriesFact) -> tuple[int, int, int]:
    return (
        result.matched_swims,
        sum(step.pace_seconds_per_100m is not None for step in result.steps),
        sum(step.planned.distance_meters == 0 and step.rest_seconds is not None for step in result.steps),
    )


def read_swim_series_fact(
    db: Database, cached: Any, *, activity_id: str, activity_date: str,
    include_direct_garmin: bool = True,
) -> dict[str, Any] | None:
    fact = _intervals_fact(db, cached)
    if fact is not None or not include_direct_garmin:
        return fact
    return _direct_garmin_fact(db, activity_id, activity_date)


def has_direct_garmin_candidate(db: Database, activity_id: str, activity_date: str) -> bool:
    """Identify a possible direct delivery using only local evidence."""
    if garmin_swim_mcp.configured_script() is None:
        return False
    try:
        provider_id, candidates = fact_delivery_candidates(db, activity_id, date.fromisoformat(activity_date))
        return provider_id is not None and bool(candidates)
    except (PlanningBuildPreviewError, ValueError, TypeError):
        return False


def _intervals_fact(db: Database, cached: Any) -> dict[str, Any] | None:
    """A pairing must point to exactly one verified authored event in this DB."""
    if not isinstance(cached, Mapping) or cached.get("source") != "intervals":
        return None
    event_id = cached.get("paired_event_id")
    if type(event_id) is not int or not 0 < event_id < 2**63:
        return None

    try:
        assignment = read_verified_swim_assignment(db, event_id)
        if assignment is None:
            return None
        version = get_version(db, str(assignment.program_id), revision=assignment.program_revision)
        if version["fingerprint"] != assignment.program_fingerprint:
            return None
        plan = project_swim_delivery(validate_program_document(version["document"]), assignment.workout_id)
    except (PlanningBuildPreviewError, ValueError, KeyError, TypeError):
        return None

    raw_laps = cached.get("garmin_laps")
    raw_intervals = cached.get("intervals")
    laps = raw_laps if isinstance(raw_laps, list) else []
    intervals = raw_intervals if isinstance(raw_intervals, list) else []
    source = "garmin" if laps else "intervals" if intervals else None
    result = compare_swim_series(plan, swim_observations(laps or intervals, source=source or "intervals"))
    if source == "garmin" and intervals:
        alternate = compare_swim_series(plan, swim_observations(intervals, source="intervals"))
        if _coverage(alternate) > _coverage(result):
            source, result = "intervals", alternate

    return _project(assignment, plan, result, source)


def _direct_garmin_fact(db: Database, activity_id: str, activity_date: str) -> dict[str, Any] | None:
    if garmin_swim_mcp.configured_script() is None:
        return None
    try:
        day = date.fromisoformat(activity_date)
        provider_id, candidates = fact_delivery_candidates(db, activity_id, day)
        if provider_id is None or not candidates:
            return None
        details = garmin_swim_mcp.read_activity("get_activity", provider_id)
        if not details:
            return None
        workout_id = (details.get("metadataDTO") or {}).get("associatedWorkoutId")
        start_local = (details.get("summaryDTO") or {}).get("startTimeLocal")
        if (type(workout_id) is not int or workout_id not in candidates
                or not isinstance(start_local, str) or start_local[:10] != activity_date):
            return None
        assignment, native_steps = candidates[workout_id]
        version = get_version(db, str(assignment.program_id), revision=assignment.program_revision)
        if version["fingerprint"] != assignment.program_fingerprint:
            return None
        document = validate_program_document(version["document"])
        if project_garmin_swim(document, assignment.workout_id, day)["steps"] != native_steps:
            return None
        plan = project_swim_delivery(document, assignment.workout_id, pool_lengths=(25, 50))
        payload = garmin_swim_mcp.read_activity("get_activity_splits", provider_id) or {}
        rows = payload.get("lapDTOs") or []
        compact = normalize_garmin_splits_payload({"lapDTOs": rows})
        lap_indices = [
            row["wktStepIndex"] if row.get("wktIndex") == 0 and type(row.get("wktStepIndex")) is int else None
            for row in rows
        ]
        observations = swim_observations(compact["intervals"], source="garmin")
        result = compare_garmin_series(plan, observations, native_steps, lap_indices)
        return _project(assignment, plan, result, "garmin" if rows else None)
    except (PlanningBuildPreviewError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _project(assignment, plan, result: SwimSeriesFact, source: str | None) -> dict[str, Any]:
    steps = []
    for match in result.steps:
        planned = match.planned
        effort = getattr(planned.node, "effort", None)
        step = {
            "node_id": planned.node.id,
            "name": getattr(planned.node, "name", None),
            "instructions": planned.node.instructions,
            "equipment": list(getattr(planned.node, "equipment", [])),
            "planned_distance_meters": planned.distance_meters,
            "observed_distance_meters": match.observed_distance_meters,
            "planned_rest_mode": getattr(planned.node, "mode", None),
            "planned_rest_seconds": planned.rest_seconds,
            "planned_rest_breaths": planned.rest_breaths,
            "effort": effort.model_dump(mode="json") if effort else None,
            "rounds": _rounds(planned.rounds),
            "observation_indices": match.observation_indices,
            "active_seconds": match.active_seconds,
            "rest_seconds": match.rest_seconds,
            "elapsed_seconds": match.elapsed_seconds,
            "pace_seconds_per_100m": match.pace_seconds_per_100m,
        }
        if match.recorded_rounds:
            step["recorded_series"] = {
                "completed_rounds": sum(round_.status == "completed" for round_ in match.recorded_rounds),
                "rounds": [
                    {
                        "status": round_.status,
                        "steps": [
                            {
                                "distance_meters": part.observed_distance_meters,
                                "active_seconds": part.active_seconds,
                                "pace_seconds_per_100m": part.pace_seconds_per_100m,
                            }
                            for part in round_.steps
                        ],
                    }
                    for round_ in match.recorded_rounds
                ],
            }
        steps.append(step)

    return {
        "assignment_id": str(assignment.assignment_id),
        "program_revision": assignment.program_revision,
        "workout_id": assignment.workout_id,
        "title": plan.title,
        "target_date": assignment.date.isoformat(),
        "planned_pool_length_meters": plan.pool_length_meters,
        "source": source,
        "used_fallback": source == "intervals",
        "planned_swims": result.planned_swims,
        "matched_swims": result.matched_swims,
        "unassigned_observations": result.unassigned_observations,
        "steps": steps,
        "rounds": [
            {
                "rounds": _rounds(round_.rounds),
                "pace_spread_seconds_per_100m": round_.pace_spread_seconds_per_100m,
            }
            for round_ in result.rounds
        ],
    }
