"""One explicitly confirmed Garmin send for a pinned authored assignment."""

from collections import Counter
from datetime import date, datetime, timedelta, timezone
import json
import re
import sqlite3
from uuid import UUID

from config.settings import Settings
from data import swim_import_store, swim_program_store
from data.database import Database
from models.garmin_swim_delivery import project_garmin_swim
from models.planning_build_confirmation import (
    PlanningBuildPreviewError, canonical_json, fingerprint, utc_text,
)
from models.swim_calendar import SwimCalendarAssignment, calendar_assignments
from models.swim_delivery import SwimDeliveryUnsupported
from models.swim_program import SwimGroup
from models.swim_program_documents import ProgramDocument
from models.swim_program_v2 import SwimGroupV2, SwimProgramDocumentV2
from services import garmin_swim_mcp
from services.snapshot_runtime import mark_committed
from services.swim_calendar import delivery_source
from services.swim_delivery import _UNSUPPORTED, _transaction

_MESSAGES = {
    **_UNSUPPORTED,
    "unsupported_pool_length": "Прямая отправка поддерживает бассейн 25 или 50 м.",
    "garmin_name_too_long": "Название превышает 80 символов.",
    "garmin_cue_too_long": "Подсказка превышает 200 символов.",
    "garmin_unsupported_rest": "Для Garmin задайте отдых по LAP или точный таймер от 1 до 3600 с.",
    "garmin_unsupported_effort": "Этот диапазон усилий нельзя передать в Garmin без потери.",
    "garmin_unsupported_stroke": "Для этого стиля ещё нет проверенного соответствия Garmin.",
    "garmin_unsupported_equipment": "Garmin может принять только одну поддерживаемую позицию инвентаря на шаг.",
    "garmin_unsupported_group_cue": "Garmin не хранит общую подсказку группы. Уточните подсказки в её шагах.",
    "garmin_nested_group": "Прямая отправка пока поддерживает один уровень повторов.",
    "garmin_empty_swim_group": "В каждом повторе должен быть отрезок плавания.",
}


def _editable_last_rest_draft(
    conn: sqlite3.Connection, assignment: SwimCalendarAssignment,
    document: ProgramDocument, group: SwimGroup | SwimGroupV2,
) -> dict | None:
    if not isinstance(document, SwimProgramDocumentV2):
        return None
    try:
        if swim_program_store._head(conn, str(assignment.program_id)) != assignment.program_revision:
            return None
        draft = swim_import_store._state(conn, str(document.source_id))
    except (swim_import_store.SwimImportError, swim_program_store.SwimProgramError):
        return None
    if draft["program_id"] != str(assignment.program_id) or draft["document"] is None:
        return None
    workout = next((item for item in draft["document"]["workouts"] if item["id"] == assignment.workout_id), None)
    if workout is None or group.model_dump(mode="json") not in workout["steps"]:
        return None
    return {"import_id": draft["import_id"], "revision": draft["revision"]}


def _last_rest_problem(
    conn: sqlite3.Connection, assignment: SwimCalendarAssignment, checkpoint_id: int,
    document: ProgramDocument, node_id: str,
) -> PlanningBuildPreviewError:
    workout = next(item for item in document.workouts if item.id == assignment.workout_id)
    groups = [node for node in workout.steps if isinstance(node, (SwimGroup, SwimGroupV2))]
    number, group = next((number, node) for number, node in enumerate(groups, 1) if node.id == node_id)
    group_name = group.name.strip()
    name = f"«{group_name}»"
    if sum(node.name.strip() == group_name for node in groups) > 1:
        name += f" (серия {number})"
    error = PlanningBuildPreviewError(
        "garmin_last_rest_unspecified",
        f"В серии {name} укажите, нужен ли отдых после последнего повтора.",
    )
    error.context["last_rest"] = {
        "assignment_id": str(assignment.assignment_id),
        "checkpoint_id": checkpoint_id,
        "program_id": str(assignment.program_id),
        "program_revision": assignment.program_revision,
        "workout_id": assignment.workout_id,
        "group_id": node_id,
        "draft": _editable_last_rest_draft(conn, assignment, document, group),
    }
    return error


def _prepare(conn: sqlite3.Connection, assignment_id: UUID, checkpoint_id: int) -> tuple[dict, dict, dict]:
    token, assignment, document = delivery_source(conn, assignment_id, checkpoint_id)
    try:
        spec = project_garmin_swim(document, assignment.workout_id, assignment.date)
    except SwimDeliveryUnsupported as error:
        if error.code == "garmin_last_rest_unspecified":
            raise _last_rest_problem(conn, assignment, checkpoint_id, document, error.node_id) from None
        raise PlanningBuildPreviewError(error.code, f"{_MESSAGES[error.code]} Шаг: {error.node_id}.") from None
    return token, assignment.model_dump(mode="json"), spec


