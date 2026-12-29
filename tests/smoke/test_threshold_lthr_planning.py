"""#887 M7. A manual LTHR belongs to a sport and a specific saved assignment."""

import json
from contextlib import closing

import pytest

from api import planning_service as ps
from data.database import Database
from models.fit_export import generate_fit_csv
from models.intervals_workout_delivery import build_intervals_workout_description
from models.planning_build_confirmation import BuildParameters, PlanningBuildPreviewError
from models.sport_lthr import matches_lthr_target
from models.workout_catalog import _CATALOG, _resolve_provenance, extract_zone_snapshot
from services.intervals_icu import normalize_athlete_profile
from tests.smoke._planning_build_confirmation import (
    cycle_fields,
    pin_clock,
    protected_state,
    ready_parameters,
    seeded_db,
)
from tests.smoke.test_api_planning import _running_leaf_prescriptions

pytestmark = pytest.mark.smoke


@pytest.fixture
def athlete(tmp_path, monkeypatch):
    pin_clock(monkeypatch)
    db = seeded_db(tmp_path, rested=True)
    with closing(db._connect()) as conn, conn:
        conn.execute("DELETE FROM athlete_profile")
        # A change of source alone must invalidate preview, even within a second.
        conn.execute("""
            CREATE TRIGGER pin_lthr_time AFTER INSERT ON manual_threshold_events
            BEGIN
                UPDATE manual_threshold_events SET effective_at='2026-10-16 12:01:00'
                WHERE id=NEW.id;
            END
        """)
    return db


def _import_profile(db, run):
    raw = {"sportSettings": [
        {"types": ["Ride"], "eFTPSupported": True, "ftp": 220, "lthr": 155},
        {"types": ["Run"], "lthr": run},
        {"types": ["Swim"], "lthr": 145},
    ]}
    db.save_athlete_profile({**normalize_athlete_profile(raw), "source": "intervals_icu"})


def _params(db):
    return BuildParameters.from_mapping({**ready_parameters(), **cycle_fields(db)})


def _runs(capture):
    prepared = ps._calculate_plan_build(capture)
    snapshot = json.loads(prepared.checkpoint_json)["goal_plan_snapshot"]
    runs = list(_running_leaf_prescriptions(snapshot))
    assert runs and all(r["materialized_steps"] for r in runs)
    return runs


def test_manual_source_changes_freshness_even_at_equal_value(athlete, monkeypatch):
    db = athlete
    _import_profile(db, 175)
    monkeypatch.setattr(db, "get_manual_threshold_state", lambda *a: pytest.fail("split snapshot"))
    params = _params(db)
    before = ps._capture_plan_build_inputs(db, params)

    def recapture():
        # Mirror confirmation. A new cycle would have its own random identity.
        return ps._capture_plan_build_inputs(
            db, before.parameters, lifecycle_context=before.context()["lifecycle"]
        )

    assert recapture().dependency_digest == before.dependency_digest
    pending = ps.prepare_plan_build(db, parameters=params, origin="planning_ui")
    db.record_manual_threshold("lthr", "run", 175)
    captured = recapture()
    assert before.dependency_digest != captured.dependency_digest
    assert before.sources()["athlete_profile"] == captured.sources()["athlete_profile"]
    with pytest.raises(PlanningBuildPreviewError) as error:
        ps.confirm_plan_build(db, preview_id=pending["confirmation"]["preview_id"], origin="planning_ui")
    assert error.value.code == "preview_stale"
    db.record_manual_threshold("lthr", "run", 175)
    assert recapture().dependency_digest == captured.dependency_digest
    db.reset_manual_threshold("lthr", "run")
    assert recapture().dependency_digest == before.dependency_digest
    # Another set in the same second is a different event even at the same value.
    db.record_manual_threshold("lthr", "run", 175)
    assert recapture().dependency_digest != captured.dependency_digest


def test_no_profile_manual_run_survives_reset_replay_and_reopen(athlete, tmp_path):
    db = athlete
    db.record_manual_threshold("ftp", "bike", 220)
    for sport, bpm in (("bike", 155), ("run", 185), ("swim", 145)):
        db.record_manual_threshold("lthr", sport, bpm)
    assert db.get_athlete_profile() is None
    params = _params(db)
    captured = ps._capture_plan_build_inputs(db, params)
    shown = ps.prepare_plan_build(db, parameters=params, origin="planning_ui")
    cmd = dict(preview_id=shown["confirmation"]["preview_id"], origin="planning_ui")
    ps.confirm_plan_build(db, **cmd)
    before = protected_state(db)["checkpoints"]
    db.reset_manual_threshold("lthr", "run")
    assert ps.confirm_plan_build(db, **cmd)["confirmation"]["replayed"]
    reopened = Database(str(tmp_path / "plan.db"))
    assert protected_state(reopened)["checkpoints"] == before
    runs = _runs(captured)
    assert all(r["target_provenance"]["source"] == "manual.lthr.run" for r in runs)
    proof = runs[0]["target_provenance"]
    assert proof["value"] == 185 and proof["sport"] == "run"
    assert proof["observed_at"] == "2026-10-16 12:01:00"
    assert proof["manual_event_id"] == db.get_manual_threshold_history("lthr", "run")[0]["id"]
    assert "profile_source" not in proof
    saved = list(_running_leaf_prescriptions(reopened.get_latest_planning_checkpoint()["goal_plan_snapshot"]))
    assert saved and saved[0]["target_provenance"] == proof
    fresh = _runs(ps._capture_plan_build_inputs(reopened, _params(reopened)))
    assert all(r["target_provenance"]["kind"] == "relative_rpe" for r in fresh)


