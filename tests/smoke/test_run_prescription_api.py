"""HTTP acceptance over isolated SQLite. No live athlete, profile or provider."""

import json
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient

from api import deps
from api.main import app
from api.run_prescription_contract import (
    RunPrescriptionPreviewResponse,
    RunPrescriptionVersion,
)
from data import run_prescription_store as store
from data.database import Database
from services.sqlite_snapshot_core import inspect_database
from tests.smoke._run_prescription_fixture import ID, MAX, document
from tests.smoke.test_run_prescription_store import FaultConnection, P, V, sql, state

pytestmark = pytest.mark.smoke
ROOT = "/api/run-prescriptions"
PREVIEW = ROOT + "/preview"
CONFIRM = ROOT + "/confirm"
VERSIONS = f"{ROOT}/{ID}/versions/"
READ = VERSIONS + "1"
EXPORT = READ + "/intervals"


@pytest.fixture
def db(tmp_path):
    return Database(str(tmp_path / "run.sqlite"))


@pytest.fixture
def client(db, monkeypatch):
    monkeypatch.setitem(app.dependency_overrides, deps.get_database, lambda: db)
    return TestClient(app)


def ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def fails(response, status, code, **extra):
    assert response.status_code == status, response.text
    assert response.json() == {"detail": {"code": "run_prescription_" + code, **extra}}


def invalid(response, field):
    assert response.status_code == 422, response.text
    detail = response.json()["detail"]
    assert detail["code"] == "run_prescription_invalid_request"
    assert all(set(f) == {"code", "path"} and f["code"] for f in detail["fields"])
    assert field in [f["path"] for f in detail["fields"]]
    assert "private" not in response.text


def preview(client, base=0, doc=None):
    return ok(
        client.post(
            PREVIEW, json={"base_revision": base, "document": doc or document()}
        )
    )


def command(p):
    return {"preview_id": p["preview_id"], "confirm": True}


def confirm(client, p):
    return ok(client.post(CONFIRM, json=command(p)))


def legacy(path):
    tables = inspect_database(Path(path))["tables"]
    return {k: v for k, v in tables.items() if k not in (P, V)}


@pytest.mark.parametrize("url", [READ, EXPORT])
def test_cold_get_initializes_selected_store_then_reads_only(
    tmp_path, monkeypatch, url
):
    path = str(tmp_path / "demo.sqlite")
    real = str(tmp_path / "real.sqlite")
    monkeypatch.setattr(deps.Settings, "DATABASE_PATH", real)
    monkeypatch.setattr(deps, "DEMO_DB_PATH", path)
    monkeypatch.setattr(deps, "_DB_CACHE", {})
    with monkeypatch.context() as m:
        m.setattr(store, "initialize", lambda conn: None)
        old = Database(path)
        sql(old, "INSERT INTO user_settings(key,value) VALUES ('old','kept')")
    before = legacy(path)
    assert not {P, V}.intersection(inspect_database(Path(path))["tables"])
    init, reads = [], []
    connect, initialize = Database._connect, Database.init_tables

    def traced(self):
        assert self.db_path == path
        conn = connect(self)
        conn.set_trace_callback(reads.append)
        return conn

    def bootstrap(self):
        initialize(self)
        init.extend(reads)
        reads.clear()

    monkeypatch.setattr(Database, "_connect", traced)
    monkeypatch.setattr(Database, "init_tables", bootstrap)
    client = TestClient(app)
    for attempt in range(2):
        fails(client.get(url, params={"demo": 1}), 404, "not_found")
        assert list(deps._DB_CACHE) == [path]
        if attempt == 0:
            assert all(
                any("CREATE TABLE" in q and table in q for q in init)
                for table in (P, V)
            )
            init.clear()
        else:
            assert not init
        assert reads.count("BEGIN") == 1
        assert all(
            q.strip().split()[0] in ("BEGIN", "SELECT", "ROLLBACK") for q in reads
        )
        assert all(any(table in q for q in reads) for table in (P, V))
        reads.clear()
    assert state(deps._DB_CACHE[path]) == ([], [])
    assert before == legacy(path)
    assert not Path(real).exists()