def _attempt(conn: sqlite3.Connection, assignment_id: str) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM garmin_swim_delivery_previews WHERE assignment_id=? AND attempted=1",
                        (assignment_id,)).fetchone()


def _row(conn: sqlite3.Connection, preview_id: UUID) -> sqlite3.Row | None:
    return conn.execute("SELECT * FROM garmin_swim_delivery_previews WHERE preview_id=?",
                        (str(preview_id),)).fetchone()


def _binding(row: sqlite3.Row) -> dict:
    try:
        data = json.loads(row["binding_json"])
    except (ValueError, TypeError):
        data = None
    if not isinstance(data, dict) or fingerprint(data) != row["binding_fingerprint"]:
        raise PlanningBuildPreviewError("garmin_swim_corrupt", "Предпросмотр Garmin повреждён.", status=503)
    return data


def _replay_preview(prior: sqlite3.Row, assignment_id: UUID, checkpoint_id: int) -> dict:
    data = _binding(prior)
    if prior["assignment_id"] != str(assignment_id) or data["token"]["checkpoint_id"] != checkpoint_id:
        raise PlanningBuildPreviewError("garmin_swim_request_conflict", "Этот запрос связан с другим назначением.")
    return data["public"]


def _check_intervals_attempt(conn: sqlite3.Connection, assignment_id: str) -> None:
    if conn.execute("SELECT 1 FROM swim_delivery_previews WHERE assignment_id=? AND attempted=1",
                    (assignment_id,)).fetchone() is not None:
        raise PlanningBuildPreviewError(
            "garmin_swim_intervals_attempt", "Для назначения уже была отправка через Intervals.icu.",
        )


def _existing_attempt() -> PlanningBuildPreviewError:
    return PlanningBuildPreviewError("garmin_swim_existing_attempt", "Для этого назначения уже была отправка в Garmin.")


def _unavailable() -> PlanningBuildPreviewError:
    return PlanningBuildPreviewError("garmin_swim_unavailable", "Локальная отправка в Garmin недоступна.", status=503)


def _lap_unavailable(*, status: int = 503) -> PlanningBuildPreviewError:
    return PlanningBuildPreviewError(
        "garmin_swim_lap_unavailable",
        "Для пауз по LAP нужен доступный локальный шлюз Garmin с поддержкой LAP.",
        status=status,
    )


def _lap_rest_count(steps: list[dict]) -> int:
    total = 0
    for step in steps:
        if step["type"] == "repeat":
            children = step["steps"]
            total += step["repetitions"] * sum(child.get("until_lap_press", False) for child in children)
            total -= int(step["skip_last_rest"] and children[-1].get("until_lap_press", False))
        else:
            total += int(step.get("until_lap_press", False))
    return total


