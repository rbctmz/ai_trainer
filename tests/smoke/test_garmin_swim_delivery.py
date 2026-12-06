"""Exercise the grouped projection and the one-send application boundary."""

from datetime import date
from pathlib import Path
from uuid import UUID, uuid4

import pytest

from config.settings import Settings
from data.swim_program_store import confirm_preview, create_preview
from models.garmin_swim_delivery import project_garmin_swim
from models.planning_build_confirmation import PlanningBuildPreviewError
from models.swim_calendar import SwimCalendarRequest
from models.swim_delivery import SwimDeliveryUnsupported
from models.swim_program_documents import validate_program_document
from services import garmin_swim_delivery, garmin_swim_mcp, swim_delivery
from services.swim_calendar import confirm_calendar, preview_calendar
from tests.smoke._planning_cycle_regressions import TODAY, legacy_db
from tests.swim_delivery_fixtures import GarminSandbox, IntervalsSandbox, garmin_repeat_program


@pytest.fixture
def delivery(tmp_path, monkeypatch, request):
    fake = GarminSandbox()
    monkeypatch.setattr(Settings, "ACCEPTANCE_MODE", False)
    monkeypatch.setattr(garmin_swim_mcp, "configured_script", lambda: Path("fake"))
    monkeypatch.setattr(garmin_swim_mcp, "call", fake.call)
    db = legacy_db(tmp_path, monkeypatch, start=TODAY)
    program = garmin_repeat_program(open_rests=getattr(request, "param", False))
    saved = confirm_preview(db, create_preview(db, program, base_revision=0)["preview_id"])
    check = preview_calendar(db, SwimCalendarRequest.model_validate({
        "request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
        "operation": {"kind": "place", "program_id": saved["program_id"],
                      "program_revision": saved["revision"], "dates": {"one": "2026-10-17"}},
    }))
    receipt = confirm_calendar(db, check["preview_id"])
    return db, UUID(check["changes"][0]["after"]["assignment_id"]), receipt["checkpoint_id"], fake


def test_keeps_native_groups_and_leaf_fields_without_changing_source():
    raw = garmin_repeat_program()
    doc = validate_program_document(raw)
    result = project_garmin_swim(doc, "one", date(2026, 11, 28))
    group = result["steps"][0]
    assert (group["repetitions"], group["skip_last_rest"]) == (2, True)
    assert group["steps"][0] == {"type": "main", "distance_meters": 25, "stroke": "drill",
                                 "drill": "drill", "equipment": "fins", "description": "Synthetic swim"}
    assert group["steps"][1]["duration_seconds"] == 30
    assert doc == validate_program_document(raw)


@pytest.mark.parametrize(("mutation", "reason"), [("approximate_rest", "garmin_unsupported_rest"),
    ("unspecified_last_rest", "garmin_last_rest_unspecified"), ("second_equipment", "garmin_unsupported_equipment"),
    ("long_cue", "garmin_cue_too_long")])
def test_unrepresentable_steps_have_specific_errors(mutation, reason):
    raw = garmin_repeat_program()
    group = raw["workouts"][0]["steps"][0]
    if mutation == "approximate_rest":
        group["steps"][1].update(mode="approximate")
    elif mutation == "unspecified_last_rest":
        group["last_rest"] = "unspecified"
    elif mutation == "second_equipment":
        group["steps"][0]["equipment"].append("paddles")
    else:
        group["steps"][0]["instructions"] = "x" * 201
    with pytest.raises(SwimDeliveryUnsupported) as raised:
        project_garmin_swim(validate_program_document(raw), "one", date(2026, 11, 28))
    assert raised.value.code == reason


