"""Provider-backed completion for authored swims, independent of lap data."""

from collections import Counter, defaultdict
from datetime import date, timedelta
import json
import logging
import sqlite3

from config.settings import Settings
from data.database import Database
from models.planning_build_confirmation import PlanningBuildPreviewError
from models.swim_calendar import SwimCalendarAssignment, calendar_assignments
from services import garmin_swim_mcp
from services.garmin_swim_delivery import verified_garmin_deliveries
from services.swim_calendar import _transaction
from services.swim_delivery import verified_intervals_swim_assignment
from utils.product_semantics import normalize_sport_key

_LOG = logging.getLogger(__name__)
_GARMIN_REFERENCE = "garmin_swim_workout_id"
_LOOKBACK_DAYS = 16 * 7


def _provider_id(value: object) -> int | None:
    return value if type(value) is int and 0 < value < 2**63 else None


def _payload(raw: str | None) -> dict:
    try:
        value = json.loads(raw) if raw else None
    except (ValueError, TypeError):
        return {}
    return value if isinstance(value, dict) else {}


def _links(
    conn: sqlite3.Connection, first: date, last: date,
) -> dict[tuple[str, str], list[sqlite3.Row]]:
    grouped = defaultdict(list)
    for row in conn.execute(
        """
        SELECT a.activity_id, a.date, a.sport, l.provider, l.provider_activity_id,
               l.match_status, l.provider_payload,
               CASE WHEN l.provider = 'garmin' THEN l.provider_activity_id
                    WHEN l.external_provider = 'garmin' AND NOT EXISTS (
                        SELECT 1 FROM activity_provider_links g
                        WHERE g.provider = 'garmin' AND g.provider_activity_id = l.external_id
                          AND (g.canonical_activity_id != l.canonical_activity_id
                            OR g.match_status = 'ambiguous'
                            OR CASE WHEN json_valid(g.provider_payload) THEN
                                json_type(g.provider_payload, '$.garmin_swim_workout_id') IS NOT NULL
                              ELSE 0 END)
                    ) AND NOT EXISTS (
                        SELECT 1 FROM activity_provider_links other
                        WHERE other.provider = 'intervals' AND other.id != l.id
                          AND other.external_provider = 'garmin' AND other.external_id = l.external_id
                    ) THEN l.external_id END AS garmin_id
        FROM activities a JOIN activity_provider_links l ON l.canonical_activity_id = a.activity_id
        WHERE a.date BETWEEN ? AND ? AND l.provider IN ('garmin', 'intervals')
        ORDER BY a.date DESC, a.activity_id
        """,
        (first.isoformat(), last.isoformat()),
    ):
        if normalize_sport_key(row["sport"]) == "swim":
            grouped[(str(row["activity_id"]), row["provider"])].append(row)
    return grouped


def _garmin_id(row: sqlite3.Row) -> int | None:
    value = row["garmin_id"]
    if isinstance(value, str) and value.isascii() and value.isdecimal() and len(value) <= 19:
        return _provider_id(int(value))
    return None


def read_authored_swim_matches(
    db: Database,
    assignments: list[SwimCalendarAssignment],
    *,
    swim_dates: dict[str, str],
    first: date,
    last: date,
) -> dict[str, str]:
    """Return canonical activity ID → assignment ID for one-to-one local evidence."""
    active = {row.assignment_id: row for row in assignments if first <= row.date <= last}
    if not active or not swim_dates:
        return {}

    claims: dict[str, set[str]] = defaultdict(set)
    with _transaction(db) as conn:
        garmin = verified_garmin_deliveries(conn)
        intervals: dict[int, SwimCalendarAssignment | None] = {}
        for (activity_id, provider), rows in _links(conn, first, last).items():
            if len(rows) != 1 or rows[0]["match_status"] == "ambiguous":
                continue
            row = rows[0]
            if swim_dates.get(activity_id) != row["date"]:
                continue
            payload = _payload(row["provider_payload"])
            if payload.get("date") != row["date"]:
                continue
            candidates = []
            if _garmin_id(row) is not None:
                reference = _provider_id(payload.get(_GARMIN_REFERENCE))
                if reference in garmin:
                    candidates.append(garmin[reference][0])
            if provider == "intervals":
                reference = _provider_id(payload.get("paired_event_id"))
                if reference is not None:
                    if reference not in intervals:
                        try:
                            intervals[reference] = verified_intervals_swim_assignment(conn, reference)
                        except (PlanningBuildPreviewError, ValueError, KeyError, TypeError):
                            intervals[reference] = None
                    if intervals[reference] is not None:
                        candidates.append(intervals[reference])
            for frozen in candidates:
                current = active.get(frozen.assignment_id)
                if (current and current.date.isoformat() == row["date"]
                        and frozen.model_copy(update={"date": current.date}) == current):
                    claims[activity_id].add(str(current.assignment_id))

    counts = Counter(assignment_id for options in claims.values() for assignment_id in options)
    return {
        activity_id: next(iter(options))
        for activity_id, options in claims.items()
        if len(options) == 1 and counts[next(iter(options))] == 1
    }