def preview_garmin_swim(db: Database, request_id: UUID, assignment_id: UUID, checkpoint_id: int) -> dict:
    if Settings.ACCEPTANCE_MODE:
        raise _unavailable()
    with _transaction(db) as conn:
        prior = _row(conn, request_id)
        if prior is not None:
            return _replay_preview(prior, assignment_id, checkpoint_id)
        if _attempt(conn, str(assignment_id)) is not None:
            raise _existing_attempt()
        _check_intervals_attempt(conn, str(assignment_id))
        token, assignment, spec = _prepare(conn, assignment_id, checkpoint_id)
    expected_lap_rests = _lap_rest_count(spec["steps"])
    try:
        draft = garmin_swim_mcp.call("preview_swim_workout", {"spec": spec})
    except garmin_swim_mcp.GarminSwimBridgeError:
        raise (_lap_unavailable() if expected_lap_rests else _unavailable()) from None
    lap_rest_count = draft.get("lap_rest_count", 0)
    if type(lap_rest_count) is not int or lap_rest_count != expected_lap_rests:
        raise _lap_unavailable()
    draft_id = draft.get("draft_id")
    sha = draft.get("payload_sha256")
    if (not isinstance(draft_id, str) or not re.fullmatch(r"swim-[0-9a-f]{24}", draft_id)
            or not isinstance(sha, str) or not re.fullmatch(r"[0-9a-f]{64}", sha)
            or draft.get("confirmation_phrase") != f"ОТПРАВИТЬ {draft_id}"
            or any(draft.get(key) != spec[key] for key in spec)
            or any(type(draft.get(key)) is not int for key in
                   ("explicit_distance_meters", "fixed_rest_count", "fixed_rest_seconds"))):
        raise _unavailable()
    now = datetime.now(timezone.utc)
    expires_at = utc_text(now + timedelta(minutes=30))
    public = {"preview_id": str(request_id), "checkpoint_id": checkpoint_id, "assignment": assignment,
              "expires_at": expires_at, **spec, "distance_meters": draft["explicit_distance_meters"],
              "fixed_rest_count": draft["fixed_rest_count"], "fixed_rest_seconds": draft["fixed_rest_seconds"],
              "lap_rest_count": lap_rest_count}
    stored = {"token": token, "spec": spec, "draft_id": draft_id, "sha": sha, "public": public}
    with _transaction(db, write=True) as conn:
        prior = _row(conn, request_id)
        if prior is not None:
            return _replay_preview(prior, assignment_id, checkpoint_id)
        if _attempt(conn, str(assignment_id)) is not None:
            raise _existing_attempt()
        _check_intervals_attempt(conn, str(assignment_id))
        if _prepare(conn, assignment_id, checkpoint_id) != (token, assignment, spec):
            raise PlanningBuildPreviewError("cycle_stale", "Цикл изменился. Обновите предпросмотр.")
        conn.execute("DELETE FROM garmin_swim_delivery_previews WHERE attempted=0 AND expires_at < ?",
                     (utc_text(now - timedelta(days=1)),))
        conn.execute("""INSERT INTO garmin_swim_delivery_previews
            (preview_id, assignment_id, expires_at, binding_json, binding_fingerprint)
            VALUES (?, ?, ?, ?, ?)""",
                     (str(request_id), str(assignment_id), expires_at, canonical_json(stored), fingerprint(stored)))
    return public


def _receipt(stored: dict, result: dict | None = None) -> dict:
    public = stored["public"]
    safe = result or {}
    workout_id = safe.get("workout_id")
    exact_workout = (type(workout_id) is int and workout_id > 0 and safe.get("name") == public["name"]
                     and safe.get("status") in ("uploaded", "uploaded_readback_unverified"))
    workout_verified = exact_workout and safe.get("readback_verified") is True and safe["status"] == "uploaded"
    calendar_verified = (workout_verified and safe.get("calendar_scheduled") is True
                         and safe.get("schedule_status") == "verified" and safe.get("schedule_date") == public["schedule_date"])
    status = ("scheduled" if calendar_verified else "workout_verified" if workout_verified else
              "uploaded_unverified" if exact_workout else "uncertain")
    return {"preview_id": public["preview_id"], "assignment_id": public["assignment"]["assignment_id"],
            "target_date": public["schedule_date"], "status": status,
            "workout_id": workout_id if exact_workout else None,
            "workout_url": (f"https://connect.garmin.com/app/workout/{workout_id}?workoutType=swimming"
                            if exact_workout else None),
            "device_verified": False, "workout_verified": workout_verified,
            "calendar_verified": calendar_verified}


def read_garmin_swim(
    db: Database, assignment_id: UUID, *, demo: bool, expected_checkpoint_id: int | None = None,
) -> dict:
    with _transaction(db) as conn:
        checkpoint = db._get_current_planning_checkpoint(conn)
        if expected_checkpoint_id is not None and (
            checkpoint is None or checkpoint["id"] != expected_checkpoint_id
        ):
            raise PlanningBuildPreviewError("cycle_stale", "Цикл изменился. Обновите календарь.")
        row = _attempt(conn, str(assignment_id))
        receipt = previous_delivery = None
        verification_target_date = None
        if row is not None:
            stored = _binding(row)
            public = stored["public"]
            sent = SwimCalendarAssignment.model_validate(public["assignment"])
            current = next(
                (assignment for assignment in calendar_assignments(checkpoint["goal_plan_snapshot"])
                 if assignment.assignment_id == assignment_id),
                None,
            ) if checkpoint is not None else None
            receipt = json.loads(row["receipt_json"]) if row["receipt_json"] else _receipt(stored)
            if sent != current:
                previous_delivery = {"program_revision": sent.program_revision, "name": public["name"]}
                if (
                    current is not None
                    and sent.model_copy(update={"date": current.date}) == current
                    and receipt["status"] == "scheduled"
                    and receipt["target_date"] == sent.date.isoformat()
                ):
                    verification_target_date = current.date.isoformat()
    return {
        "enabled": not demo and not Settings.ACCEPTANCE_MODE and garmin_swim_mcp.configured_script() is not None,
        "receipt": receipt,
        "previous_delivery": previous_delivery,
        "verification_target_date": verification_target_date,
    }

