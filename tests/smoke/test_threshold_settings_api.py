"""HTTP contract for manual FTP settings (#887 M5)."""

import pytest
from fastapi.testclient import TestClient

from api.deps import get_database
from api.main import app
from data.database import Database


@pytest.fixture
def client_db(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "threshold.db"))
    monkeypatch.setitem(app.dependency_overrides, get_database, lambda: db)
    return TestClient(app, raise_server_exceptions=False), db


def _events(db):
    return [
        (e["action"], e["value"])
        for e in db.get_manual_threshold_history("ftp", "bike")
    ]


def test_ftp_set_sync_reset_idempotence(client_db):
    client, db = client_db
    db.save_athlete_profile({"ftp": 240, "source": "intervals_icu"})
    url = "/api/settings/thresholds/ftp"
    first = client.put(url, json={"value": 240})
    assert first.status_code == 200
    assert first.json()["tss"] == {"value": 240, "source": "manual"}
    assert client.put(url, json={"value": 240}).status_code == 200
    db.save_athlete_profile({"ftp": 245, "source": "intervals_icu"})
    before = client.get("/api/athlete-profile").json()["effective_thresholds"]["ftp"]
    assert before["planning"] == {"value": 240, "source": "manual"}
    reset = client.post(url + "/reset")
    assert reset.status_code == 200
    assert reset.json()["tss"] == before["after_reset"]["tss"]
    assert reset.json()["planning"] == before["after_reset"]["planning"]
    assert client.post(url + "/reset").status_code == 200
    assert _events(db) == [("set", 240), ("reset", None)]


@pytest.mark.parametrize(
    "body",
    [{"value": x} for x in (1e-160, 0.5, 1.0, "987", True, None, 0, 1001)]
    + [{}, {"value": 5, "extra": 987}, [], 987, None],
)
def test_invalid_ftp_never_echoes_or_writes(client_db, body):
    client, db = client_db
    response = client.put("/api/settings/thresholds/ftp", json=body)
    assert response.status_code == 422
    assert "987" not in response.text
    assert _events(db) == []


@pytest.mark.parametrize("value", [1, 1000])
def test_ftp_bounds(client_db, value):
    client, _ = client_db
    response = client.put("/api/settings/thresholds/ftp", json={"value": value})
    assert response.status_code == 200
    assert response.json()["tss"]["value"] == value


def test_malformed_json_and_reset_body_are_rejected(client_db):
    client, db = client_db
    response = client.put(
        "/api/settings/thresholds/ftp",
        content=b'{"value":987',
        headers={"content-type": "application/json"},
    )
    assert response.status_code == 422 and "987" not in response.text
    response = client.post(
        "/api/settings/thresholds/ftp/reset", content=b'{"value":987}'
    )
    assert response.status_code == 422 and "987" not in response.text
    assert _events(db) == []


@pytest.mark.parametrize("action", ["set", "reset"])
def test_failed_audit_rolls_back_threshold(client_db, action):
    from contextlib import closing

    client, db = client_db
    if action == "reset":
        db.record_manual_threshold("ftp", "bike", 230)
    before = _events(db)
    with closing(db._connect()) as conn:
        conn.execute("""CREATE TRIGGER reject_audit BEFORE INSERT ON coach_decisions
                        BEGIN SELECT RAISE(ABORT, 'audit failed'); END""")
    url = "/api/settings/thresholds/ftp"
    response = (
        client.put(url, json={"value": 987})
        if action == "set"
        else client.post(url + "/reset")
    )
    assert response.status_code == 500
    assert "987" not in response.text
    assert _events(db) == before
    assert not db.get_coach_decisions()


def test_concurrent_put_returns_own_snapshot(client_db):
    from concurrent.futures import ThreadPoolExecutor

    client, db = client_db
    values = list(range(201, 217))

    def submit(value):
        result = client.put("/api/settings/thresholds/ftp", json={"value": value})
        assert result.status_code == 200
        return result.json()["manual_value"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert list(pool.map(submit, values)) == values
        assert list(pool.map(submit, [255] * 8)) == [255] * 8
    assert len(_events(db)) == len(values) + 1


def test_audit_and_demo_isolation(tmp_path, monkeypatch, caplog):
    from api import deps

    caplog.set_level("INFO")

    real = Database(str(tmp_path / "synthetic.db"))
    demo = Database(str(tmp_path / "demo.db"))
    monkeypatch.setattr(deps, "real_database", lambda: real)
    monkeypatch.setattr(deps, "demo_database", lambda: demo)
    url = "/api/settings/thresholds/ftp"
    client = TestClient(app)
    assert client.put(url + "?demo=1", json={"value": 987}).status_code == 200
    assert client.put(url + "?demo=1", json={"value": 987}).status_code == 200
    invalid = client.put(url + "?demo=1", json={"value": "987"})
    assert invalid.status_code == 422 and "987" not in invalid.text
    assert client.post(url + "/reset?demo=1").status_code == 200
    assert client.post(url + "/reset?demo=1").status_code == 200
    assert not real.get_coach_decisions() and not _events(real)
    assert _events(demo) == [("set", 987), ("reset", None)]
    rows = sorted(demo.get_coach_decisions(), key=lambda row: row["id"])
    assert [r["outcome"] for r in rows] == [
        "applied",
        "no_change",
        "rejected",
        "applied",
        "no_change",
    ]
    for row in rows:
        assert row["trigger"] == "settings_change"
        assert row["trigger_source"].startswith("settings:thresholds:ftp:bike:")
        assert "987" not in row["reason"]
        # The random event UUID can contain any run of digits.
        assert row["trigger_source"].rsplit(":", 1)[0] in {
            "settings:thresholds:ftp:bike:set",
            "settings:thresholds:ftp:bike:reset",
        }
    assert all("987" not in message for message in caplog.messages)


def test_wrong_media_type_cannot_change_existing_manual(client_db):
    client, db = client_db
    db.record_manual_threshold("ftp", "bike", 240)
    url = "/api/settings/thresholds/ftp"
    assert (
        client.put(
            url, content='{"value":987}', headers={"Content-Type": "text/plain"}
        ).status_code
        == 422
    )
    assert (
        client.post(
            url + "/reset",
            headers={"Content-Type": "application/x-www-form-urlencoded"},
        ).status_code
        == 422
    )
    assert _events(db) == [("set", 240)]


def test_backup_restore_keeps_threshold_and_audit_together(tmp_path, client_db):
    from pathlib import Path
    from scripts.sqlite_backup_restore import backup_database, restore_database

    client, db = client_db
    result = client.put("/api/settings/thresholds/ftp", json={"value": 251})
    assert result.status_code == 200
    artifact = tmp_path / "copy.db"
    restored = tmp_path / "restored.db"
    backup_database(Path(db.db_path), artifact, confirm_stopped=True)
    restore_database(artifact, restored, confirm_stopped=True)
    reopened = Database(str(restored))
    assert _events(reopened) == [("set", 251)]
    assert reopened.get_coach_decisions()[0]["outcome"] == "applied"
    assert (
        reopened.get_manual_threshold_state("ftp", "bike")["effective_at"]
        == result.json()["manual_at"]
    )
