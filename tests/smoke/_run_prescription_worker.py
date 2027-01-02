"""One disposable process for the #947 rollback tests, never a server."""

import json
import os
from pathlib import Path
import runpy
import sqlite3
import sys
from unittest.mock import patch

from scripts.scratch_runtime import scope_from_environment


def interrupt_confirm(db, token, phase):
    """Simulate process loss with no Python rollback/close opportunity."""
    from api.main import app
    from data import run_prescription_store as store
    from fastapi.testclient import TestClient
    from services import snapshot_runtime
    from tests.smoke.test_run_prescription_store import NOW

    connect = db._connect

    def before_commit():
        conn = connect()
        conn.set_trace_callback(lambda sql: os._exit(73) if sql == "COMMIT" else None)
        return conn

    if phase == "before":
        db._connect = before_commit
    else:
        snapshot_runtime.mark_committed = lambda _: os._exit(74)
    with patch.object(store, "_now", return_value=NOW):
        TestClient(app).post(
            "/api/run-prescriptions/confirm",
            json={"preview_id": token, "confirm": True},
        )
    raise AssertionError("confirm never reached the interruption point")


def compatibility(db, token, reset):
    from fastapi.testclient import TestClient
    from data import run_prescription_store as store
    from services.sqlite_snapshot_core import inspect_database
    from tests.smoke._run_prescription_fixture import ID, document

    # Load the actual entry point minus the two registration lines in a fresh
    # interpreter. Keep all storage, validation, backup and full-reset hooks.
    source = Path(__file__).resolve().parents[2] / "api/main.py"
    text = source.read_text(encoding="utf-8")
    for line in (
        "    run_prescriptions,\n",
        "app.include_router(run_prescriptions.router)\n",
    ):
        assert text.count(line) == 1
        text = text.replace(line, "")
    path = Path(db.db_path)
    entry = path.with_name("compat_main.py")
    with entry.open("x", encoding="utf-8") as output:
        output.write(text)
    app = runpy.run_path(str(entry))["app"]
    client = TestClient(app)
    assert client.get("/api/health").status_code == 200
    root = "/api/run-prescriptions"
    version = f"{root}/{ID}/versions/1"
    assert (
        client.post(
            root + "/preview", json={"document": document(), "base_revision": 1}
        ).status_code
        == 404
    )
    assert (
        client.post(
            root + "/confirm", json={"preview_id": token, "confirm": True}
        ).status_code
        == 404
    )
    assert (
        client.get(version).status_code
        == client.get(version + "/intervals").status_code
        == 404
    )
    saved = store.get_version(db, ID, revision=1)
    assert saved["preview_id"] == token and saved["document"] == document()
    if not reset:
        return

    # Abort the second DELETE after versions and existing swim rows were deleted.
    before = inspect_database(path)
    original = db._clear_all_data

    def fail_between_deletes(conn):
        conn.execute("""CREATE TEMP TRIGGER fail BEFORE DELETE ON run_prescription_previews
                        BEGIN SELECT RAISE(ABORT, 'between deletes'); END""")
        original(conn)

    with patch.object(db, "_clear_all_data", fail_between_deletes):
        try:
            db.clear_all_data()
        except sqlite3.IntegrityError as exc:
            assert "between deletes" in str(exc)
        else:
            raise AssertionError("reset silently ignored deletion failure")
    assert inspect_database(path) == before
    assert store.get_version(db, ID, revision=1) == saved

    def verify_pin(conn):
        folder = next((path.parent / "copies").glob("*/status.json"))
        pins = json.loads(folder.read_text())["reset_pins"]
        assert len(pins) == 1
        snapshot = folder.parent / "snapshots" / next(iter(pins)) / "snapshot.db"
        assert inspect_database(snapshot) == before
        original(conn)

    with patch.object(db, "_clear_all_data", verify_pin):
        db.clear_all_data()
    tables = inspect_database(path)["tables"]
    assert (
        tables["run_prescription_versions"]["rows"]
        == tables["run_prescription_previews"]["rows"]
        == 0
    )


if __name__ == "__main__":
    scope = scope_from_environment()
    if scope is None:
        raise RuntimeError("requires isolated test launcher")
    path = scope.validate_target(os.environ["DATABASE_PATH"])
    if path is None or not path.is_file():
        raise RuntimeError("requires existing synthetic store")
    from api.deps import real_database

    mode, token = sys.argv[1:]
    db = real_database()
    assert Path(db.db_path).resolve() == path.resolve()
    if mode in ("before", "after"):
        interrupt_confirm(db, token, mode)
    elif mode in ("preserve", "reset"):
        compatibility(db, token, mode == "reset")
    else:
        raise ValueError(mode)
