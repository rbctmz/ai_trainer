"""A confirmed trainer workout gets one activity and one share of load."""

from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

from api.planning_service import week_by_week_plan
from api.today_snapshot import build_today_decision_snapshot
from models.plan_actual_reconciliation import build_reconciliation
from models.session_identity import ensure_session_identities
from services.session_projection import session_projection_at
from models.swim_calendar import SwimCalendarRequest
from services import garmin_swim_delivery, garmin_swim_mcp
from services.activity_ingest import ingest_provider_activity, normalize_provider_activity
from services.intervals_sync import sync_intervals_data
from services.swim_calendar import confirm_calendar, preview_calendar
from services.swim_delivery import confirm_swim_delivery
from services.swim_workout_fact import sync_garmin_swim_references
from tests.smoke._planning_cycle_regressions import pin_clock, plan
from tests.smoke.test_garmin_swim_delivery import delivery as delivery
from tests.smoke.test_m1_coexistence import _StubbedClient
from tests.smoke.test_swim_delivery_calendar import _preview_delivery, place_assignment
from tests.smoke.test_swim_delivery_calendar import assignment as assignment
from tests.swim_delivery_fixtures import IntervalsSandbox

DAY = "2026-10-17"


def _saved_pair(assignment):
    preview = _preview_delivery(assignment)
    return confirm_swim_delivery(
        assignment[0], preview["preview_id"], client=IntervalsSandbox()
    )["provider_event_id"]


def _ingest_intervals(db, provider_id, event_id, *, tss=58.1):
    candidate = normalize_provider_activity({
        "id": provider_id,
        "type": "Swim",
        "name": "Переименованный заплыв",
        "start_date_local": f"{DAY}T11:00:00",
        "elapsed_time": 4248,
        "icu_training_load": tss,
        "paired_event_id": event_id,
    }, "intervals")
    return ingest_provider_activity(db, candidate, primary_source="intervals")["canonical_activity_id"]


def _snapshot(db):
    response = week_by_week_plan(db)
    (week,) = response["weeks"]
    day = next(day for day in week["days"] if day["date"] == DAY)
    (swim,) = response["authored_swim"]["assignments"]
    return week, day, swim


def test_weeks_credit_verified_intervals_workout_without_looking_up_splits(assignment, monkeypatch):
    db, _, _ = assignment
    activity_id = _ingest_intervals(db, "i-swim", _saved_pair(assignment))
    assert db.get_activity_intervals(activity_id) is None
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))

    week, day, swim = _snapshot(db)

    assert swim["tss"] is None
    assert swim["fact"] == {"activity_id": activity_id, "tss": 58.1, "duration_minutes": 70.8}
    assert (day["actual_tss"], day["unplanned_tss"]) == (58.1, 0)
    assert (week["actual_tss"], week["unplanned_tss"]) == (58.1, 0)
    assert week["completion_percent"] == 0
    assert week["remaining_tss"] == week["target_tss"]
    assert day["date"] == swim["date"]
    today = build_today_decision_snapshot(db, today=date.fromisoformat(DAY))
    session_id = today["session"]["sessions"][0]["session_id"]
    neighbor = session_projection_at(db, session_id=session_id)
    assert neighbor["fact"]["actual_activity_ids"] == []
    assert neighbor["load"]["day_total_tss"] == 58.1
    tomorrow = build_today_decision_snapshot(db, today=date.fromisoformat(DAY) + timedelta(days=1))
    assert tomorrow["yesterday"]["total_actual_tss"] == 58.1
    assert tomorrow["yesterday"]["activities"] == 1
    assert tomorrow["yesterday"]["unplanned_tss"] == 0


def test_today_keeps_authored_completion_separate_from_neighbor_feedback(assignment, monkeypatch):
    db, assigned, _ = assignment
    event_id = _saved_pair(assignment)
    recorded = _ingest_intervals(db, "i-swim", event_id, tss=None)
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))

    def read():
        snapshot = build_today_decision_snapshot(db, today=date.fromisoformat(DAY))
        (row,) = snapshot["authored_swim"]["assignments"]
        assert row["assignment_id"] == assigned["assignment_id"]
        assert row["tss"] is None
        assert all(recorded not in prompt["actual_activity_ids"] for prompt in snapshot["feedback"]["prompts"])
        return row

    assert read()["fact"] == _snapshot(db)[2]["fact"] == {
        "activity_id": recorded, "duration_minutes": 70.8, "tss": None,
    }
    _ingest_intervals(db, "i-other", event_id)
    assert "fact" not in read()


