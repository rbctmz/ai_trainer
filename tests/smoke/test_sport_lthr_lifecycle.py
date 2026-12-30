"""#735: the profile sync, HTTP projection and frozen plan see the same evidence."""

from __future__ import annotations

import json
from contextlib import closing
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.deps import get_database
from api.routers import athlete_profile, planning
from data.data_processor import resolve_athlete_tss_profile, resolve_threshold_contexts
from data.database import Database
from data.planning_build_preview_store import get_preview
from services import intervals_icu
from tests.smoke._planning_build_confirmation import (
    checkpoint_payload,
    cycle_fields,
    pin_clock,
    protected_state,
    ready_parameters,
    seeded_db,
)
from tests.smoke.test_api_planning import _running_leaf_prescriptions

pytestmark = pytest.mark.smoke
BUILD = "/api/planning/build"
CONFIRM = BUILD + "/confirm"


@pytest.fixture
def scenario(tmp_path, monkeypatch):
    pin_clock(monkeypatch)
    db = seeded_db(tmp_path, rested=True)
    # Start with a legacy record without pace. Fix timestamps so a change of
    # run LTHR alone must invalidate a preview, even within the same second.
    with closing(db._connect()) as conn, conn:
        # The shared fixture uses ISO "T". Store all test stamps in SQLite's
        # native UTC format so ORDER BY synced_at compares like with like.
        conn.execute("UPDATE athlete_profile SET synced_at=datetime(synced_at)")
        conn.execute("""
            CREATE TRIGGER pin_profile_time AFTER INSERT ON athlete_profile
            BEGIN
                UPDATE athlete_profile SET synced_at='2026-10-16 12:01:00' WHERE id=NEW.id;
            END
        """)
    db.save_athlete_profile({"lthr": 155, "ftp": 220, "source": "intervals_icu"})
    app = FastAPI()
    app.include_router(athlete_profile.router)
    app.include_router(planning.router)
    app.dependency_overrides[get_database] = lambda: db

    def sync(run, *, duplicate=False):
        provider = SimpleNamespace(
            is_configured=lambda: True,
            get_athlete_profile=lambda: {
                "sportSettings": [
                    {"types": ["Swim"], "lthr": 145},
                    {"types": ["Run"], "lthr": run},
                    *([{"types": ["Run"], "lthr": 170}] if duplicate else []),
                    {"types": ["Ride"], "eFTPSupported": True, "ftp": 220, "lthr": 155},
                ]
            },
        )
        monkeypatch.setattr(intervals_icu, "get_client", lambda: provider)
        assert intervals_icu.sync_athlete_profile(db)["synced"]

    with TestClient(app) as client:
        yield client, db, sync


def _preview(client, db):
    response = client.post(BUILD, json={**ready_parameters(), **cycle_fields(db)})
    assert response.status_code == 200, response.text[:500]
    preview_id = response.json()["confirmation"]["preview_id"]
    row = get_preview(db, preview_id, origin="planning_ui")
    return {"preview_id": preview_id, "confirm": True}, json.loads(row["checkpoint_json"])


def _runs(checkpoint):
    runs = list(_running_leaf_prescriptions(checkpoint["goal_plan_snapshot"]))
    assert runs and all(run["materialized_steps"] for run in runs)
    return runs


def test_http_profile_distinguishes_legacy_from_current_evidence(scenario):
    client, db, sync = scenario
    legacy = client.get("/api/athlete-profile").json()
    assert legacy["profile"]["lthr"] == 155
    assert legacy["profile"]["lthr_by_sport"] is None
    sync(175)
    payload = client.get("/api/athlete-profile").json()
    profile = payload["profile"]
    for sport, bpm in {"bike": 155, "run": 175, "swim": 145}.items():
        assert profile["lthr_by_sport"][sport] == {
            "status": "valid",
            "bpm": bpm,
            "source": "intervals_icu",
            "observed_at": profile["synced_at"],
        }
        ctx = resolve_threshold_contexts(db, "lthr", sport)
        assert ctx["planning_value"] == bpm
        assert ctx["tss_value"] == bpm
    assert payload["effective_thresholds"]["lthr"] == {
        "planning": {"value": None, "source": None},
        "tss": {"value": 155, "source": "profile"},
    }
    sync(None)
    missing = client.get("/api/athlete-profile").json()["profile"]["lthr_by_sport"]["run"]
    assert missing == {"status": "missing", "bpm": None, "observed_at": None, "source": None}
    assert resolve_threshold_contexts(db, "lthr", "run")["planning_value"] is None


