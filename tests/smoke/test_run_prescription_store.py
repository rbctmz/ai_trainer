"""Owned SQLite only. Exercise the service boundary without a router."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from datetime import datetime, timedelta, timezone
import sqlite3
from threading import Barrier, Event

import pytest

from data.database import Database
from api.run_prescription_contract import RunPrescriptionPreviewResponse, RunPrescriptionVersion
from scripts.sqlite_backup_restore import backup_database, restore_database
from services.sqlite_snapshot_core import inspect_database
from tests.smoke._run_prescription_fixture import ID, MAX, document

pytestmark = pytest.mark.smoke
NOW = datetime(2026, 12, 27, 12, tzinfo=timezone.utc)
DAY = timedelta(days=1)
P = "run_prescription_previews"
V = "run_prescription_versions"


@pytest.fixture
def db(tmp_path):
    return Database(str(tmp_path / "run.sqlite"))


def sql(db, query, args=()):
    with closing(db._connect()) as conn, conn:
        return conn.execute(query, args).fetchall()


def state(db):
    return tuple(sql(db, f"SELECT * FROM {table} ORDER BY preview_id") for table in (P, V))


def preview(db, base=0, estimate=None, when=NOW):
    from services.run_prescriptions import create_preview

    return create_preview(
        db,
        document(estimate),
        base_revision=base,
        validate_response=RunPrescriptionPreviewResponse.validate_response,
        clock=lambda: when,
    )


def confirm(db, token, when=NOW):
    from services.run_prescriptions import confirm_preview

    return confirm_preview(
        db, token, validate_response=RunPrescriptionVersion.validate_response, clock=lambda: when
    )


def read(db, revision=1):
    from data.run_prescription_store import get_version

    return get_version(db, ID, revision=revision)


def error(code):
    from data.run_prescription_store import RunPrescriptionError

    return pytest.raises(RunPrescriptionError, match=f"^run_prescription_{code}$")


def test_two_tables_no_plan_no_swim_side_effect(db):
    assert set(
        sql(db, "SELECT name FROM sqlite_master WHERE type='table' AND name LIKE 'run_prescription_%'")
    ) == {(P,), (V,)}

    def legacy():
        return [
            sql(db, f"SELECT * FROM {table}")
            for table in ("planning_checkpoints", "swim_program_versions", "user_settings")
        ]

    before = legacy()
    token = preview(db)["preview_id"]
    assert state(db)[1] == []
    confirm(db, token)
    Database(db.db_path)
    assert legacy() == before


def test_restart_restore_and_historical_replay(db, tmp_path):
    versions = []
    for base, seconds in enumerate((270, 360, None)):
        p = preview(db, base, seconds)
        assert p["document"] == document(seconds)
        v = confirm(db, p["preview_id"])
        assert v["revision"] == base + 1 and v["document"] == p["document"]
        assert v["fingerprint"] == p["fingerprint"]
        versions.append(v)
    pending = preview(db, 3)
    before = state(db)
    backup_database(db.db_path, tmp_path / "copy.db", confirm_stopped=True)
    restore_database(tmp_path / "copy.db", tmp_path / "restored.db", confirm_stopped=True)
    assert inspect_database(Path(db.db_path)) == inspect_database(tmp_path / "restored.db")
    for path in (db.db_path, str(tmp_path / "restored.db")):
        reopened = Database(path)
        for v in versions:
            assert read(reopened, v["revision"]) == v
            assert confirm(reopened, v["preview_id"], NOW + DAY * 2) == v
        assert state(reopened) == before
        assert confirm(reopened, pending["preview_id"])["revision"] == 4


def test_invalid_before_write(db):
    from services.run_prescriptions import create_preview
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        create_preview(
            db,
            {**document(), "steps": []},
            base_revision=0,
            validate_response=RunPrescriptionPreviewResponse.validate_response,
        )
    with pytest.raises(ValidationError):
        preview(db, MAX)
    assert state(db) == ([], [])


@pytest.mark.parametrize("same", [True, False])
def test_concurrent_confirm(db, same):
    a = preview(db)["preview_id"]
    b = a if same else preview(db)["preview_id"]
    barrier = Barrier(2)

    def apply(token):
        from data.run_prescription_store import RunPrescriptionError

        barrier.wait(timeout=10)
        try:
            return confirm(db, token)
        except RunPrescriptionError as exc:
            return exc.code

    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(apply, [a, b]))
    assert results.count(read(db)) == (2 if same else 1)
    assert results.count("run_prescription_stale") == (0 if same else 1)
    assert len(state(db)[1]) == 1
    with error("stale"):
        preview(db)


def test_expiry_equal_rejected_and_cleanup_bounded(db):
    tokens = [preview(db)["preview_id"] for _ in range(101)]
    with error("preview_expired"):
        confirm(db, tokens[0], NOW + DAY)
    preview(db, when=NOW + DAY)
    assert len(state(db)[0]) == 2
    with error("not_found"):
        confirm(db, min(tokens), NOW + DAY)


def test_missing_head_version_blocks_preview_and_pending_confirm(db):
    a, b = [preview(db)["preview_id"] for _ in range(2)]
    confirm(db, a)
    sql(db, f"DELETE FROM {V}")
    before = state(db)
    for operation in (
        lambda: preview(db),
        lambda: confirm(db, b),
        lambda: confirm(db, a),
        lambda: read(db),
    ):
        with error("corrupt"):
            operation()
    assert before == state(db)


@pytest.mark.parametrize(
    "mutation",
    [
        f"DELETE FROM {P}",
        f"UPDATE {P} SET applied_revision=NULL, applied_at=NULL",
        f"UPDATE {P} SET preview_digest='bad'",
        f"UPDATE {P} SET document_json='bad'",
        f"UPDATE {V} SET fingerprint='bad'",
        f"UPDATE {V} SET confirmed_at='bad'",
        f"UPDATE {V} SET preview_id='bad'",
        f"UPDATE {P} SET applied_revision=2",
    ],
)
def test_receipt_linkage_matrix(db, mutation):
    token = preview(db)["preview_id"]
    confirm(db, token)
    sql(db, mutation)
    before = state(db)
    for operation in (lambda: confirm(db, token), lambda: read(db), lambda: preview(db, 1)):
        with error("corrupt"):
            operation()
    assert state(db) == before


def test_failure_between_version_and_receipt(db):
    token = preview(db)["preview_id"]
    sql(db, f"CREATE TRIGGER fail BEFORE UPDATE ON {P} BEGIN SELECT RAISE(ABORT,'fault'); END")
    before = state(db)
    with error("storage_unavailable"):
        confirm(db, token)
    assert state(db) == before
    sql(db, "DROP TRIGGER fail")
    assert confirm(db, token)["revision"] == 1


@pytest.mark.parametrize("table", [P, V])
@pytest.mark.parametrize("failure", ["ABORT,'fault'", "IGNORE"])
def test_reset_propagates_run_delete_failure(db, table, failure):
    saved = confirm(db, preview(db)["preview_id"])
    pending = preview(db, base=1)["preview_id"]
    sql(db, "INSERT INTO swim_program_previews VALUES ('s','p',0,'{}','{}','h','t','t',NULL,NULL)")
    sql(db, f"CREATE TRIGGER fail BEFORE DELETE ON {table} BEGIN SELECT RAISE({failure}); END")
    before = state(db)
    with pytest.raises(sqlite3.Error):
        db.clear_all_data()
    assert state(db) == before
    assert sql(db, "SELECT preview_id FROM swim_program_previews") == [("s",)]
    assert confirm(db, saved["preview_id"]) == saved
    sql(db, "DROP TRIGGER fail")
    db.clear_all_data()
    assert state(db) == ([], [])
    with error("not_found"):
        confirm(db, pending)
    with error("not_found"):
        read(db)
    other = confirm(db, preview(db, estimate=270)["preview_id"])
    assert other["revision"] == 1 and other["preview_id"] != saved["preview_id"]
    with error("not_found"):
        confirm(db, saved["preview_id"])


def test_reset_cannot_silently_keep_first_pending_preview(db):
    token = preview(db)["preview_id"]
    sql(db, f"CREATE TRIGGER skip BEFORE DELETE ON {P} BEGIN SELECT RAISE(IGNORE); END")
    before = state(db)
    with pytest.raises(sqlite3.IntegrityError):
        db.clear_all_data()
    assert state(db) == before
    sql(db, "DROP TRIGGER skip")
    db.clear_all_data()
    with error("not_found") as exc:
        confirm(db, token)
    assert exc.value.status == 404
    assert state(db) == ([], [])


def test_public_response_validation_before_commit(db):
    from data import run_prescription_store as store

    token = preview(db)["preview_id"]
    before = state(db)

    def reject(response):
        raise ValueError("synthetic response failure")

    with error("response_invalid"):
        store.confirm_preview(db, token, clock=lambda: NOW, validate_response=reject)
    with error("response_invalid"):
        store.create_preview(
            db, document(), base_revision=0, clock=lambda: NOW + DAY, validate_response=reject
        )
    assert state(db) == before
    saved = confirm(db, token)
    with error("response_invalid"):
        store.confirm_preview(db, token, validate_response=reject)
    assert read(db) == saved


class FaultConnection:
    """Inject SQLite failures around the durable commit, not inside domain code."""

    def __init__(self, conn, fault):
        self.conn = conn
        self.fault = fault

    def __getattr__(self, key):
        return getattr(self.conn, key)

    @property
    def row_factory(self):
        return self.conn.row_factory

    @row_factory.setter
    def row_factory(self, value):
        self.conn.row_factory = value

    def commit(self):
        if self.fault != "before":
            self.conn.commit()
        if self.fault in ("before", "after"):
            raise sqlite3.OperationalError("uncertain")

    def close(self):
        self.conn.close()
        if self.fault == "close":
            raise sqlite3.OperationalError("late")


@pytest.mark.parametrize("fault", ["before", "after", "close"])
def test_commit_exception_outcome_resolved_by_same_token(db, monkeypatch, fault):
    from services import snapshot_runtime

    token = preview(db)["preview_id"]
    connect = db._connect
    marks = []
    with monkeypatch.context() as m:
        m.setattr(db, "_connect", lambda: FaultConnection(connect(), fault))
        m.setattr(snapshot_runtime, "mark_committed", marks.append)
        with error("commit_outcome_unknown") as exc:
            confirm(db, token)
        assert exc.value.operation == "confirm" and exc.value.status == 503
    if fault == "close":
        assert marks == [db]
    assert len(state(db)[1]) == int(fault != "before")
    assert confirm(db, token) == confirm(db, token, NOW + DAY) == read(db)
    assert len(state(db)[1]) == 1


def test_lost_preview_response_only_adds_pending(db, monkeypatch):
    connect = db._connect
    with monkeypatch.context() as m:
        m.setattr(db, "_connect", lambda: FaultConnection(connect(), "after"))
        with error("commit_outcome_unknown") as exc:
            preview(db)
        assert exc.value.operation == "preview"
    preview(db)
    assert list(map(len, state(db))) == [2, 0]


def test_confirm_clock_after_lock(db, monkeypatch):
    from services.run_prescriptions import confirm_preview

    token = preview(db)["preview_id"]
    started = Event()
    connect = db._connect
    now = NOW + DAY - timedelta(seconds=1)

    def traced():
        conn = connect()
        conn.set_trace_callback(lambda q: started.set() if "BEGIN IMMEDIATE" in q else None)
        return conn

    with ThreadPoolExecutor(1) as pool, closing(connect()) as holder:
        holder.execute("BEGIN IMMEDIATE")
        monkeypatch.setattr(db, "_connect", traced)
        future = pool.submit(
            confirm_preview,
            db,
            token,
            validate_response=RunPrescriptionVersion.validate_response,
            clock=lambda: now,
        )
        assert started.wait(5)
        now += timedelta(seconds=2)
        holder.commit()
        with error("preview_expired"):
            future.result(timeout=5)
    assert state(db)[1] == []


@pytest.mark.parametrize("reset_first", [True, False])
def test_confirm_reset_orderings(db, monkeypatch, reset_first):
    from services import snapshot_runtime
    from data import run_prescription_store as store

    token = preview(db)["preview_id"]
    locked, waiting, release = Event(), Event(), Event()

    def pause(*args):
        locked.set()
        assert release.wait(10)
        return False

    if reset_first:
        monkeypatch.setattr(snapshot_runtime, "prepare_reset", pause)
        first, second = db.clear_all_data, lambda: confirm(db, token)
    else:

        def first():
            return store.confirm_preview(db, token, clock=lambda: NOW, validate_response=pause)

        second = db.clear_all_data
    connect = db._connect

    def traced():
        conn = connect()
        conn.set_trace_callback(lambda q: waiting.set() if "BEGIN IMMEDIATE" in q else None)
        return conn

    with ThreadPoolExecutor(2) as pool:
        f = pool.submit(first)
        try:
            assert locked.wait(5)
            monkeypatch.setattr(db, "_connect", traced)
            g = pool.submit(second)
            assert waiting.wait(5)
        finally:
            release.set()
        if reset_first:
            f.result()
            with error("not_found"):
                g.result()
        else:
            g.result()
            assert f.result()["revision"] == 1
    assert state(db) == ([], [])
    with error("not_found"):
        confirm(db, token)


def test_cleanup_never_deletes_linked_preview(db):
    from uuid import uuid4
    from services.run_prescriptions import create_preview

    token = preview(db)["preview_id"]
    confirm(db, token)
    sql(db, f"UPDATE {P} SET applied_revision=NULL, applied_at=NULL")
    create_preview(
        db,
        {**document(), "id": str(uuid4())},
        base_revision=0,
        validate_response=RunPrescriptionPreviewResponse.validate_response,
        clock=lambda: NOW + DAY,
    )
    assert len(state(db)[0]) == 2
    with error("corrupt"):
        confirm(db, token)


def test_cleanup_rejects_bad_candidate(db):
    preview(db)
    sql(db, f"UPDATE {P} SET document_json='bad'")
    before = state(db)
    with error("corrupt"):
        preview(db, when=NOW + DAY)
    assert state(db) == before


def test_snapshot_boundary_marks_only_confirmed_writes(db, monkeypatch):
    from services import snapshot_runtime as runtime

    checks = []

    def degraded(reason):
        checks.append(reason)
        return runtime.empty_status("degraded", "backup_io_error")

    # Simulate the existing local snapshot runtime on this owned store only.
    monkeypatch.setattr(runtime, "_eligible", lambda candidate, demo=False: candidate is db)
    worker = runtime.get_runtime(db)
    monkeypatch.setattr(worker, "check", degraded)
    monkeypatch.setattr(worker, "status", lambda: runtime.empty_status("degraded", "backup_io_error"))
    token = preview(db)["preview_id"]
    saved = confirm(db, token)
    assert read(db) == confirm(db, token) == saved
    with error("stale"):
        preview(db)
    assert checks == ["run_prescription_preview", "run_prescription_confirm"]
    assert runtime.backup_status(db)["state"] == "degraded"
    assert len(state(db)[1]) == 1


def test_head_receipt_mismatch(db):
    first = confirm(db, preview(db)["preview_id"])
    a, b = [preview(db, 1)["preview_id"] for _ in range(2)]
    confirm(db, a)
    sql(db, f"UPDATE {P} SET applied_revision=2,applied_at=created_at WHERE preview_id=?", (b,))
    with error("corrupt"):
        read(db, 2)
    with error("corrupt"):
        preview(db, 2)
    assert confirm(db, first["preview_id"]) == first


def test_missing_second_version_blocks_stale_or_reused_number(db):
    first = confirm(db, preview(db)["preview_id"])
    a, b = [preview(db, 1)["preview_id"] for _ in range(2)]
    confirm(db, a)
    sql(db, f"DELETE FROM {V} WHERE revision=2")
    with error("corrupt"):
        confirm(db, b)
    with error("corrupt"):
        preview(db, 1)
    assert read(db) == first


def test_read_only_and_foreign_store(db, tmp_path, monkeypatch):
    other = Database(str(tmp_path / "foreign.db"))
    p = preview(db)
    with error("not_found"):
        read(db)
    saved = confirm(db, p["preview_id"])
    with error("not_found"):
        confirm(other, p["preview_id"])
    with error("not_found"):
        read(other)
    assert state(other) == ([], [])
    connect = db._connect

    def readonly():
        conn = connect()
        conn.execute("PRAGMA query_only=ON")
        return conn

    monkeypatch.setattr(db, "_connect", readonly)
    assert read(db) == saved


def test_invalid_clock_rejected_and_applied_ignores_clock(db):
    with pytest.raises(ValueError):
        preview(db, when=NOW.replace(tzinfo=None))
    token = preview(db)["preview_id"]
    with pytest.raises(ValueError):
        confirm(db, token, NOW.replace(tzinfo=None))
    assert state(db)[1] == []
    assert confirm(db, token) == confirm(db, token, NOW.replace(tzinfo=None))


def test_linked_history_survives_cleanup_and_stays_readable(db):
    saved = confirm(db, preview(db)["preview_id"])
    token = preview(db, 1, when=NOW + DAY)["preview_id"]
    confirm(db, token, NOW + DAY)
    assert read(db, 1) == saved
    sql(db, f"DELETE FROM {P} WHERE applied_revision=1")
    with error("corrupt"):
        read(db, 1)
    assert read(db, 2)["preview_id"] == token


def test_silent_insert_failure_does_not_issue_fake_authority(db):
    sql(db, f"CREATE TRIGGER skip BEFORE INSERT ON {P} BEGIN SELECT RAISE(IGNORE); END")
    with error("storage_unavailable"):
        preview(db)
    assert state(db) == ([], [])


def test_upgrade_with_existing_legacy_rows_and_no_nested_commit(tmp_path, monkeypatch):
    from data import run_prescription_store as store

    # Simulate the prior schema using the normal bootstrap without the new hook.
    path = tmp_path / "existing.sqlite"
    with monkeypatch.context() as m:
        m.setattr(store, "initialize", lambda conn: None)
        old = Database(str(path))
    sql(old, "INSERT INTO user_settings(key,value) VALUES ('legacy','kept')")
    before = inspect_database(path)["tables"]
    assert P not in before and V not in before
    with closing(old._connect()) as conn:
        conn.execute("BEGIN")
        store.initialize(conn)
        assert conn.in_transaction
        conn.rollback()
    assert inspect_database(path)["tables"] == before
    upgraded = Database(str(path))
    assert state(upgraded) == ([], [])
    after = inspect_database(path)["tables"]
    assert after.keys() - before.keys() == {P, V}
    assert {k: after[k] for k in before} == before
    assert state(Database(str(path))) == ([], [])


@pytest.mark.parametrize("operation", ["preview", "confirm"])
@pytest.mark.parametrize("base, invalid", [(0, 0), (1, -1), (1, 0.5)])
def test_invalid_applied_revision_blocks_writes(db, operation, base, invalid):
    if base:
        confirm(db, preview(db)["preview_id"])
    damaged = preview(db, base)["preview_id"]
    pending = preview(db, base)["preview_id"]
    with closing(db._connect()) as conn, conn:
        conn.execute("PRAGMA ignore_check_constraints=ON")
        conn.execute(
            f"UPDATE {P} SET applied_revision=?, applied_at=created_at WHERE preview_id=?",
            (invalid, damaged),
        )
    before = state(db)
    with error("corrupt") as exc:
        if operation == "preview":
            preview(db, base)
        else:
            confirm(db, pending)
    assert exc.value.status == 503
    assert state(db) == before


def test_half_marker_is_rejected_even_before_expiry_or_stale(db):
    token = preview(db)["preview_id"]
    with closing(db._connect()) as conn, conn:
        conn.execute("PRAGMA ignore_check_constraints=ON")
        conn.execute(f"UPDATE {P} SET applied_at=created_at")
    with error("corrupt"):
        confirm(db, token, NOW + DAY)
    with error("corrupt"):
        preview(db, when=NOW + DAY)


def test_pending_cannot_be_edited_and_unknown_token_cannot_publish(db):
    from uuid import uuid4

    sent = preview(db)
    with error("not_found") as exc:
        confirm(db, str(uuid4()))
    assert exc.value.status == 404
    sent["document"]["steps"][1]["stop"]["value"] = 1
    assert confirm(db, sent["preview_id"])["document"] == document()


def test_stale_preview_does_not_prune_expired_pending(db):
    first, second = preview(db), preview(db)
    confirm(db, first["preview_id"])
    with error("stale"):
        preview(db, when=NOW + DAY)
    with error("preview_expired"):
        confirm(db, second["preview_id"], NOW + DAY)