def test_same_sport_authoritative_swim_never_becomes_auto_feedback(tmp_path, monkeypatch):
    from models.planning_checkpoints import build_planning_checkpoint
    from tests.smoke._planning_cycle_regressions import legacy_db

    day = date.fromisoformat(DAY)
    goal = plan(day)
    goal["session_templates"][0]["sport"] = "swim"
    goal["daily_plan"][0] = (goal["daily_plan"][0][0], 20, {"swim": 20})
    db = legacy_db(tmp_path, monkeypatch, payloads=[build_planning_checkpoint(goal)])
    assignment = place_assignment(db)
    activity = _ingest_intervals(db, "i-swim", _saved_pair(assignment))
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))
    today = build_today_decision_snapshot(db, today=day)
    assert today["authored_swim"]["assignments"][0]["fact"]["activity_id"] == activity
    assert today["yesterday"]["current_day_rows"][0]["actual_activity_ids"] == []
    assert all(activity not in item["actual_activity_ids"] for item in today["feedback"]["prompts"])
    sid = today["session"]["sessions"][0]["session_id"]
    assert session_projection_at(db, session_id=sid)["fact"]["actual_activity_ids"] == []


def test_today_skips_swim_fact_from_other_checkpoint(assignment, monkeypatch):
    db, assigned, checkpoint = assignment
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))
    monkeypatch.setattr("api.today_snapshot.reconciliation_at", lambda *args, **kwargs: {
        "has_plan": True, "base_checkpoint_id": checkpoint + 1, "as_of": DAY,
        "authored_swim_facts": {assigned["assignment_id"]: {"activity_id": "wrong"}},
    })
    today = build_today_decision_snapshot(db, today=date.fromisoformat(DAY))
    assert "fact" not in today["authored_swim"]["assignments"][0]


def test_direct_garmin_retries_existing_activity_and_weeks_stay_offline(delivery, monkeypatch):
    db, assignment_id, checkpoint, _provider = delivery
    preview = garmin_swim_delivery.preview_garmin_swim(db, uuid4(), assignment_id, checkpoint)
    receipt = garmin_swim_delivery.confirm_garmin_swim(db, UUID(preview["preview_id"]), demo=False)
    recorded = normalize_provider_activity({
        "activity_id": "4321", "date": DAY, "sport": "lap_swimming",
        "duration_minutes": 70.8, "tss": 58.1, "tss_method": "pace_tss_swim",
    }, "garmin")
    ingest_provider_activity(db, recorded, primary_source="garmin")
    competing = normalize_provider_activity({
        "activity_id": "1234", "date": DAY, "sport": "lap_swimming", "tss": 8.0,
    }, "garmin")
    ingest_provider_activity(db, competing, primary_source="garmin")
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))
    reads = []

    def summary(action, activity_id):
        reads.append((action, activity_id))
        if activity_id == 1234:
            return None
        associated = {} if reads.count((action, activity_id)) == 1 else {
            "associatedWorkoutId": receipt["workout_id"],
        }
        return {
            "activityId": activity_id,
            "metadataDTO": associated,
            "summaryDTO": {"startTimeLocal": f"{DAY}T09:00:00"},
        }

    monkeypatch.setattr(garmin_swim_mcp, "read_activity", summary)
    sync_garmin_swim_references(db, as_of=date.fromisoformat(DAY))
    assert _snapshot(db)[2].get("fact") is None
    sync_garmin_swim_references(db, as_of=date.fromisoformat(DAY))
    ingest_provider_activity(db, recorded, primary_source="garmin")
    sync_garmin_swim_references(db, as_of=date.fromisoformat(DAY))
    monkeypatch.setattr(garmin_swim_mcp, "configured_script", lambda: None)

    week, day, swim = _snapshot(db)
    assert db.get_activity_intervals("4321") is None
    assert reads == [("get_activity", 1234), ("get_activity", 4321)] * 2 + [("get_activity", 1234)]
    assert swim["fact"] == {"activity_id": "4321", "duration_minutes": 70.8, "tss": 58.1}
    assert (week["actual_tss"], day["actual_tss"], day["unplanned_tss"]) == (58.1, 58.1, 8)


