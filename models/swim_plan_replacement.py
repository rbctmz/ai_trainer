"""Exact generated-session retirement within a planning cycle."""

from collections import Counter
from copy import deepcopy
from datetime import date, datetime, timedelta
from typing import Any, Iterator

from models.planning_build_confirmation import PlanningBuildPreviewError
from models.session_identity import ensure_session_identities
from models.session_transfer import rebuild_day_projection, session_duration_minutes
from models.swim_calendar import replacement_payload
from models.training_planner import _build_week_structure_metadata, synchronize_microcycle_changes


def _day(value: Any) -> date:
    if isinstance(value, datetime):
        return value.date()
    return value if isinstance(value, date) else date.fromisoformat(value)


def _sessions(plan: dict) -> Iterator[tuple[int, int, str, dict]]:
    for index, (daily, template) in enumerate(zip(plan["daily_plan"], plan["session_templates"])):
        for position, session in enumerate(template.get("sessions") or [], start=1):
            yield index, position, _day(daily[0]).isoformat(), session


def _standalone_swim(session: dict) -> bool:
    return session.get("sport") == "swim" and session.get("kind") != "composite"


def generated_swim_sessions(plan: dict, *, from_day: str) -> list[dict[str, Any]]:
    rows = list(_sessions(plan))
    counts = Counter(session.get("session_id") for _, _, _, session in rows)
    return [
        {
            "session_id": session["session_id"],
            "date": day,
            "title": session.get("template_name") or session.get("export_name") or session.get("session_focus") or "Плавание",
            "position": position,
            "duration_minutes": session_duration_minutes(session),
        }
        for _, position, day, session in rows
        if day >= from_day and _standalone_swim(session)
        and session.get("session_id") and counts[session["session_id"]] == 1
    ]


def apply_session_replacements(plan: dict) -> dict:
    """Reapply confirmed removals to this cycle's restored or rebuilt plan."""
    replacements = replacement_payload(plan)
    if not replacements:
        return plan

    dates_by_id = {row["session_id"]: row["date"] for row in replacements}
    removed_by_index: dict[int, set[str]] = {}
    seen: set[str] = set()
    for index, _, day, session in _sessions(plan):
        session_id = session.get("session_id")
        if session_id not in dates_by_id:
            continue
        if session_id in seen or day != dates_by_id[session_id] or not _standalone_swim(session):
            raise PlanningBuildPreviewError(
                "swim_calendar_target_changed", "Не удалось однозначно определить заменённую сессию автоплана.",
            )
        seen.add(session_id)
        removed_by_index.setdefault(index, set()).add(session_id)
    if not removed_by_index:
        return plan

    result = deepcopy(plan)
    daily, templates = result["daily_plan"], result["session_templates"]
    surviving_ids: set[str] = set()
    changed_days = set()
    for index, removed in removed_by_index.items():
        template = templates[index]
        template["sessions"] = [session for session in template["sessions"] if session.get("session_id") not in removed]
        surviving_ids.update(session["session_id"] for session in template["sessions"] if session.get("session_id"))
        for key in ("session_id", "session_material_fingerprint", "replaces_session_id"):
            template.pop(key, None)
        total, parts = rebuild_day_projection(template)
        parts = {sport: value for sport, value in parts.items() if value}
        day = daily[index][0]
        template.update(total_tss=total, allocated_parts=parts)
        daily[index] = (day, total, parts)
        changed_days.add(_day(day))

    weekly_tss = result.get("weekly_tss_plan") or []
    indices_by_day = {_day(row[0]): index for index, row in enumerate(daily)}
    for index, week in enumerate(result.get("weekly_summary") or []):
        week_start = _day(week["week_start"])
        week_end = week_start + timedelta(days=6)
        if not any(week_start <= day <= week_end for day in changed_days):
            continue
        indices = [indices_by_day.get(week_start + timedelta(days=i)) for i in range(7)]
        week_templates = [templates[i] if i is not None else {} for i in indices]
        week_days = [daily[i] for i in indices if i is not None]
        week["weekly_tss"] = round(sum(row[1] for row in week_days))
        if index < len(weekly_tss):
            weekly_tss[index] = week["weekly_tss"]
        for sport in ("swim", "bike", "run"):
            week[sport] = round(sum(row[2].get(sport, 0) for row in week_days), 1)
        week.update(_build_week_structure_metadata(
            [template.get("session_role") or "off" for template in week_templates],
            [template.get("session_focus") or "—" for template in week_templates],
        ))
    result["microcycle_changes"] = synchronize_microcycle_changes(
        result.get("microcycle_changes") or [], daily, templates,
    )
    return ensure_session_identities(result, surviving_session_ids=frozenset(surviving_ids))
