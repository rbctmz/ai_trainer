"""Owned E2E app only: synthetic native calls through the real Coach/store routes.

This is transport/UI integration evidence, not live model interpretation evidence.
Never import this module into the production application.
"""

import json
import os

from scripts.scratch_runtime import validate_acceptance_child_environment
from scripts.scratch_runtime import scope_from_environment

if os.environ.get("AI_TRAINER_E2E_SCOPE") != "1" or scope_from_environment() is None:
    raise RuntimeError("swim acceptance requires an owned E2E scope")
validate_acceptance_child_environment(dict(os.environ))

from api.main import app  # noqa: E402,F401
from api.deps import get_database  # noqa: E402
from api.routers import coach  # noqa: E402
from fastapi import Depends  # noqa: E402
from data.database import Database  # noqa: E402
from uuid import UUID  # noqa: E402
from tests.e2e import (  # noqa: E402
    swim_clarification_scenario, swim_exercise_scenario, swim_question_scenario, swim_series_repair_scenario,
)
from tests.smoke._swim_import_fixtures import (  # noqa: E402
    CUE_SOURCE, SERIES_WEEK, coach_cue_content, exact_program_v2, flat_series_week,
)
from services import garmin_swim_mcp, swim_delivery  # noqa: E402
from tests.swim_delivery_fixtures import (  # noqa: E402
    GARMIN_SPLIT_ROUNDS_FINISH, GARMIN_SPLIT_ROUNDS_START, GarminSandbox, IntervalsSandbox,
)
from utils.athlete_time import athlete_local_date  # noqa: E402


class SyntheticNativeProvider:
    """Only the named anonymous fixture; no network, environment or AI SDK."""

    def supports_native_tools(self):
        return True

    def generate_with_tools(self, messages, tools, system_prompt=""):
        draft = json.loads(system_prompt.split("\nSOURCE_DATA_JSON\n", 1)[1])
        if draft["source_text"] == "E2E: 100 м свободно" and draft["document"] is None:
            return {"text": "UNTRUSTED_PROVIDER_CANARY", "tool_calls": [], "provider_error": "payment_required"}
        if draft["source_text"] in (swim_exercise_scenario.INITIAL, swim_exercise_scenario.REPARSE):
            return swim_exercise_scenario.respond(draft["source_text"], messages)
        if draft["source_text"] in swim_series_repair_scenario.SOURCES:
            return swim_series_repair_scenario.respond(draft["source_text"], messages, system_prompt)
        if draft["source_text"] == swim_question_scenario.SOURCE:
            return swim_question_scenario.respond(messages, system_prompt)
        if draft["source_text"] == swim_clarification_scenario.SOURCE:
            return swim_clarification_scenario.respond(messages)
        if draft["source_text"] == SERIES_WEEK:
            # One provider instance per HTTP turn. The first reply can be a
            # redundant question, but a bounded retry may return a valid parse.
            if draft["document"] is None and messages[-1]["role"] == "user":
                reply = messages[-1]["content"]
                if reply == "Один раз после всех кругов." and not getattr(self, "asked_again", False):
                    self.asked_again = True
                    return {"text": "", "tool_calls": [{
                        "id": "repeat-question", "name": "ask_swim_import_question",
                        "arguments": {"question": (
                            "Уточните, пожалуйста, в ДЗ 1, блок «4 круга», строка «100 м купание» — "
                            "плыть в каждом круге или один раз после всех кругов?"
                        )},
                    }]}
                if reply in {"В каждом круге.", "Один раз как заминка в конце"}:
                    return {"text": "", "tool_calls": [{
                        "id": "rest-question", "name": "ask_swim_import_question",
                        "arguments": {"question": "Сколько выдохов между сотнями в ДЗ 2?"},
                    }]}
            calls = [] if messages[-1]["role"] == "tool" else [{
                "id": "parse-week", "name": "parse_swim_import",
                "arguments": {"content": flat_series_week()},
            }]
            return {"text": "", "tool_calls": calls}
        if draft["source_text"] == CUE_SOURCE:
            calls = [] if messages[-1]["role"] == "tool" else [{
                "id": "parse-cues", "name": "parse_swim_import",
                "arguments": {"content": coach_cue_content()},
            }]
            return {"text": "", "tool_calls": calls}
        document = exact_program_v2()
        if draft["source_text"] != document["source_text"]:
            raise RuntimeError("unsupported synthetic source")
        if messages[-1]["role"] == "tool":
            return {"text": "UNTRUSTED_COMPLETION_CANARY saved and sent", "tool_calls": []}
        message = messages[-1]["content"]
        if draft["document"] is None:
            calls = [
                {"id": "parse", "name": "parse_swim_import", "arguments": {
                    "content": {key: document[key] for key in ("title", "source_spans", "workouts")}
                }},
                {"id": "question", "name": "ask_swim_import_question", "arguments": {
                    "question": "Оставить бассейн 25 м или выбрать 50 м?"
                }},
            ]
        elif message == "Первую тренировку в бассейне 50 м":
            calls = [{"id": "context", "name": "patch_swim_import", "arguments": {
                "operation": {"op": "set_context", "workout_id": "one", "environment": "pool", "pool_length_meters": 50}
            }}]
        else:
            calls = [{"id": "question", "name": "ask_swim_import_question", "arguments": {
                "question": "Какой элемент программы нужно изменить?"
            }}]
        return {"text": "", "tool_calls": calls}