def verify_moved_schedule(db: Database, assignment_id: UUID, checkpoint_id: int, *, demo: bool) -> dict:
    def read_bound_delivery():
        return read_garmin_swim(db, assignment_id, demo=demo, expected_checkpoint_id=checkpoint_id)

    bound = read_bound_delivery()
    receipt = bound["receipt"]
    current_date = bound["verification_target_date"]
    if current_date is None or receipt is None:
        raise PlanningBuildPreviewError("garmin_swim_date_ineligible", "Сверка даты для этого назначения недоступна.")
    if not bound["enabled"]:
        return {"status": "unavailable"}
    old_ids = garmin_swim_mcp.calendar_schedule_ids(receipt["workout_id"], receipt["target_date"])
    new_ids = garmin_swim_mcp.calendar_schedule_ids(receipt["workout_id"], current_date)
    if read_bound_delivery() != bound:
        raise PlanningBuildPreviewError("cycle_stale", "Отправка Garmin изменилась. Откройте панель заново.")

    if old_ids is None or new_ids is None:
        return {"status": "unavailable"}
    if not old_ids and len(new_ids) == 1 and new_ids[0] is not None:
        return {"status": "confirmed"}
    if not new_ids and len(old_ids) == 1 and old_ids[0] is not None:
        return {"status": "original"}
    return {"status": "unconfirmed"}


def fact_delivery_candidates(
    db: Database, canonical_activity_id: str, day: date,
) -> tuple[int | None, dict[int, tuple[SwimCalendarAssignment, list]]]:
    """Return unique verified deliveries that could have generated this Garmin activity."""
    with _transaction(db) as conn:
        links = conn.execute(
            """SELECT provider_activity_id, match_status FROM activity_provider_links
               WHERE canonical_activity_id=? AND provider='garmin'
               LIMIT 2""",
            (canonical_activity_id,),
        ).fetchall()
        if (len(links) != 1 or links[0]["match_status"] == "ambiguous"
                or not re.fullmatch(r"[1-9][0-9]{0,18}", str(links[0]["provider_activity_id"]))):
            return None, {}
        provider_id = int(links[0]["provider_activity_id"])
        head = db._get_current_planning_checkpoint(conn) or {}
        try:
            moved = {
                row.assignment_id: row
                for row in calendar_assignments(head.get("goal_plan_snapshot") or {})
                if row.date == day
            }
        except PlanningBuildPreviewError:
            moved = {}
        candidates = {}
        for workout_id, (assignment, steps) in verified_garmin_deliveries(conn).items():
            effective = assignment.model_copy(update={"date": day})
            if assignment.date == day or moved.get(assignment.assignment_id) == effective:
                candidates[workout_id] = effective, steps
        return provider_id, candidates


def verified_garmin_deliveries(
    conn: sqlite3.Connection,
) -> dict[int, tuple[SwimCalendarAssignment, list]]:
    """Read uniquely verified workout receipts and their frozen assignments."""
    candidates = {}
    counts: Counter[int] = Counter()
    for row in conn.execute(
        "SELECT * FROM garmin_swim_delivery_previews WHERE attempted=1 AND receipt_json IS NOT NULL",
    ):
        try:
            receipt = json.loads(row["receipt_json"])
            workout_id = receipt["workout_id"]
            if (type(workout_id) is not int or not 0 < workout_id < 2**63
                    or receipt.get("workout_verified") is not True
                    or receipt.get("status") not in {"workout_verified", "scheduled"}):
                continue
            counts[workout_id] += 1
            binding = _binding(row)
            assignment = SwimCalendarAssignment.model_validate(binding["public"]["assignment"])
            steps = binding["spec"]["steps"]
            if (receipt.get("preview_id") != row["preview_id"]
                    or receipt.get("assignment_id") != row["assignment_id"]
                    or row["assignment_id"] != str(assignment.assignment_id)
                    or receipt.get("target_date") != assignment.date.isoformat()
                    or binding["spec"]["schedule_date"] != assignment.date.isoformat()
                    or not isinstance(steps, list)):
                continue
            candidates[workout_id] = assignment, steps
        except (PlanningBuildPreviewError, ValueError, KeyError, TypeError):
            continue
    return {key: value for key, value in candidates.items() if counts[key] == 1}


