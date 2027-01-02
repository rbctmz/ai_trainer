"""#947 operator rollback acceptance on independent synthetic SQLite stores."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
from threading import Event

import pytest
from fastapi.testclient import TestClient

from api.deps import get_database
from api.main import app
from data import run_prescription_store as store
from data import swim_program_store as swim
from data.database import Database
from scripts.scratch_pytest import child_environment
from services.sqlite_snapshot_core import inspect_database
from tests.smoke._planning_cycle_regressions import legacy_db
from tests.smoke._swim_program_fixtures import PROGRAM_ID, example_program
from tests.smoke.test_run_prescription_api import (
    CONFIRM,
    EXPORT,
    READ,
    command,
    confirm,
    fails,
    legacy,
    ok,
    preview,
)
from tests.smoke.test_run_prescription_store import DAY, NOW, read, state

pytestmark = pytest.mark.smoke


def run_worker(db, mode, token):
    root = Path(db.db_path).parent
    env = child_environment(
        {
            **os.environ,
            "DATABASE_PATH": db.db_path,
            "DEMO_DATABASE_PATH": str(root / "demo.sqlite"),
            "BACKUP_DIR": str(root / "copies"),
            "AUTO_BACKUP_ENABLED": "1" if mode == "reset" else "0",
            "ACCEPTANCE_MODE": "0",
            "AI_TRAINER_E2E_SCOPE": "0",
        }
    )
    result = subprocess.run(
        [sys.executable, "-m", "tests.smoke._run_prescription_worker", mode, token],
        env=env,
        capture_output=True,
        text=True,
        timeout=45,
    )
    assert result.returncode == {"before": 73, "after": 74}.get(mode, 0), result.stderr
    # No writer may survive the handoff.
    with closing(sqlite3.connect(db.db_path, timeout=0)) as conn:
        conn.execute("BEGIN IMMEDIATE")
        conn.rollback()


def enabled(db, monkeypatch, when=NOW):
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: db)
    monkeypatch.setattr(store, "_now", lambda clock: when)
    return TestClient(app)


def seed(db, monkeypatch):
    swim_preview = swim.create_preview(db, example_program(), base_revision=0, now=NOW)
    program = swim.confirm_preview(db, swim_preview["preview_id"], now=NOW)
    before = legacy(db.db_path)
    client = enabled(db, monkeypatch)
    saved = confirm(client, preview(client))
    pending = preview(client, 1)
    assert ok(client.get(READ)) == saved
    assert ok(client.get(EXPORT))["fingerprint"] == saved["fingerprint"]
    assert legacy(db.db_path) == before
    assert swim.get_version(db, PROGRAM_ID, revision=1) == program
    return saved, pending


def test_compatibility_restart_preserves_run_state(tmp_path, monkeypatch):
    db = legacy_db(tmp_path, monkeypatch)
    saved, pending = seed(db, monkeypatch)
    before = inspect_database(Path(db.db_path))
    assert before["tables"]["planning_cycle_versions"]["rows"]
    run_worker(db, "preserve", saved["preview_id"])
    reopened = Database(db.db_path)
    assert inspect_database(Path(db.db_path)) == before
    client = enabled(reopened, monkeypatch, NOW + DAY - timedelta(seconds=1))
    assert confirm(client, saved) == saved
    assert confirm(client, pending)["revision"] == 2
    assert read(reopened)["preview_id"] == saved["preview_id"]


def test_reenable_does_not_extend_pending_expiry(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "expiry.db"))
    saved, pending = seed(db, monkeypatch)
    before = state(db)
    run_worker(db, "preserve", saved["preview_id"])
    reopened = Database(db.db_path)
    client = enabled(reopened, monkeypatch, NOW + DAY)
    assert confirm(client, saved) == saved
    fails(client.post(CONFIRM, json=command(pending)), 409, "preview_expired")
    assert state(reopened) == before
    preview(client, 1)
    fails(client.post(CONFIRM, json=command(pending)), 404, "not_found")
    assert confirm(client, saved) == saved


def test_compatibility_full_reset_on_separate_store(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "reset.db"))
    saved, pending = seed(db, monkeypatch)
    run_worker(db, "reset", saved["preview_id"])
    reopened = Database(db.db_path)
    assert state(reopened) == ([], [])
    client = enabled(reopened, monkeypatch)
    for url in (READ, EXPORT):
        fails(client.get(url), 404, "not_found")
    for item in (saved, pending):
        fails(client.post(CONFIRM, json=command(item)), 404, "not_found")
    assert state(reopened) == ([], [])


@pytest.mark.parametrize("phase", ["before", "after"])
def test_worker_interruption_around_commit(tmp_path, monkeypatch, phase):
    db = Database(str(tmp_path / "interrupt.db"))
    client = enabled(db, monkeypatch)
    p = preview(client)
    before = state(db)
    run_worker(db, phase, p["preview_id"])
    reopened = Database(db.db_path)
    client = enabled(reopened, monkeypatch)
    if phase == "before":
        assert state(reopened) == before
        fails(client.get(READ), 404, "not_found")
    else:
        assert read(reopened)["preview_id"] == p["preview_id"]
        assert ok(client.get(READ))["preview_id"] == p["preview_id"]
    assert confirm(client, p) == confirm(client, p) == ok(client.get(READ))
    assert list(map(len, state(reopened))) == [1, 1]


def test_rollback_drains_writers(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "drain.db"))
    client = enabled(db, monkeypatch)
    p = preview(client)
    locked, release = Event(), Event()
    checked = store._checked

    def pause(*args):
        locked.set()
        assert release.wait(10)
        return checked(*args)

    with monkeypatch.context() as m, ThreadPoolExecutor(max_workers=1) as pool:
        m.setattr(store, "_checked", pause)
        running = pool.submit(confirm, client, p)
        try:
            assert locked.wait(5)
            queued = pool.submit(confirm, client, p)
            pool.shutdown(wait=False, cancel_futures=True)
            assert queued.cancelled()
            with pytest.raises(RuntimeError):
                pool.submit(confirm, client, p)
            with closing(sqlite3.connect(db.db_path, timeout=0)) as other:
                with pytest.raises(sqlite3.OperationalError, match="locked"):
                    other.execute("BEGIN IMMEDIATE")
        finally:
            release.set()
        saved = running.result(timeout=10)
    with closing(sqlite3.connect(db.db_path, timeout=0)) as other:
        other.execute("BEGIN IMMEDIATE")
        other.rollback()
    run_worker(db, "preserve", saved["preview_id"])
    assert confirm(enabled(Database(db.db_path), monkeypatch), p) == saved


def test_legacy_time_only_fingerprint():
    # Recorded on the untouched f6a7ffe4 fixture before adding the run routes.
    from models.intervals_workout_delivery import build_delivery_events
    from models.plan_intervals import project_planned_intervals
    from models.planning_build_confirmation import fingerprint
    from tests.smoke.test_intervals_plan_delivery import _pace_run_plan

    plan = _pace_run_plan()
    projection = project_planned_intervals(plan["session_templates"][0])
    events = build_delivery_events(plan, ["2026-07-16"])
    assert [step["duration_seconds"] for step in projection] == [300, 900]
    assert (
        fingerprint([plan, projection, events])
        == "283f04c71f576d24b551e12c22717ccd369e2d8cce267c5cf52bce33bfc08d64"
    )
