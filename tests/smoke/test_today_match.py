"""Today may confirm only one visible, current selection of recorded activities."""
from uuid import uuid4

from api.today_snapshot import build_today_decision_snapshot
from tests.smoke._planning_cycle_regressions import TODAY, client_for, legacy_db


def _run(name):
    return {"activity_id": name, "date": TODAY.isoformat(), "sport": "running",
            "duration_minutes": 30, "tss": 20, "activity_name": name}


def test_today_selection_stale_and_replay(tmp_path, monkeypatch):
    db = legacy_db(tmp_path, monkeypatch, start=TODAY)
    db.save_activities([_run("first"), _run("second")])

    def selection():
        today = build_today_decision_snapshot(db, today=TODAY)
        (row,) = today["yesterday"]["current_day_rows"]
        assert row["match_status"] == "ambiguous"
        return {"session_id": row["session_id"], "base_checkpoint_id": today["yesterday"]["base_checkpoint_id"],
                "action": "confirm", "activity_ids": ["second"], "actual_role": "easy",
                "client_request_id": str(uuid4()), "today_match_token": row["today_match_token"]}

    url = "/api/planning/reconciliation/matches"
    with client_for(db) as client:
        before = selection()
        db.save_activities([_run("third")])
        assert client.post(url, json=before).status_code == 409
        current = selection()
        assert client.post(url, json={**current, "base_checkpoint_id": 9009}).status_code in {409, 422}
        assert client.post(url, json={**current, "today_match_token": "0" * 64}).status_code == 409
        assert not db.get_latest_plan_actual_matches(start_date=TODAY.isoformat(), end_date=TODAY.isoformat())
        response = client.post(url, json=current)
        assert response.status_code == 200, response.text
        assert response.json()["actual_activity_ids"] == ["second"]
        assert client.post(url, json=current).json()["id"] == response.json()["id"]
        stale = {**current, "activity_ids": ["first"], "client_request_id": str(uuid4())}
        assert client.post(url, json=stale).status_code == 409
        (stored,) = db.get_latest_plan_actual_matches(start_date=TODAY.isoformat(), end_date=TODAY.isoformat())
        assert stored["revision"] == 1
        assert stored["actual_activity_ids"] == ["second"]


def test_today_rechecks_even_after_command_preparation(tmp_path, monkeypatch):
    db = legacy_db(tmp_path, monkeypatch, start=TODAY)
    db.save_activities([_run("first"), _run("second")])
    today = build_today_decision_snapshot(db, today=TODAY)
    (row,) = today["yesterday"]["current_day_rows"]
    original = db.save_plan_actual_match

    def change_then_save(*args, **kwargs):
        db.save_activities([_run("late")])
        return original(*args, **kwargs)

    monkeypatch.setattr(db, "save_plan_actual_match", change_then_save)
    with client_for(db) as client:
        response = client.post("/api/planning/reconciliation/matches", json={
            "session_id": row["session_id"], "base_checkpoint_id": today["yesterday"]["base_checkpoint_id"],
            "action": "confirm", "activity_ids": ["second"], "actual_role": "easy",
            "client_request_id": str(uuid4()), "today_match_token": row["today_match_token"],
        })
        assert response.status_code == 409
        assert not db.get_latest_plan_actual_matches(start_date=TODAY.isoformat(), end_date=TODAY.isoformat())