@pytest.mark.parametrize("delivery", [True], indirect=True)
def test_lap_preview_requires_gateway_to_preserve_open_rests(delivery):
    db, assignment, checkpoint, fake = delivery
    for unsupported_count in (None, 1, True):
        fake.lap_rest_count = unsupported_count
        with pytest.raises(PlanningBuildPreviewError) as error:
            garmin_swim_delivery.preview_garmin_swim(db, uuid4(), assignment, checkpoint)
        assert error.value.code == "garmin_swim_lap_unavailable"
    fake.lap_rest_count = 2
    request = uuid4()
    preview = garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    first, group, between, _ = preview["steps"]
    assert first == {"type": "rest", "until_lap_press": True, "description": ""}
    assert between == {"type": "rest", "until_lap_press": True, "description": "Спокойно\nВыдохи 3"}
    assert group["steps"][-1] == {"type": "rest", "duration_seconds": 30, "description": "Synthetic rest"}
    assert group["skip_last_rest"] is True
    assert (preview["lap_rest_count"], preview["fixed_rest_count"], preview["fixed_rest_seconds"]) == (2, 1, 30)
    assert "send_swim_workout" not in fake.calls
    fake.reject_lap_draft_read = True
    with pytest.raises(PlanningBuildPreviewError) as error:
        garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)
    assert error.value.code == "garmin_swim_lap_unavailable"
    assert error.value.status == 409
    assert "send_swim_workout" not in fake.calls
    fake.reject_lap_draft_read = False
    assert garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)["status"] == "scheduled"
    assert fake.calls.count("send_swim_workout") == 1


def test_pins_assignment_and_replays_exact_receipt_without_second_send(delivery):
    db, assignment, checkpoint, fake = delivery
    request = uuid4()
    preview = garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    assert preview == garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    assert fake.calls == ["preview_swim_workout"]
    assert (preview["distance_meters"], preview["fixed_rest_count"]) == (75, 1)
    assert preview["lap_rest_count"] == 0
    assert preview["assignment"]["program_revision"] == 1
    assert preview["schedule_date"] == "2026-10-17"
    other = swim_delivery.preview_swim_delivery(db, uuid4(), assignment, checkpoint)
    receipt = garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)
    assert receipt["status"] == "scheduled" and receipt["device_verified"] is False
    assert receipt == garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)
    assert garmin_swim_delivery.read_garmin_swim(db, assignment, demo=False)["receipt"] == receipt
    with pytest.raises(PlanningBuildPreviewError) as error:
        swim_delivery.confirm_swim_delivery(db, UUID(other["preview_id"]), client=IntervalsSandbox())
    assert error.value.code == "swim_delivery_garmin_attempt"
    assert fake.calls.count("send_swim_workout") == 1


@pytest.mark.parametrize("change", ["revision", "workout", "date"])
@pytest.mark.parametrize("uncertain", [False, True])
def test_delivery_receipt_is_distinguished_after_calendar_change(delivery, change, uncertain):
    db, assignment, checkpoint, fake = delivery
    request = uuid4()
    preview = garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    fake.lose_response = fake.hide_result = uncertain
    receipt = garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)
    assert receipt["status"] == ("uncertain" if uncertain else "scheduled")
    assert garmin_swim_delivery.read_garmin_swim(db, assignment, demo=False)["previous_delivery"] is None

    operation = {"kind": "move", "assignment_id": str(assignment), "date": "2026-10-18"}
    if change != "date":
        program_id = preview["assignment"]["program_id"]
        revision = 1
        if change == "revision":
            program = garmin_repeat_program()
            program["workouts"][0]["steps"][-1]["distance_meters"] = 50
            version = confirm_preview(db, create_preview(
                db, program, base_revision=1,
            )["preview_id"])
            revision = version["revision"]
        operation = {"kind": "substitute", "assignment_id": str(assignment),
                     "program_id": program_id, "program_revision": revision,
                     "workout_id": "two" if change == "workout" else "one"}

    changed = preview_calendar(db, SwimCalendarRequest.model_validate({
        "request_id": str(uuid4()), "expected_checkpoint_id": checkpoint, "operation": operation,
    }))
    confirm_calendar(db, changed["preview_id"])
    calls_before_read = list(fake.calls)
    status = garmin_swim_delivery.read_garmin_swim(db, assignment, demo=False)
    assert status["receipt"] == receipt
    assert status["verification_target_date"] == ("2026-10-18" if change == "date" and not uncertain else None)
    if status["verification_target_date"] is None:
        with pytest.raises(PlanningBuildPreviewError) as error:
            garmin_swim_delivery.verify_moved_schedule(
                db, assignment, db.get_current_planning_checkpoint()["id"], demo=False,
            )
        assert error.value.code == "garmin_swim_date_ineligible"
    assert status["previous_delivery"] == {
        "program_revision": 1, "name": preview["name"],
    }
    assert fake.calls == calls_before_read
    assert fake.calls.count("send_swim_workout") == 1