def test_fixture_round_trip(client, db):
    before = legacy(db.db_path)
    p = preview(client)
    assert p["document"] == document() and p["base_revision"] == 0
    assert not state(db)[1]
    fails(client.get(READ), 404, "not_found")
    v = confirm(client, p)
    assert v == confirm(client, p) == ok(client.get(READ))
    assert v["document"] == document() and v["fingerprint"] == p["fingerprint"]
    assert v["id"] == ID and v["revision"] == 1 and v["preview_id"] == p["preview_id"]
    assert ok(client.get(EXPORT))["type"] == "Run"
    assert legacy(db.db_path) == before


def test_selected_store_isolation(tmp_path, monkeypatch):
    real = Database(str(tmp_path / "real.sqlite"))
    monkeypatch.setattr(deps, "real_database", lambda: real)
    monkeypatch.setattr(deps.Settings, "DATABASE_PATH", real.db_path)
    monkeypatch.setattr(deps, "DEMO_DB_PATH", str(tmp_path / "demo.sqlite"))
    monkeypatch.setattr(deps, "_DB_CACHE", {})
    client = TestClient(app)
    p = ok(
        client.post(
            PREVIEW + "?demo=1", json={"document": document(), "base_revision": 0}
        )
    )
    fails(client.post(CONFIRM, json=command(p)), 404, "not_found")
    v = ok(client.post(CONFIRM + "?demo=1", json=command(p)))
    for url in (READ, EXPORT):
        fails(client.get(url), 404, "not_found")
        assert ok(client.get(url + "?demo=1"))["fingerprint"] == v["fingerprint"]
    assert state(real) == ([], [])


def test_export_fingerprint_matches_version(client):
    versions = []
    for base, seconds in enumerate([270, 360, None]):
        doc = document(seconds)
        p = preview(client, base, doc)
        v = confirm(client, p)
        assert v["fingerprint"] == p["fingerprint"]
        assert v["document"] == p["document"] == doc
        versions.append(v)
    assert len({v["fingerprint"] for v in versions}) == 3
    descriptions = set()
    for i, v in enumerate(versions, 1):
        url = VERSIONS + str(i)
        assert ok(client.get(url)) == v == confirm(client, v)
        artifact = ok(client.get(url + "/intervals"))
        assert set(artifact) == {"type", "format", "description", "fingerprint"}
        assert artifact["fingerprint"] == v["fingerprint"]
        descriptions.add(artifact["description"])
    assert len(descriptions) == 1


@pytest.mark.parametrize(
    "field,bad",
    [
        ("stop.value", True),
        ("stop.value", MAX + 1),
        ("stop.unit", "private"),
        ("target.fast", 285.4),
        ("target.slow", "private"),
        ("target.fast", MAX + 1),
        ("target.slow", MAX + 1),
        ("estimated_duration.seconds", MAX + 1),
        ("repeat_index", MAX + 1),
        ("target", None),
        ("stop.kind", "private"),
        ("estimated_duration.source", "private"),
        ("target.type", "heart_rate"),
        ("id", "private"),
        ("name", "private\nRep"),
    ],
)
def test_invalid_before_write(client, db, field, bad):
    doc = document(270)
    parent = doc["steps"][1]
    *keys, key = field.split(".")
    for k in keys:
        parent = parent[k]
    parent[key] = bad
    invalid(
        client.post(PREVIEW, json={"document": doc, "base_revision": 0}),
        "document.steps.1." + field,
    )
    assert state(db) == ([], [])


@pytest.mark.parametrize(
    "field", ["base_revision", "document.steps.1.stop.value", "confirm"]
)
def test_oversized_json_integer_keeps_field_and_does_not_write(client, db, field):
    if field == "confirm":
        url, body = CONFIRM, {**command(preview(client)), "confirm": "oversized"}
    else:
        url, body = PREVIEW, {"document": document(), "base_revision": 0}
        if field == "base_revision":
            body["base_revision"] = "oversized"
        else:
            body["document"]["steps"][1]["stop"]["value"] = "oversized"
    before = state(db)
    digits = "9" * 5000
    raw = json.dumps(body).replace('"oversized"', digits)
    response = client.post(
        url, content=raw, headers={"content-type": "application/json"}
    )
    invalid(response, field)
    assert digits not in response.text
    assert state(db) == before