def test_manual_proof_recovery_fails_closed_and_exports_frozen_steps(athlete):
    db = athlete
    _import_profile(db, 175)
    db.record_manual_threshold("lthr", "run", 185)
    frozen = ps._capture_plan_build_inputs(db, _params(db))
    _import_profile(db, 180)
    db.reset_manual_threshold("lthr", "run")
    run = _runs(frozen)[0]
    proof = run["target_provenance"]
    assert proof["source"] == "manual.lthr.run" and proof["value"] == 185
    assert matches_lthr_target(proof, "run")
    for patch in (
        {"source": "manual.lthr.bike"}, {"sport": "swim"}, {"observed_at": None},
        {"manual_event_id": None}, {"manual_event_id": True}, {"profile_source": "intervals_icu"},
        {"value": 181.5}, {"value": 251}, {"value": True}, {"value": 10**400},
    ):
        bad = {**proof, **patch}
        assert not matches_lthr_target(bad, "run")
        assert not extract_zone_snapshot([{"sport": "run", "target_provenance": bad}])
    zones = extract_zone_snapshot([{"sessions": [{}, {"legs": [run]}]}])
    definition = next(d for d in _CATALOG if d.template_key == "run_aerobic_endurance")
    assert _resolve_provenance(definition, zones) == proof
    other = {**proof, "value": 183}
    assert extract_zone_snapshot([run, {"target_provenance": other}])["lthr_by_sport"]["run"]["status"] == "ambiguous"
    steps = run["materialized_steps"]
    first = steps[0]["target"]
    for bound in ("low", "high"):
        assert first[bound] == round(185 * first["relative_" + bound])
    midpoint = (first["low"] + first["high"]) / 2
    assert f"target_value,{midpoint},bpm," in generate_fit_csv("Test", "run", steps)
    text = build_intervals_workout_description(steps, title="Test")
    assert "% LTHR" in text and "bpm" not in text
    after = _runs(ps._capture_plan_build_inputs(db, _params(db)))[0]["target_provenance"]
    assert (after["value"], after["source"]) == (180, "athlete_profile.lthr_by_sport.run")


def test_pace_stays_first_in_the_presence_of_manual_lthr(athlete):
    db = athlete
    db.save_athlete_profile({"ftp": 220, "threshold_pace_seconds_per_km": 300, "source": "test"})
    db.record_manual_threshold("lthr", "run", 185)
    runs = _runs(ps._capture_plan_build_inputs(db, _params(db)))
    assert all(r["target_provenance"]["kind"] == "threshold_pace" for r in runs)


def test_http_edit_invalidates_preview_retries_replay_frozen_steps(athlete, monkeypatch):
    from fastapi.testclient import TestClient
    from api.deps import get_database
    from api.main import app
    from data.planning_build_preview_store import get_preview
    from models.planning_build_readiness import assess_plan_build_readiness

    db = athlete
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: db)
    client = TestClient(app)
    url = "/api/settings/thresholds/lthr/run"
    build = "/api/planning/build"

    def prepare():
        result = client.post(build, json=_params(db).as_dict())
        assert result.status_code == 200
        return {"preview_id": result.json()["confirmation"]["preview_id"], "confirm": True}

    _import_profile(db, 175)
    stale = prepare()
    assert client.put(url, json={"value": 185}).status_code == 200
    reply = client.post(build + "/confirm", json=stale)
    assert reply.status_code == 409 and reply.json()["code"] == "preview_stale"
    fresh = prepare()
    row = get_preview(db, fresh["preview_id"], origin="planning_ui")
    plan = json.loads(row["checkpoint_json"])["goal_plan_snapshot"]
    response = json.loads(row["response_json"])
    context = json.loads(row["dependency_context_json"])
    context["parameters"] = json.loads(row["parameters_json"])
    assert assess_plan_build_readiness(plan, response, context)["status"] == "ready"
    run = next(_running_leaf_prescriptions(plan))
    proof = run["target_provenance"]
    assert proof["source"] == "manual.lthr.run" and proof["value"] == 185
    proof["manual_event_id"] = False
    report = assess_plan_build_readiness(plan, response, context)
    assert any(b["code"] == "target_semantics_unverified" for b in report["blockers"])
    # The tampering exercise affects a decoded copy only. An identical PUT
    # must keep the original pending command confirmable.
    assert client.put(url, json={"value": 185}).status_code == 200
    applied = client.post(build + "/confirm", json=fresh)
    assert applied.status_code == 200 and not applied.json()["confirmation"]["replayed"]
    saved = protected_state(db)["checkpoints"]
    pending = prepare()
    assert client.post(url + "/reset").status_code == 200
    stale_again = client.post(build + "/confirm", json=pending)
    assert stale_again.status_code == 409 and stale_again.json()["code"] == "preview_stale"
    replay = client.post(build + "/confirm", json=fresh)
    assert replay.status_code == 200 and replay.json()["confirmation"]["replayed"]
    assert protected_state(db)["checkpoints"] == saved
