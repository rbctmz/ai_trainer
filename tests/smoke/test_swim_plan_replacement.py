"""Exact authored-for-generated replacement through the selected-cycle API."""

from uuid import uuid4

import pytest

from data.swim_program_store import confirm_preview, create_preview
from models.planning_checkpoints import build_planning_checkpoint, restore_goal_plan_from_checkpoint
from tests.smoke._planning_cycle_regressions import TODAY, client_for, legacy_db, plan
from tests.smoke._swim_program_fixtures import example_program


ROOT = "/api/planning/swim-calendar"


@pytest.fixture
def swim_day(tmp_path, monkeypatch):
    goal = plan(TODAY)
    day = goal["session_templates"][0]
    target = {**day, "sport": "swim", "session_focus": "Planned swim", "total_tss": 20}
    neighbor = {**target}
    run = {**day, "total_tss": 20}
    day.update(target, sessions=[target, neighbor, run], total_tss=60)
    goal["daily_plan"][0] = (goal["daily_plan"][0][0], 60, {"swim": 40, "run": 20})
    db = legacy_db(tmp_path, monkeypatch, payloads=[build_planning_checkpoint(goal)])
    saved = confirm_preview(db, create_preview(db, example_program(), base_revision=0)["preview_id"])
    return db, saved


def request(db, operation):
    return {"request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
            "operation": operation}


def current_sessions(checkpoint):
    return restore_goal_plan_from_checkpoint(checkpoint)["session_templates"][0]["sessions"]


def test_replaces_only_the_selected_twin_and_reuses_existing_authored_assignment(swim_day):
    db, saved = swim_day
    initial = db.get_current_planning_checkpoint()
    target, sibling, run = current_sessions(initial)
    program = {"program_id": saved["program_id"], "program_revision": saved["revision"]}
    with client_for(db) as client:
        added = client.post(f"{ROOT}/preview", json=request(
            db, {"kind": "place", **program, "dates": {"one": TODAY.isoformat()}},
        )).json()
        response = client.post(f"{ROOT}/confirm", json={"preview_id": added["preview_id"], "confirm": True})
        assert response.status_code == 200, response.text
        before = db.get_current_planning_checkpoint()
        assert current_sessions(before) == [target, sibling, run]
        authored = client.get(ROOT).json()["assignments"][0]

        command = request(db, {"kind": "replace_generated", **program, "workout_id": "one",
                               "session_id": target["session_id"], "date": TODAY.isoformat()})
        preview = client.post(f"{ROOT}/preview", json=command)
        assert preview.status_code == 200, preview.text
        shown = preview.json()
        assert shown["replacement"]["before"]["session_id"] == target["session_id"]
        assert shown["replacement"]["after"]["assignment_id"] == authored["assignment_id"]
        assert db.get_current_planning_checkpoint() == before
        confirmed = client.post(f"{ROOT}/confirm", json={"preview_id": shown["preview_id"], "confirm": True})
        assert confirmed.status_code == 200, confirmed.text
        assert client.post(f"{ROOT}/confirm", json={"preview_id": shown["preview_id"], "confirm": True}).json()[
            "checkpoint_id"
        ] == confirmed.json()["checkpoint_id"]
        active = db.get_current_planning_checkpoint()
        assert [row["session_id"] for row in current_sessions(active)] == [sibling["session_id"], run["session_id"]]
        assert active["goal_plan_snapshot"]["daily_plan"][0]["total_tss"] == 40
        assert db.get_planning_checkpoint(before["id"]) == before
        assert client.get(ROOT).json()["assignments"] == [authored]


def test_stale_preview_and_wrong_session_cannot_change_active_plan(swim_day):
    db, saved = swim_day
    initial = db.get_current_planning_checkpoint()
    target, _, run = current_sessions(initial)
    correct = {"kind": "replace_generated", "program_id": saved["program_id"],
               "program_revision": saved["revision"], "workout_id": "one",
               "session_id": target["session_id"], "date": TODAY.isoformat()}
    with client_for(db) as client:
        for wrong in ({"session_id": run["session_id"]}, {"date": "2026-10-17"}):
            rejected = client.post(f"{ROOT}/preview", json=request(db, {**correct, **wrong}))
            assert rejected.status_code == 409 and rejected.json()["code"] == "swim_calendar_target_changed"
        prepared = client.post(f"{ROOT}/preview", json=request(db, correct))
        assert prepared.status_code == 200, prepared.text
        added = client.post(f"{ROOT}/preview", json=request(db, {
            "kind": "place", "program_id": saved["program_id"],
            "program_revision": saved["revision"], "dates": {"two": TODAY.isoformat()},
        })).json()
        committed = client.post(f"{ROOT}/confirm", json={"preview_id": added["preview_id"], "confirm": True})
        assert committed.status_code == 200, committed.text
        stale = client.post(f"{ROOT}/confirm", json={"preview_id": prepared.json()["preview_id"], "confirm": True})
        assert stale.status_code == 409 and stale.json()["code"] == "cycle_stale"
        assert current_sessions(db.get_current_planning_checkpoint()) == current_sessions(initial)


def test_restoring_generated_plan_keeps_retirement_and_survivor_identity(swim_day):
    from api.planning_service import restore_history_version

    db, saved = swim_day
    initial = db.get_current_planning_checkpoint()
    target, sibling, run = current_sessions(initial)
    with client_for(db) as client:
        prepared = client.post(f"{ROOT}/preview", json=request(db, {
            "kind": "replace_generated", "program_id": saved["program_id"],
            "program_revision": saved["revision"], "workout_id": "one",
            "session_id": target["session_id"], "date": TODAY.isoformat(),
        }))
        assert prepared.status_code == 200, prepared.text
        committed = client.post(f"{ROOT}/confirm", json={"preview_id": prepared.json()["preview_id"], "confirm": True})
        assert committed.status_code == 200, committed.text
        cycle = client.get("/api/planning/cycles/current").json()
    restore_history_version(
        db, checkpoint_id=initial["id"], base_checkpoint_id=committed.json()["checkpoint_id"],
        expected_cycle_id=cycle["cycle_id"], expected_cycle_revision=cycle["cycle_revision"],
        expected_selection_revision=cycle["selection_revision"],
    )
    active = db.get_current_planning_checkpoint()
    assert [row["session_id"] for row in current_sessions(active)] == [sibling["session_id"], run["session_id"]]
    assert db.get_planning_checkpoint(initial["id"]) == initial


def test_removing_primary_leaves_identical_last_session_and_can_empty_day(swim_day):
    from models.swim_plan_replacement import apply_session_replacements

    db, _ = swim_day
    goal = restore_goal_plan_from_checkpoint(db.get_current_planning_checkpoint())
    target, twin, run = goal["session_templates"][0]["sessions"]
    common = {"date": TODAY.isoformat(), "assignment_id": str(uuid4())}
    goal["swim_session_replacements"] = [{**common, "session_id": target["session_id"]}]
    # Cover the cardinality transition separately from the multi-session route.
    goal["session_templates"][0]["sessions"].remove(run)
    survivor = apply_session_replacements(goal)
    assert survivor["session_templates"][0]["session_id"] == twin["session_id"]
    assert survivor["session_templates"][0]["sessions"][0]["session_id"] == twin["session_id"]
    survivor["swim_session_replacements"].append({**common, "session_id": twin["session_id"]})
    empty_day = apply_session_replacements(survivor)
    assert empty_day["daily_plan"][0][1:] == (0, {})
    template = empty_day["session_templates"][0]
    assert template["sessions"] == [] and template["sport"] == "off"
    assert "session_id" not in template