def test_lthr_resolver_is_sport_scoped_and_keeps_legacy_helper(tmp_path, monkeypatch):
    from config.settings import Settings
    from data.data_processor import resolve_legacy_lthr

    monkeypatch.setattr(Settings, "USER_LTHR", 170)
    monkeypatch.setattr(Settings, "USER_LTHR_EXPLICIT", False)
    db = Database(str(tmp_path / "sport-lthr-resolver.db"))
    db.save_athlete_profile(
        {
            "lthr": 155,
            "lthr_by_sport": {
                "bike": {"status": "valid", "bpm": 155},
                "run": {"status": "valid", "bpm": 175},
                "swim": {"status": "valid", "bpm": 145},
            },
            "source": "intervals_icu",
        }
    )
    profile = db.get_athlete_profile()
    for sport, expected in {"bike": 155, "run": 175, "swim": 145}.items():
        resolved = resolve_threshold_contexts(
            db, "lthr", sport, profile=profile, manual_state=None
        )
        assert resolved["profile_value"] == expected
        assert resolved["tss_value"] == expected
        assert resolved["tss_source"] == "profile"
        assert resolved["planning_value"] == expected
        assert resolved["planning_source"] == "profile"

    manual = resolve_threshold_contexts(
        db,
        "lthr",
        "run",
        profile=profile,
        manual_state={"value": 185, "effective_at": "2026-07-09 08:00:00"},
    )
    assert (manual["manual_value"], manual["manual_at"]) == (
        185,
        "2026-07-09 08:00:00",
    )
    assert (manual["tss_value"], manual["tss_source"]) == (185, "manual")
    assert (manual["planning_value"], manual["planning_source"]) == (185, "manual")
    assert resolve_legacy_lthr(profile) == {"value": 155.0, "source": "profile"}
    assert resolve_athlete_tss_profile(db)[1] == 155.0


def test_lthr_scalar_compatibility_is_bike_tss_only(tmp_path, monkeypatch):
    from config.settings import Settings

    monkeypatch.setattr(Settings, "USER_LTHR", 170)
    monkeypatch.setattr(Settings, "USER_LTHR_EXPLICIT", False)
    db = Database(str(tmp_path / "legacy-scalar-only-bike.db"))
    db.save_athlete_profile({"lthr": 155, "source": "legacy"})
    profile = db.get_athlete_profile()

    bike = resolve_threshold_contexts(
        db, "lthr", "bike", profile=profile, manual_state=None
    )
    run = resolve_threshold_contexts(
        db, "lthr", "run", profile=profile, manual_state=None
    )
    assert bike["profile_value"] is None
    assert (bike["tss_value"], bike["tss_source"]) == (155.0, "legacy_profile")
    assert bike["planning_value"] is None
    assert (run["tss_value"], run["tss_source"]) == (170, "builtin_default")
    assert run["planning_value"] is None


def test_sync_and_confirm_preserve_history_and_reject_stale_run(scenario, tmp_path):
    client, db, sync = scenario
    sync(175)
    a, first = _preview(client, db)
    for run in _runs(first):
        proof = run["target_provenance"]
        assert proof["value"] == 175
        assert proof["sport"] == "run"
        assert proof["source"] == "athlete_profile.lthr_by_sport.run"
        assert proof["policy_version"] == "sport_lthr_v1"
        assert proof["profile_source"] == "intervals_icu"
        assert proof["observed_at"] == "2026-10-16 12:01:00"
    response = client.post(CONFIRM, json=a)
    assert response.status_code == 200, response.text[:500]
    assert _runs(checkpoint_payload(db)) == _runs(first)

    pending, _ = _preview(client, db)
    before = protected_state(db)
    sync(185)
    assert resolve_athlete_tss_profile(db)[1] == 155
    stale = client.post(CONFIRM, json=pending)
    assert stale.status_code == 409 and stale.json()["code"] == "preview_stale"
    replay = client.post(CONFIRM, json=a)
    assert replay.status_code == 200 and replay.json()["confirmation"]["replayed"]
    assert protected_state(db) == before

    b, second = _preview(client, db)
    assert all(r["target_provenance"]["value"] == 185 for r in _runs(second))
    assert (
        _runs(second)[0]["materialized_steps"][0]["target"]
        != _runs(first)[0]["materialized_steps"][0]["target"]
    )
    applied = client.post(CONFIRM, json=b)
    assert applied.status_code == 200, applied.text[:500]
    reopened = Database(str(tmp_path / "plan.db"))
    assert _runs(checkpoint_payload(reopened)) == _runs(second)
    checkpoints = protected_state(reopened)["checkpoints"]
    assert checkpoints[:-1] == before["checkpoints"]