def test_missing_double_stop_and_duplicate_step(client, db):
    doc = document()
    step = doc["steps"][1]
    step["stop"]["seconds"] = 300
    body = {"document": doc, "base_revision": 0}
    invalid(client.post(PREVIEW, json=body), "document.steps.1.stop")
    del step["stop"]
    invalid(client.post(PREVIEW, json=body), "document.steps.1.stop")
    step["stop"] = doc["steps"][0]["stop"]
    step["id"] = doc["steps"][0]["id"]
    invalid(client.post(PREVIEW, json=body), "document")
    assert state(db) == ([], [])


def test_invalid_envelopes(client, db):
    body = {"document": document(), "base_revision": 0}
    invalid(client.post(PREVIEW, json={**body, "base_revision": MAX}), "base_revision")
    invalid(
        client.post(PREVIEW, json={**body, "document": {**document(), "steps": []}}),
        "document.steps",
    )
    invalid(client.post(PREVIEW, json={**body, "private": "private"}), "body")
    invalid(
        client.post(
            PREVIEW,
            content=b'{"private":',
            headers={"content-type": "application/json"},
        ),
        "body",
    )
    invalid(client.get(READ.replace(ID, "private")), "id")
    invalid(client.get(READ, params={"db_path": "private"}), "query")
    assert state(db) == ([], [])
    p = preview(client)
    before = state(db)
    invalid(client.post(CONFIRM, json={**command(p), "confirm": 1}), "confirm")
    invalid(client.post(CONFIRM, json={**command(p), "document": document()}), "body")
    assert state(db) == before


@pytest.mark.parametrize("bad", [0, -1, 1.5, True, float("nan"), float("inf")])
def test_invalid_stop_and_estimate_json(client, db, bad):
    doc = document(270)
    doc["steps"][1]["stop"]["value"] = bad
    doc["steps"][1]["estimated_duration"]["seconds"] = bad
    response = client.post(
        PREVIEW,
        content=json.dumps({"document": doc, "base_revision": 0}),
        headers={"content-type": "application/json"},
    )
    invalid(response, "document.steps.1.stop.value")
    invalid(response, "document.steps.1.estimated_duration.seconds")
    assert state(db) == ([], [])


@pytest.mark.parametrize("suffix", ["", "/intervals"])
def test_get_revision_is_canonical(client, suffix):
    for bad in [
        "0",
        "01",
        "-1",
        "+1",
        "1.0",
        "1e2",
        "%201",
        "1%20",
        "a",
        str(MAX + 1),
        "9" * 5000,
    ]:
        invalid(client.get(VERSIONS + bad + suffix), "revision")
    fails(client.get(VERSIONS + str(MAX) + suffix), 404, "not_found")


def test_safe_integer_boundaries(client):
    doc = document(MAX)
    step = doc["steps"][1]
    step["target"].update(fast=MAX, slow=MAX)
    step["stop"]["value"] = step["repeat_index"] = MAX
    doc["steps"] = [step]
    fails(
        client.post(PREVIEW, json={"document": doc, "base_revision": MAX - 1}),
        409,
        "stale",
    )
    assert confirm(client, preview(client, doc=doc))["document"] == doc
    assert ok(client.get(READ))["document"] == doc
    assert f"{MAX}mtr" in ok(client.get(EXPORT))["description"]


@pytest.mark.skipif(
    not shutil.which("node"), reason="Node required for web JSON round trip"
)
def test_web_json_precision(client):
    version = confirm(client, preview(client, doc=document(MAX)))
    body = {"version": version, "base_revision": MAX - 1, "revision": MAX}
    js = """
        const data = JSON.parse(require("fs").readFileSync(0, "utf8"));
        const seconds = data.version.document.steps[1].estimated_duration.seconds;
        if (seconds !== Number.MAX_SAFE_INTEGER || data.base_revision + 1 !== data.revision)
          throw Error("unsafe revision or estimate");
        process.stdout.write(JSON.stringify(data));
    """
    result = subprocess.run(
        ["node", "-e", js],
        input=json.dumps(body),
        text=True,
        capture_output=True,
        check=True,
        timeout=15,
    )
    assert json.loads(result.stdout) == body