def test_timeout_can_recover_only_the_existing_draft(delivery):
    db, assignment, checkpoint, fake = delivery
    request = uuid4()
    garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    fake.lose_response = fake.hide_result = True
    assert garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)["status"] == "uncertain"
    with pytest.raises(PlanningBuildPreviewError) as error:
        garmin_swim_delivery.preview_garmin_swim(db, uuid4(), assignment, checkpoint)
    assert error.value.code == "garmin_swim_existing_attempt"
    fake.hide_result = False
    assert garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)["status"] == "scheduled"
    assert fake.calls == ["preview_swim_workout", "send_swim_workout", "get_swim_workout_draft", "get_swim_workout_draft"]


def test_changed_date_or_demo_does_not_start_send(delivery):
    db, assignment, checkpoint, fake = delivery
    request = uuid4()
    garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    with pytest.raises(PlanningBuildPreviewError):
        garmin_swim_delivery.confirm_garmin_swim(db, request, demo=True)
    moved = preview_calendar(db, SwimCalendarRequest.model_validate({
        "request_id": str(uuid4()), "expected_checkpoint_id": checkpoint,
        "operation": {"kind": "move", "assignment_id": str(assignment), "date": "2026-10-18"},
    }))
    confirm_calendar(db, moved["preview_id"])
    with pytest.raises(PlanningBuildPreviewError) as error:
        garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)
    assert error.value.code == "cycle_stale"
    assert fake.calls == ["preview_swim_workout"]


def test_bridge_uses_owned_executable_boundary_and_sanitizes_errors(tmp_path, monkeypatch):
    import json
    import subprocess
    import sys

    fake = tmp_path / "readonly_proxy.py"
    fake.touch()
    monkeypatch.setenv("GARMIN_SWIM_TEST_SECRET", "NEVER_FORWARDED")
    monkeypatch.setattr(Settings, "GARMIN_SWIM_MCP_SCRIPT", str(fake))

    def child(args, *, input, env, **kwargs):
        assert args == [sys.executable, str(fake), "--swim-delivery"]
        assert "GARMIN_SWIM_TEST_SECRET" not in env
        assert kwargs["check"]
        item = json.loads(input)
        if item["name"] != "preview_swim_workout":
            raise subprocess.CalledProcessError(1, args, stderr="Synthetic private stderr")
        return subprocess.CompletedProcess(args, 0, stdout=json.dumps({"result": item["arguments"]}))

    monkeypatch.setattr(garmin_swim_mcp.subprocess, "run", child)
    assert garmin_swim_mcp.call("preview_swim_workout", {"spec": {"name": "Бассейн"}}) == {
        "spec": {"name": "Бассейн"},
    }
    with pytest.raises(garmin_swim_mcp.GarminSwimBridgeError) as error:
        garmin_swim_mcp.call("get_swim_workout_draft", {"draft_id": "unsupported"})
    assert "Synthetic private stderr" not in str(error.value)


