"""Planning consumes a transactionally captured manual FTP (#887 M3)."""

import json

import pytest

from api import planning_service as ps
from data.database import Database
from models.planning_build_confirmation import (
    BuildParameters,
    PlanningBuildPreviewError,
)
from models.workout_catalog import extract_zone_snapshot
from tests.planning_fixtures import build_plan
from tests.smoke._planning_build_confirmation import (
    cycle_fields,
    pin_clock,
    ready_parameters,
    seeded_db,
)


def _build(db):
    return build_plan(
        db,
        goal_type="bike",
        distance="olympic",
        event_date=None,
        planning_mode="training_goal",
        intent="develop",
        horizon_weeks=8,
        events=[],
        available_hours=8,
        available_days=["mon", "tue", "wed", "thu", "fri", "sat", "sun"],
        persist=True,
    )


def _bike_provenances(checkpoint):
    snapshot = checkpoint["goal_plan_snapshot"]
    leaves = []
    for day in snapshot["session_templates"]:
        for session in day.get("sessions", []):
            leaves.extend(
                session.get("legs", [])
                if session.get("kind") == "composite"
                else [session]
            )
    return [
        leaf["target_provenance"]
        for leaf in leaves
        if leaf.get("sport") == "bike" and leaf.get("target_provenance")
    ]


def test_manual_ftp_is_captured_and_changes_same_value_preview(tmp_path, monkeypatch):
    pin_clock(monkeypatch)
    db = seeded_db(tmp_path, existing=False, rested=True)
    db.save_athlete_profile({"ftp": 240, "source": "test"})
    params = BuildParameters.from_mapping({**ready_parameters(), **cycle_fields(db)})
    before = ps._capture_plan_build_inputs(db, params)
    monkeypatch.setattr(
        db, "get_manual_threshold_state", lambda *a: pytest.fail("second connection")
    )
    shown = ps.prepare_plan_build(db, parameters=params, origin="planning_ui")
    db.record_manual_threshold("ftp", "bike", 240)
    after = ps._capture_plan_build_inputs(db, params)
    assert before.sources_json != after.sources_json
    assert after.sources()["planning_ftp"] == {"value": 240, "source": "manual"}
    with pytest.raises(PlanningBuildPreviewError) as error:
        ps.confirm_plan_build(
            db, preview_id=shown["confirmation"]["preview_id"], origin="planning_ui"
        )
    assert error.value.code == "preview_stale"
    db.reset_manual_threshold("ftp", "bike")
    reset = ps._capture_plan_build_inputs(db, params)
    assert reset.sources_json == before.sources_json
    assert "planning_ftp" not in reset.sources()
    assert reset.sources()["athlete_profile"]["ftp"] == 240


def test_build_snapshot_and_recovery_preserve_manual_source(tmp_path):
    db = Database(str(tmp_path / "planning.db"))
    db.save_athlete_profile({"ftp": 240, "source": "test"})
    db.record_manual_threshold("ftp", "bike", 255)
    _build(db)
    provenances = _bike_provenances(db.get_latest_planning_checkpoint())
    assert provenances
    assert all(p["source"] == "manual.ftp" and p["value"] == 255 for p in provenances)
    old = json.dumps(db.get_latest_planning_checkpoint(), sort_keys=True)
    db.record_manual_threshold("ftp", "bike", 275)
    assert json.dumps(db.get_latest_planning_checkpoint(), sort_keys=True) == old
    db.reset_manual_threshold("ftp", "bike")
    _build(db)
    restored = _bike_provenances(db.get_latest_planning_checkpoint())
    assert restored and all(
        p["source"] == "athlete_profile.ftp" and p["value"] == 240 for p in restored
    )
    templates = [
        {
            "target_provenance": {
                "kind": "ftp",
                "value": 255,
                "source": "manual.ftp",
                "fallback": False,
            }
        }
    ]
    assert (
        extract_zone_snapshot(templates)["zone_snapshot_sources"]["ftp"] == "manual.ftp"
    )


def test_manual_preview_confirms_and_no_profile_uses_rpe(tmp_path, monkeypatch):
    pin_clock(monkeypatch)
    db = seeded_db(tmp_path, existing=False, rested=True)
    db.record_manual_threshold("ftp", "bike", 255)
    params = BuildParameters.from_mapping(
        {**ready_parameters(), **cycle_fields(db), "goal_type": "bike"}
    )
    shown = ps.prepare_plan_build(db, parameters=params, origin="planning_ui")
    assert shown["build_readiness"]["can_confirm"]
    ps.confirm_plan_build(
        db, preview_id=shown["confirmation"]["preview_id"], origin="planning_ui"
    )
    provenances = _bike_provenances(db.get_latest_planning_checkpoint())
    assert provenances and all(p["source"] == "manual.ftp" for p in provenances)

    empty = Database(str(tmp_path / "empty.db"))
    _build(empty)
    fallback = _bike_provenances(empty.get_latest_planning_checkpoint())
    assert fallback and all(p["source"] == "catalog.rpe_policy" for p in fallback)


def test_old_recipe_recovery_uses_profile_source():
    # Old recipes never had source metadata in the zone snapshot.
    legacy = [
        {
            "target_provenance": {
                "kind": "ftp",
                "value": 240,
                "source": "athlete_profile.ftp",
                "fallback": False,
            }
        }
    ]
    zones = extract_zone_snapshot(legacy)
    assert zones == {"ftp": 240}


def test_composite_leg_recovery_keeps_manual_source():
    templates = [
        {
            "legs": [
                {
                    "target_provenance": {
                        "kind": "ftp",
                        "value": 255,
                        "source": "manual.ftp",
                        "fallback": False,
                    }
                }
            ]
        }
    ]
    assert extract_zone_snapshot(templates) == {
        "ftp": 255,
        "zone_snapshot_sources": {"ftp": "manual.ftp"},
    }


def test_reset_does_not_change_an_already_captured_build(tmp_path, monkeypatch):
    pin_clock(monkeypatch)
    db = seeded_db(tmp_path, rested=True)
    db.record_manual_threshold("ftp", "bike", 255)
    params = BuildParameters.from_mapping({**ready_parameters(), **cycle_fields(db)})
    frozen = ps._capture_plan_build_inputs(db, params)
    db.reset_manual_threshold("ftp", "bike")
    fresh = ps._capture_plan_build_inputs(db, params)

    for capture, expected in (
        (frozen, ("manual.ftp", 255)),
        (fresh, ("athlete_profile.ftp", 220)),
    ):
        prepared = ps._calculate_plan_build(capture)
        targets = _bike_provenances(json.loads(prepared.checkpoint_json))
        assert {(p["source"], p["value"]) for p in targets} == {expected}