def _read_draft(stored: dict) -> dict | None:
    try:
        draft = garmin_swim_mcp.call("get_swim_workout_draft", {"draft_id": stored["draft_id"]})
    except garmin_swim_mcp.GarminSwimBridgeError:
        return None
    if (draft.get("status") == "uploaded" and draft.get("payload_sha256") == stored["sha"]
            and isinstance(draft.get("result"), dict)):
        return draft["result"]
    return None


def _require_lap_draft(stored: dict, count: int) -> None:
    try:
        draft = garmin_swim_mcp.call("get_swim_workout_draft", {"draft_id": stored["draft_id"]})
    except garmin_swim_mcp.GarminSwimBridgeError:
        raise _lap_unavailable(status=409) from None
    if (draft.get("payload_sha256") != stored["sha"] or draft.get("steps") != stored["spec"]["steps"]
            or type(draft.get("lap_rest_count")) is not int or draft["lap_rest_count"] != count):
        raise _lap_unavailable(status=409)


def confirm_garmin_swim(db: Database, preview_id: UUID, *, demo: bool) -> dict:
    if not demo and not Settings.ACCEPTANCE_MODE:
        # A rolled-back gateway can reject LAP before a send. Check outside the write lock.
        with _transaction(db) as conn:
            candidate = _row(conn, preview_id)
            if candidate is None:
                raise PlanningBuildPreviewError("garmin_swim_preview_missing", "Предпросмотр Garmin не найден.", status=404)
            pending = _binding(candidate) if not candidate["attempted"] else None
        if pending is not None and (count := pending["public"].get("lap_rest_count", 0)):
            _require_lap_draft(pending, count)
    with _transaction(db, write=True) as conn:
        row = _row(conn, preview_id)
        if row is None:
            raise PlanningBuildPreviewError("garmin_swim_preview_missing", "Предпросмотр Garmin не найден.", status=404)
        stored = _binding(row)
        saved = json.loads(row["receipt_json"]) if row["receipt_json"] else None
        if saved is not None and saved["status"] in {"scheduled", "uploaded_unverified"}:
            return saved
        first = not row["attempted"]
        if first:
            if demo or Settings.ACCEPTANCE_MODE or garmin_swim_mcp.configured_script() is None:
                raise _unavailable()
            if utc_text(datetime.now(timezone.utc)) >= row["expires_at"]:
                raise PlanningBuildPreviewError("garmin_swim_preview_expired", "Срок предпросмотра Garmin истёк.")
            if _attempt(conn, row["assignment_id"]) is not None:
                raise _existing_attempt()
            _check_intervals_attempt(conn, row["assignment_id"])
            token, assignment, spec = _prepare(conn, UUID(row["assignment_id"]), stored["token"]["checkpoint_id"])
            if (token, assignment, spec) != (stored["token"], stored["public"]["assignment"], stored["spec"]):
                raise PlanningBuildPreviewError("cycle_stale", "Назначение изменилось. Обновите предпросмотр.")
            conn.execute("UPDATE garmin_swim_delivery_previews SET attempted=1 WHERE preview_id=?", (str(preview_id),))
    if first:
        mark_committed(db)
        try:
            result = garmin_swim_mcp.call("send_swim_workout", {"draft_id": stored["draft_id"],
                                                              "confirmation": f"ОТПРАВИТЬ {stored['draft_id']}"})
        except garmin_swim_mcp.GarminSwimBridgeError:
            result = _read_draft(stored)
        incoming = _receipt(stored, result)
    elif saved is not None and saved["status"] == "workout_verified":
        if demo or Settings.ACCEPTANCE_MODE or not garmin_swim_mcp.scheduled_on(saved["workout_id"], saved["target_date"]):
            return saved
        incoming = {**saved, "calendar_verified": True, "status": "scheduled"}
    else:
        result = None if demo or Settings.ACCEPTANCE_MODE else _read_draft(stored)
        incoming = _receipt(stored, result)
    with _transaction(db, write=True) as conn:
        current = _row(conn, preview_id)
        if current is not None and current["attempted"]:
            old = json.loads(current["receipt_json"]) if current["receipt_json"] else None
            if old is not None and old["status"] != "uncertain":
                if (old["status"], incoming["status"]) != ("workout_verified", "scheduled") or old["workout_id"] != incoming["workout_id"]:
                    return old
            conn.execute("UPDATE garmin_swim_delivery_previews SET receipt_json=? WHERE preview_id=?",
                         (canonical_json(incoming), str(preview_id)))
    mark_committed(db)
    return incoming