def sync_garmin_swim_references(db: Database, *, as_of: date) -> None:
    """Enrich recorded swims on verified delivery dates, including existing history."""
    if Settings.ACCEPTANCE_MODE or garmin_swim_mcp.configured_script() is None:
        return
    try:
        first = as_of - timedelta(days=_LOOKBACK_DAYS - 1)
        with _transaction(db) as conn:
            deliveries = verified_garmin_deliveries(conn)
            if not deliveries:
                return
            head = db._get_current_planning_checkpoint(conn) or {}
            active = {row.assignment_id: row for row in calendar_assignments(head.get("goal_plan_snapshot") or {})}
            dates = set()
            for frozen, _steps in deliveries.values():
                current = active.get(frozen.assignment_id)
                if (current and first <= current.date <= as_of
                        and frozen.model_copy(update={"date": current.date}) == current):
                    dates.add(current.date.isoformat())
            if not dates:
                return

            pending = {}
            for rows in _links(conn, first, as_of).values():
                if len(rows) != 1:
                    continue
                row = rows[0]
                provider_id = _garmin_id(row)
                payload = _payload(row["provider_payload"])
                if (provider_id is not None and row["match_status"] != "ambiguous"
                        and row["date"] in dates and payload.get("date") == row["date"]
                        and _GARMIN_REFERENCE not in payload):
                    if provider_id not in pending or row["provider"] == "garmin":
                        pending[provider_id] = row

        for provider_id, row in pending.items():
            details = garmin_swim_mcp.read_activity("get_activity", provider_id)
            if details is None:
                continue
            metadata, summary = details.get("metadataDTO"), details.get("summaryDTO")
            if (not isinstance(metadata, dict) or "associatedWorkoutId" not in metadata
                    or not isinstance(summary, dict)):
                continue
            started = summary.get("startTimeLocal")
            if not isinstance(started, str) or started[:10] != row["date"] or details.get("activityId") != provider_id:
                continue
            reference = metadata.get("associatedWorkoutId")
            if reference is not None and _provider_id(reference) is None:
                continue
            with _transaction(db, write=True) as conn:
                conn.execute(
                    """
                    UPDATE activity_provider_links
                    SET provider_payload = json_set(provider_payload, '$.garmin_swim_workout_id', ?)
                    WHERE provider = ? AND provider_activity_id = ?
                      AND canonical_activity_id = ? AND match_status != 'ambiguous'
                      AND (provider = 'garmin' OR (external_provider = 'garmin' AND external_id = ?))
                      AND CASE WHEN json_valid(provider_payload) THEN
                        json_type(provider_payload) = 'object'
                        AND json_type(provider_payload, '$.garmin_swim_workout_id') IS NULL
                        AND json_extract(provider_payload, '$.date') = ?
                      ELSE 0 END
                    """,
                    (reference, row["provider"], row["provider_activity_id"], row["activity_id"],
                     row["garmin_id"], row["date"]),
                )
    except PlanningBuildPreviewError:
        _LOG.warning("Не удалось сохранить связи заплывов с заданиями Garmin.")