def test_authored_identity_beats_heuristic_but_respects_manual_ownership():
    day = date.fromisoformat(DAY)
    daily = plan(day, days=1)
    day_time, target_tss, _ = daily["daily_plan"][0]
    daily["daily_plan"][0] = (day_time, target_tss, {"swim": target_tss})
    daily["session_templates"][0]["sport"] = "swim"
    goal = ensure_session_identities(daily)
    session_id = goal["session_templates"][0].get("sessions", [goal["session_templates"][0]])[0]["session_id"]
    activities = [{"activity_id": "recorded", "date": DAY, "sport": "swim", "tss": 25}]
    args = {"as_of": day, "weeks": 1, "base_checkpoint_id": 1, "authored_matches": {"recorded": "authored"}}

    automatic = build_reconciliation(goal, activities, **args)
    assert automatic["rows"][0]["actual_activity_ids"] == []
    assert automatic["authored_swim_facts"]["authored"]["activity_id"] == "recorded"
    assert automatic["unplanned_activities"] == []
    assert automatic["metrics"]["matched_actual_tss"] == 25

    manual = build_reconciliation(goal, activities, **args, ledger_rows=[{
        "target_key": f"session:{session_id}", "match_status": "matched",
        "match_method": "user_confirmed", "actual_activity_ids": ["recorded"],
    }])
    assert manual["rows"][0]["actual_activity_ids"] == ["recorded"]
    assert "authored_swim_facts" not in manual
    assert manual["unplanned_activities"] == []
    assert manual["metrics"]["matched_actual_tss"] == 25


def test_distinct_activities_cannot_share_one_assignment_and_missing_tss_is_nullable(assignment, monkeypatch):
    db, _, _ = assignment
    event_id = _saved_pair(assignment)
    activity_id = _ingest_intervals(db, "i-swim", event_id, tss=None)
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))
    assert _snapshot(db)[2]["fact"] == {"activity_id": activity_id, "tss": None, "duration_minutes": 70.8}
    assert _snapshot(db)[1]["actual_tss"] is None

    _ingest_intervals(db, "i-other", event_id)
    _, day, swim = _snapshot(db)
    assert "fact" not in swim
    assert day["unplanned_tss"] == 58.1
    assert len(day["unplanned_activities"]) == 2

    _ingest_intervals(db, "i-other", None)
    _, day, swim = _snapshot(db)
    assert swim["fact"]["activity_id"] == activity_id
    assert day["unplanned_tss"] == 58.1


def test_intervals_sync_enriches_a_direct_garmin_workout_without_second_provider_import(delivery, monkeypatch):
    db, assignment_id, checkpoint, _provider = delivery
    preview = garmin_swim_delivery.preview_garmin_swim(db, uuid4(), assignment_id, checkpoint)
    receipt = garmin_swim_delivery.confirm_garmin_swim(db, UUID(preview["preview_id"]), demo=False)
    payload = [{
        "id": "i4321", "external_id": "4321", "source": "GARMIN_CONNECT", "type": "Swim",
        "start_date_local": f"{DAY}T09:00:00", "elapsed_time": 4248, "icu_training_load": 58.1,
    }]
    calls = []

    def summary(action, activity_id):
        calls.append((action, activity_id))
        return {
            "activityId": activity_id, "metadataDTO": {"associatedWorkoutId": receipt["workout_id"]},
            "summaryDTO": {"startTimeLocal": f"{DAY}T09:00:00"},
        }

    monkeypatch.setattr(garmin_swim_mcp, "read_activity", summary)
    sync_intervals_data(db, days=1, now=datetime.fromisoformat(DAY), client=_StubbedClient(payload))
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))
    assert db.get_activity("4321") is None
    assert calls == [("get_activity", 4321)]
    assert _snapshot(db)[2]["fact"] == {"activity_id": "intervals_i4321", "tss": 58.1, "duration_minutes": 70.8}
    sync_intervals_data(db, days=1, now=datetime.fromisoformat(DAY), client=_StubbedClient(payload))
    assert calls == [("get_activity", 4321)]

    native = normalize_provider_activity({"activity_id": "4321", "date": DAY, "sport": "swim"}, "garmin")
    ingest_provider_activity(db, native, primary_source="intervals")
    # The canonical ID changes when the second source arrives. Existing evidence
    # stays usable offline, and the same workout load is still credited once.
    monkeypatch.setattr(garmin_swim_mcp, "read_activity", lambda *_args: None)
    sync_garmin_swim_references(db, as_of=date.fromisoformat(DAY))
    week, day, swim = _snapshot(db)
    assert swim["fact"] == {"activity_id": "4321", "tss": 58.1, "duration_minutes": 70.8}
    assert (week["actual_tss"], day["actual_tss"], day["unplanned_tss"]) == (58.1, 58.1, 0)

    def unpaired(_action, activity_id):
        return {
            "activityId": activity_id, "metadataDTO": {"associatedWorkoutId": None},
            "summaryDTO": {"startTimeLocal": f"{DAY}T09:00:00"},
        }

    monkeypatch.setattr(garmin_swim_mcp, "read_activity", unpaired)
    sync_garmin_swim_references(db, as_of=date.fromisoformat(DAY))
    _, day, swim = _snapshot(db)
    assert "fact" not in swim
    assert day["unplanned_tss"] == 58.1