coach.resolve_provider = lambda _: SyntheticNativeProvider()


@app.post("/_e2e/swim-previews/{preview_id}/expire")
def expire_preview(preview_id: UUID, db: Database = Depends(get_database)):
    """Explicit owned-test fault, never registered by api.main production imports."""
    conn = db._connect()
    try:
        conn.execute("UPDATE swim_program_previews SET expires_at=? WHERE preview_id=?", ("2000-01-01T00:00:00+00:00", str(preview_id)))
        conn.commit()
    finally:
        conn.close()
    return {"expired": str(preview_id)}


delivery_transport = IntervalsSandbox()
swim_delivery.get_client = lambda: delivery_transport


@app.get("/_e2e/swim-delivery-state")
def swim_delivery_state():
    return {"creates": delivery_transport.creates}


garmin_transport = GarminSandbox(report_open_rests=True)
garmin_transport.defer_calendar = True
garmin_swim_mcp.configured_script = lambda: "synthetic"
garmin_swim_mcp.call = garmin_transport.call
garmin_swim_mcp.scheduled_on = garmin_transport.scheduled_on


@app.get("/_e2e/garmin-swim-delivery-state")
def garmin_swim_delivery_state():
    return {"creates": garmin_transport.calls.count("send_swim_workout"), "date_reads": _garmin_date_reads}


_garmin_manual_date = None
_garmin_date_reads = 0


@app.post("/_e2e/garmin-swim-manual-date")
def set_garmin_manual_date(day: str):
    global _garmin_manual_date, _garmin_date_reads
    _garmin_manual_date = day
    _garmin_date_reads = 0
    return {"date": day}


def synthetic_garmin_calendar_ids(workout_id: int, day: str):
    global _garmin_date_reads
    _garmin_date_reads += 1
    assert workout_id == 123
    return (42,) if day == _garmin_manual_date else ()


garmin_swim_mcp.calendar_schedule_ids = synthetic_garmin_calendar_ids


def synthetic_garmin_activity(action: str, activity_id: int) -> dict | None:
    if activity_id not in {987654, 987655}:
        return None
    if action == "get_activity":
        return {"activityId": activity_id, "metadataDTO": {"associatedWorkoutId": 123},
                "summaryDTO": {"startTimeLocal": f"{athlete_local_date()}T12:30:00"}}
    if activity_id == 987655:
        return {"activityId": activity_id, "lapDTOs": [
            {
                "wktIndex": 0, "wktStepIndex": index, "distance": metres,
                "movingDuration": metres or 1, "elapsedDuration": metres or 1,
            }
            for index, metres in (*GARMIN_SPLIT_ROUNDS_START, *GARMIN_SPLIT_ROUNDS_FINISH)
        ]}
    return {"activityId": activity_id, "lapDTOs": [
        {"wktIndex": 0, "wktStepIndex": step, "distance": metres,
         "movingDuration": active, "elapsedDuration": elapsed}
        for step, metres, active, elapsed in [(0, 50, 50, 50), (1, 0, 0, 30),
                                              (0, 25, 40, 40), (3, 25, 25, 25)]
    ]}


garmin_swim_mcp.read_activity = synthetic_garmin_activity