def test_delayed_calendar_receipt_is_verified_without_resending(delivery, monkeypatch):
    db, assignment, checkpoint, fake = delivery
    request = uuid4()
    garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    bridge = fake.call

    def late_ack(action, arguments):
        result = bridge(action, arguments)
        if action == "send_swim_workout":
            return {**result, "calendar_scheduled": False, "schedule_status": "sent_readback_unverified"}
        return result

    monkeypatch.setattr(garmin_swim_mcp, "call", late_ack)
    assert garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)["status"] == "workout_verified"
    arguments = []

    def scheduled_on(workout_id, day):
        arguments.append((workout_id, day))
        return len(arguments) > 1

    monkeypatch.setattr(garmin_swim_mcp, "scheduled_on", scheduled_on)
    assert garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)["status"] == "workout_verified"
    assert garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)["status"] == "scheduled"
    assert garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)["status"] == "scheduled"
    assert arguments == [(123, "2026-10-17")] * 2
    assert fake.calls.count("send_swim_workout") == 1


@pytest.mark.parametrize(("associated_workout_id", "moved"), [(123, False), (123, True), (999, False)])
def test_card_joins_direct_delivery_through_exact_garmin_workout_id(
    delivery, monkeypatch, associated_workout_id, moved,
):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    from api.deps import get_database
    from api.routers.activities import router
    from models.activity_intervals import normalize_garmin_splits_payload
    from services.activity_ingest import normalize_provider_activity

    db, assignment, checkpoint, _ = delivery
    preview = garmin_swim_delivery.preview_garmin_swim(db, uuid4(), assignment, checkpoint)
    garmin_swim_delivery.confirm_garmin_swim(db, UUID(preview["preview_id"]), demo=False)
    activity_day = "2026-10-18" if moved else "2026-10-17"
    if moved:
        move = preview_calendar(db, SwimCalendarRequest.model_validate({
            "request_id": str(uuid4()), "expected_checkpoint_id": checkpoint,
            "operation": {"kind": "move", "assignment_id": str(assignment), "date": activity_day},
        }))
        confirm_calendar(db, move["preview_id"])
    row = normalize_provider_activity({
        "activity_id": "4321", "date": activity_day, "sport": "lap_swimming",
        "duration_minutes": 5, "distance_km": 0.075,
    }, "garmin")
    db.write_provider_activity(row.canonical, row.link(), primary_source="garmin")
    laps = {"activityId": 4321, "lapDTOs": [
        {"wktStepIndex": step, "wktIndex": 0, "distance": distance,
         "movingDuration": active, "elapsedDuration": elapsed}
        for step, distance, active, elapsed in [(0, 25, 40, 40), (1, 0, 0, 30),
                                                  (0, 25, 41, 41), (3, 25, 30, 30)]
    ]}
    cached = normalize_garmin_splits_payload(laps)
    db.save_activity_intervals("4321", cached)
    reads = []

    def read(action, activity_id):
        reads.append(action)
        assert activity_id == 4321
        if action == "get_activity":
            return {"activityId": 4321, "metadataDTO": {"associatedWorkoutId": associated_workout_id},
                    "summaryDTO": {"startTimeLocal": f"{activity_day}T12:30:00"}}
        assert action == "get_activity_splits"
        return laps

    monkeypatch.setattr(garmin_swim_mcp, "read_activity", read, raising=False)
    app = FastAPI()
    app.include_router(router)
    app.dependency_overrides[get_database] = lambda: db
    with TestClient(app) as client:
        quick = client.get("/api/activities/4321?defer_garmin_swim=true")
        assert quick.status_code == 200
        assert reads == []
        assert quick.json()["activity"]["swim_series_pending"] is True
        assert quick.json()["activity"]["swim_series_fact"] is None
        deferred = client.get("/api/activities/4321/swim-series")
        assert deferred.status_code == 200
        deferred_reads = list(reads)
        reads.clear()
        response = client.get("/api/activities/4321")
    assert response.status_code == 200
    fact = response.json()["activity"]["swim_series_fact"]
    assert deferred.json()["swim_series_fact"] == fact
    assert deferred_reads == reads
    if associated_workout_id == 999:
        assert fact is None
        assert reads == ["get_activity"]
    else:
        assert fact["source"] == "garmin"
        assert fact["target_date"] == activity_day
        assert fact["matched_swims"] == 3
        assert [step["observation_indices"] for step in fact["steps"]] == [[0], [1], [2], [3]]
        assert fact["steps"][1]["rest_seconds"] == 30
        assert reads == ["get_activity", "get_activity_splits"]
    assert db.get_activity_intervals("4321") == cached