@pytest.mark.parametrize(
    "title,name", [("3x", "Rep"), ("Бег", "Rep 30s"), ("Бег", "- Rep")]
)
def test_unsafe_label_only_blocks_export(client, db, title, name):
    doc = document()
    doc["title"] = title
    doc["steps"][0]["name"] = name
    v = confirm(client, preview(client, doc=doc))
    before = state(db)
    response = client.get(EXPORT)
    assert response.status_code == 422
    assert response.json()["detail"] == {"code": "run_label_not_serializable"}
    assert ok(client.get(READ)) == v
    assert state(db) == before


@pytest.mark.parametrize(
    "index,name",
    [
        (1, "Press lap when ready"),
        (0, "Easy PRESS LAP now"),
        (1, "Press Lap"),
        (0, "Ramp"),
        (1, "Easy Freeride"),
    ],
)
def test_step_directives_block_only_export(client, db, index, name):
    doc = document()
    doc["steps"][index]["name"] = name
    saved = confirm(client, preview(client, doc=doc))
    before = state(db)
    response = client.get(EXPORT)
    assert response.status_code == 422
    assert response.json() == {"detail": {"code": "run_label_not_serializable"}}
    assert ok(client.get(READ)) == saved
    assert saved["document"] == doc
    assert state(db) == before


def test_step_directive_substrings_are_plain_text(client):
    doc = document()
    doc["steps"][1]["name"] = "Express lap Rampart"
    confirm(client, preview(client, doc=doc))
    assert "- Express lap Rampart 1000mtr " in ok(client.get(EXPORT))["description"]


def test_four_operations_do_not_call_legacy(client, monkeypatch):
    forbidden = Mock(side_effect=AssertionError("legacy/provider called"))
    for path in (
        "models.plan_intervals.project_planned_intervals",
        "models.plan_vs_fact.match_plan_vs_fact",
        "models.fit_export.resolve_export_steps",
        "models.workout_catalog.materialize_workout",
        "models.workout_catalog.rescale_materialized_session",
        "models.intervals_workout_delivery._step_seconds",
        "models.intervals_workout_delivery.build_intervals_workout_description",
        "services.intervals_plan_delivery.deliver_active_plan",
        "services.intervals_icu.IntervalsICUClient.__init__",
        "data.garmin_client.GarminClient.__init__",
    ):
        monkeypatch.setattr(path, forbidden)
    confirm(client, preview(client))
    ok(client.get(READ))
    ok(client.get(EXPORT))
    forbidden.assert_not_called()


def test_other_operation_routes_absent(client):
    for suffix in ("fit", "tcx", "assessment", "rescale", "delivery"):
        assert client.get(READ + "/" + suffix).status_code == 404
    paths = app.openapi()["paths"]
    assert {p for p in paths if p.startswith(ROOT)} == {
        PREVIEW,
        CONFIRM,
        ROOT + "/{id}/versions/{revision}",
        ROOT + "/{id}/versions/{revision}/intervals",
    }


@pytest.mark.parametrize("historical", [False, True])
@pytest.mark.parametrize(
    "mutation,status",
    [
        ("intact", 200),
        ("both", 404),
        ("version", 503),
        ("receipt", 503),
        ("mismatch", 503),
        ("duplicate", 503),
        ("corrupt", 503),
    ],
)
def test_both_gets_version_receipt_matrix(client, db, historical, mutation, status):
    extra = preview(client)
    v = confirm(client, preview(client))
    if historical:
        confirm(client, preview(client, 1))
    if mutation in ("both", "version"):
        sql(db, f"DELETE FROM {V} WHERE revision=1")
    if mutation in ("both", "receipt"):
        sql(db, f"DELETE FROM {P} WHERE applied_revision=1")
    if mutation == "mismatch":
        sql(db, f"UPDATE {V} SET preview_id=? WHERE revision=1", (extra["preview_id"],))
    if mutation == "duplicate":
        sql(
            db,
            f"UPDATE {P} SET applied_revision=1, applied_at=created_at WHERE preview_id=?",
            (extra["preview_id"],),
        )
    if mutation == "corrupt":
        sql(db, f"UPDATE {V} SET document_json='private' WHERE revision=1")
    before = state(db)
    for url in (READ, EXPORT):
        response = client.get(url)
        if status == 200:
            assert ok(response)["fingerprint"] == v["fingerprint"]
        else:
            fails(response, status, "not_found" if status == 404 else "corrupt")
    assert state(db) == before


