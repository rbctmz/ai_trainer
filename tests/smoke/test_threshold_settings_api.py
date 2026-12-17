"""HTTP contract for manual FTP settings (#887 M5)."""
import pytest
from fastapi.testclient import TestClient

from api.deps import get_database
from api.main import app
from data.database import Database


@pytest.fixture
def client_db(tmp_path):
    db = Database(str(tmp_path / "threshold.db"))
    app.dependency_overrides[get_database] = lambda: db
    with TestClient(app) as client:
        yield client, db
    app.dependency_overrides.pop(get_database, None)


def _events(db):
    with db._connect() as conn:
        return conn.execute("SELECT action, value FROM manual_threshold_events ORDER BY id").fetchall()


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


@pytest.mark.parametrize("body", [{"value": x} for x in (1e-160, 0.5, 1.0, "987", True, None, 0, 1001)] + [{}, {"value": 5, "extra": 987}, [], 987, None])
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
    response = client.put("/api/settings/thresholds/ftp", content=b'{"value":987', headers={"content-type": "application/json"})
    assert response.status_code == 422 and "987" not in response.text
    response = client.post("/api/settings/thresholds/ftp/reset", content=b'{"value":987}')
    assert response.status_code == 422 and "987" not in response.text
    assert _events(db) == []