@pytest.mark.parametrize(("old", "new", "expected"), [
    ((101,), (), "original"),
    ((), (101,), "confirmed"),
    ((101,), (102,), "unconfirmed"),
    ((), (), "unconfirmed"),
    ((), (101, 102), "unconfirmed"),
    ((), (None,), "unconfirmed"),
    (None, (101,), "unavailable"),
])
def test_read_back_moved_schedule_without_changing_receipt(delivery, monkeypatch, old, new, expected):
    db, assignment, checkpoint, fake = delivery
    request = uuid4()
    before = garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    receipt = garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)
    moved = preview_calendar(db, SwimCalendarRequest.model_validate({
        "request_id": str(uuid4()), "expected_checkpoint_id": checkpoint,
        "operation": {"kind": "move", "assignment_id": str(assignment), "date": "2026-10-18"},
    }))
    updated = confirm_calendar(db, moved["preview_id"])
    reads = []

    def schedule_ids(workout_id, day):
        assert workout_id == receipt["workout_id"]
        reads.append(day)
        return old if day == before["schedule_date"] else new

    monkeypatch.setattr(garmin_swim_mcp, "calendar_schedule_ids", schedule_ids, raising=False)
    calls = list(fake.calls)
    assert garmin_swim_delivery.verify_moved_schedule(
        db, assignment, updated["checkpoint_id"], demo=False,
    ) == {"status": expected}
    assert reads == ["2026-10-17", "2026-10-18"]
    assert fake.calls == calls
    assert garmin_swim_delivery.read_garmin_swim(db, assignment, demo=False)["receipt"] == receipt


def test_moved_schedule_result_is_rejected_if_calendar_changes_during_read(delivery, monkeypatch):
    db, assignment, checkpoint, _ = delivery
    request = uuid4()
    garmin_swim_delivery.preview_garmin_swim(db, request, assignment, checkpoint)
    garmin_swim_delivery.confirm_garmin_swim(db, request, demo=False)

    def move(base, day):
        command = SwimCalendarRequest.model_validate({
            "request_id": str(uuid4()), "expected_checkpoint_id": base,
            "operation": {"kind": "move", "assignment_id": str(assignment), "date": day},
        })
        return confirm_calendar(db, preview_calendar(db, command)["preview_id"])["checkpoint_id"]

    checkpoint = move(checkpoint, "2026-10-18")

    def read_schedule_ids(_, day):
        if day == "2026-10-18":
            move(checkpoint, "2026-10-19")
            return (101,)
        return ()

    monkeypatch.setattr(garmin_swim_mcp, "calendar_schedule_ids", read_schedule_ids)
    with pytest.raises(PlanningBuildPreviewError) as error:
        garmin_swim_delivery.verify_moved_schedule(db, assignment, checkpoint, demo=False)
    assert error.value.code == "cycle_stale"


@pytest.mark.parametrize(("payloads", "expected"), [
    (["No workouts scheduled between 2026-10-17 and 2026-10-17."], ()),
    (["Error retrieving scheduled workouts: unavailable"], None),
    (['[{"workoutId":123,"scheduleDate":"2026-10-17","scheduledWorkoutId":12}]'], (12,)),
    (['{"workoutId":900,"scheduleDate":"2026-10-17"}',
      '{"workoutId":123,"scheduleDate":"2026-10-17","scheduledWorkoutId":12}'], (12,)),
    (['{"workoutId":123,"scheduleDate":"2026-10-17"}'], (None,)),
    (['{"workoutId":123,"scheduleDate":"2026-10-18","scheduledWorkoutId":12}'], None),
    ([], None),
])
def test_calendar_read_distinguishes_empty_from_unavailable(payloads, expected):
    result = {"content": [{"type": "text", "text": value} for value in payloads]}
    assert garmin_swim_mcp._calendar_schedule_ids(result, 123, "2026-10-17") == expected