def test_conflict_and_expiry(client, monkeypatch):
    now = datetime.now(timezone.utc)
    monkeypatch.setattr(store, "_now", lambda clock: now)
    p, other = preview(client), preview(client)
    v = confirm(client, p)
    fails(client.post(CONFIRM, json=command(other)), 409, "stale")
    now += timedelta(days=1)
    fails(client.post(CONFIRM, json=command(other)), 409, "preview_expired")
    assert confirm(client, p) == v
    preview(client, 1)
    fails(client.post(CONFIRM, json=command(other)), 404, "not_found")


def test_missing_head_fails_before_preview_or_confirm(client, db):
    pending = preview(client)
    confirm(client, preview(client))
    sql(db, f"DELETE FROM {V}")
    before = state(db)
    fails(
        client.post(PREVIEW, json={"base_revision": 0, "document": document()}),
        503,
        "corrupt",
    )
    fails(client.post(CONFIRM, json=command(pending)), 503, "corrupt")
    assert state(db) == before


def test_storage_failure_is_sanitized_and_retryable(client, db):
    p = preview(client)
    before = state(db)
    sql(
        db,
        f"CREATE TRIGGER fail BEFORE UPDATE ON {P} BEGIN SELECT RAISE(ABORT,'private'); END",
    )
    fails(client.post(CONFIRM, json=command(p)), 503, "storage_unavailable")
    assert state(db) == before
    sql(db, "DROP TRIGGER fail")
    assert confirm(client, p) == ok(client.get(READ))


@pytest.mark.parametrize("operation", ["preview", "confirm"])
def test_write_outcomes(client, db, monkeypatch, operation):
    if operation == "confirm":
        model, url, body = RunPrescriptionVersion, CONFIRM, command(preview(client))
    else:
        model, url, body = (
            RunPrescriptionPreviewResponse,
            PREVIEW,
            {"document": document(), "base_revision": 0},
        )
    before = state(db)
    with monkeypatch.context() as m:
        m.setattr(model, "validate_response", Mock(side_effect=ValueError("private")))
        fails(client.post(url, json=body), 500, "response_invalid")
    assert state(db) == before
    connect = db._connect
    with monkeypatch.context() as m:
        m.setattr(db, "_connect", lambda: FaultConnection(connect(), "close"))
        fails(
            client.post(url, json=body),
            503,
            "commit_outcome_unknown",
            operation=operation,
        )
    result = ok(client.post(url, json=body))
    if operation == "confirm":
        assert result == ok(client.get(READ))
        assert list(map(len, state(db))) == [1, 1]
    else:
        assert list(map(len, state(db))) == [2, 0]


def test_reset_recreate_same_address_old_token_stays_invalid(client, db):
    old = confirm(client, preview(client))
    db.clear_all_data()
    for url in (READ, EXPORT):
        fails(client.get(url), 404, "not_found")
    new = confirm(client, preview(client, doc=document(270)))
    assert old["preview_id"] != new["preview_id"]
    assert old["fingerprint"] != new["fingerprint"]
    assert ok(client.get(READ)) == new
    assert ok(client.get(EXPORT))["fingerprint"] == new["fingerprint"]
    fails(client.post(CONFIRM, json=command(old)), 404, "not_found")


def test_delayed_confirm_response_does_not_restore_after_reset(client, db, monkeypatch):
    from services import run_prescriptions

    p = preview(client)
    apply = run_prescriptions.confirm_preview

    def reset_before_return(*args, **kwargs):
        saved = apply(*args, **kwargs)
        db.clear_all_data()
        return saved

    with monkeypatch.context() as m:
        m.setattr(run_prescriptions, "confirm_preview", reset_before_return)
        assert confirm(client, p)["revision"] == 1
    fails(client.post(CONFIRM, json=command(p)), 404, "not_found")
    assert state(db) == ([], [])