def test_readiness_rejects_mislabelled_hr_evidence(scenario):
    from models.planning_build_readiness import assess_plan_build_readiness

    client, db, sync = scenario
    sync(175)
    pending, checkpoint = _preview(client, db)
    row = get_preview(db, pending["preview_id"], origin="planning_ui")
    plan = checkpoint["goal_plan_snapshot"]
    response = json.loads(row["response_json"])
    context = json.loads(row["dependency_context_json"])
    context["parameters"] = json.loads(row["parameters_json"])
    assert assess_plan_build_readiness(plan, response, context)["status"] == "ready"
    proof = _runs(checkpoint)[0]["target_provenance"]
    for key, bad in [
        ("sport", "bike"),
        ("source", "athlete_profile.lthr_by_sport.bike"),
        ("profile_source", None),
        ("observed_at", None),
        ("observed_at", "invalid"),
        ("value", True),
        ("value", 10**400),
    ]:
        original = proof[key]
        proof[key] = bad
        report = assess_plan_build_readiness(plan, response, context)
        assert any(b["code"] == "target_semantics_unverified" for b in report["blockers"]), key
        proof[key] = original


@pytest.mark.parametrize("reason", ["legacy", "missing", "invalid", "ambiguous"])
def test_no_borrowing_from_bike_or_previous_import(scenario, reason):
    client, db, sync = scenario
    if reason != "legacy":
        sync(175)
        sync(
            {"missing": None, "invalid": "185", "ambiguous": 185}[reason],
            duplicate=reason == "ambiguous",
        )
    _, checkpoint = _preview(client, db)
    for run in _runs(checkpoint):
        proof = run["target_provenance"]
        assert proof["kind"] == "relative_rpe"
        assert proof["fallback"] and proof["lthr_status"] == reason


def test_failed_insert_leaves_snapshot_intact_and_full_reset_clears_it(scenario):
    import sqlite3

    client, db, sync = scenario
    sync(175)
    before = db.get_athlete_profile()
    with closing(db._connect()) as conn, conn:
        conn.execute("""
            CREATE TRIGGER reject_snapshot AFTER INSERT ON athlete_profile
            BEGIN
                SELECT RAISE(ABORT, 'fixture failure');
            END
        """)
    with pytest.raises(sqlite3.IntegrityError, match="fixture failure"):
        sync(185)
    assert db.get_athlete_profile() == before
    with closing(db._connect()) as conn, conn:
        conn.execute("DROP TRIGGER reject_snapshot")
        # A reader from before the additive migration can still read its columns.
        assert conn.execute(
            "SELECT ftp,lthr FROM athlete_profile ORDER BY synced_at DESC, id DESC LIMIT 1"
        ).fetchone() == (220, 155)
    sync(185)
    assert db.get_athlete_profile()["lthr_by_sport"]["run"]["bpm"] == 185
    db.clear_all_data()
    assert db.get_athlete_profile() is None
    assert client.get("/api/athlete-profile").json()["profile"] is None


def test_rounded_hr_range_keeps_preview_verifiable(scenario):
    # For 150 bpm the 0.65 - 0.08 lower bound lands on a rounding tie.
    # The proof and numeric target must still agree after serialization.
    client, db, sync = scenario
    sync(150)
    pending, checkpoint = _preview(client, db)
    for run in _runs(checkpoint):
        assert run["target_provenance"]["value"] == 150
        for step in run["materialized_steps"]:
            target = step["target"]
            for bound in ("low", "high"):
                assert target[bound] == round(150 * target["relative_" + bound])
    assert client.post(CONFIRM, json=pending).status_code == 200