def test_unowned_interval_cache_cannot_confirm_rebound_activity(assignment, monkeypatch):
    db, _, _ = assignment
    event_id = _saved_pair(assignment)
    garmin = normalize_provider_activity({"activity_id": "4321", "date": DAY, "sport": "swim"}, "garmin")
    ingest_provider_activity(db, garmin, primary_source="garmin")
    raw = {"id": "i-old", "external_id": "4321", "source": "GARMIN_CONNECT", "type": "Swim",
           "start_date_local": f"{DAY}T09:00:00"}
    ingest_provider_activity(db, normalize_provider_activity({**raw, "paired_event_id": event_id}, "intervals"))
    db.save_activity_intervals("4321", {"source": "intervals", "paired_event_id": event_id})
    ingest_provider_activity(db, normalize_provider_activity({**raw, "external_id": None}, "intervals"))
    ingest_provider_activity(db, normalize_provider_activity({**raw, "id": "i-new"}, "intervals"))
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))
    assert "fact" not in _snapshot(db)[2]


def test_activity_date_from_reconciliation_must_match_provider_evidence(assignment, monkeypatch):
    db, _, _ = assignment
    activity_id = _ingest_intervals(db, "i-swim", _saved_pair(assignment))
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))
    read = db.get_activities_between

    def stale_snapshot(*args):
        return [
            {**row, "date": "2026-10-16"} if row["activity_id"] == activity_id else row
            for row in read(*args)
        ]

    monkeypatch.setattr(db, "get_activities_between", stale_snapshot)
    _, day, swim = _snapshot(db)
    assert "fact" not in swim
    assert day["actual_tss"] == 0


def test_replacing_the_assigned_version_leaves_old_activity_unplanned(assignment, monkeypatch):
    from data.swim_program_store import confirm_preview, create_preview
    from tests.smoke._swim_program_fixtures import changed_program

    db, assigned, checkpoint = assignment
    _ingest_intervals(db, "i-swim", _saved_pair(assignment))
    saved = confirm_preview(db, create_preview(db, changed_program(), base_revision=1)["preview_id"])
    preview = preview_calendar(db, SwimCalendarRequest.model_validate({
        "request_id": str(uuid4()), "expected_checkpoint_id": checkpoint,
        "operation": {
            "kind": "substitute", "assignment_id": assigned["assignment_id"],
            "program_id": saved["program_id"], "program_revision": saved["revision"], "workout_id": "one",
        },
    }))
    confirm_calendar(db, preview["preview_id"])
    pin_clock(monkeypatch, observed=datetime.fromisoformat(f"{DAY}T10:00:00+00:00"))
    _, day, swim = _snapshot(db)
    assert swim["assignment_id"] == assigned["assignment_id"]
    assert swim["program_revision"] == 2
    assert "fact" not in swim
    assert day["unplanned_tss"] == 58.1
