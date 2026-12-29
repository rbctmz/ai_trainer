"""#887 M7. Exercise the profile and per-sport settings at the HTTP boundary."""

from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import deps
from api.main import app
from config.settings import Settings
from data.database import Database
from scripts.sqlite_backup_restore import backup_database, restore_database
from services.intervals_icu import normalize_athlete_profile

pytestmark = pytest.mark.smoke
ROOT = "/api/settings/thresholds/lthr"
EMPTY = {"value": None, "source": None}


@pytest.fixture
def api(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "synthetic.db"))
    monkeypatch.setitem(app.dependency_overrides, deps.get_database, lambda: db)
    return TestClient(app, raise_server_exceptions=False), db


def _sync(db, run):
    raw = {"sportSettings": [
        {"types": ["Ride"], "eFTPSupported": True, "ftp": 225, "lthr": 155},
        {"types": ["Run"], "lthr": run},
        {"types": ["Swim"], "lthr": 145},
    ]}
    db.save_athlete_profile({**normalize_athlete_profile(raw), "source": "intervals_icu"})


def _get(client):
    response = client.get("/api/athlete-profile")
    assert response.status_code == 200, response.text
    return response.json()


def _events(db, sport):
    return [(e["action"], e["value"]) for e in db.get_manual_threshold_history("lthr", sport)]


@pytest.mark.parametrize("value,explicit,source", [(169, True, "env"), (170, False, "builtin_default")])
def test_read_empty_legacy_and_active_without_profile(api, monkeypatch, value, explicit, source):
    client, db = api
    monkeypatch.setattr(Settings, "USER_LTHR", value)
    monkeypatch.setattr(Settings, "USER_LTHR_EXPLICIT", explicit)
    db.record_manual_threshold("lthr", "swim", 141)
    raw = _get(client)
    assert raw["profile"] is None and not raw["has_data"]
    auto = {"planning": EMPTY, "tss": {"value": value, "source": source}}
    effective = raw["effective_thresholds"]
    assert effective["lthr"] == auto
    slots = effective["lthr_by_sport"]
    for sport in ("bike", "run", "swim"):
        slot = slots[sport]
        assert slot["after_reset"] == auto
        assert slot["profile_status"] == "missing"
        assert slot["profile_synced_at"] is slot["profile_value"] is None
        assert slot["planning_usage"] == ("run_fallback" if sport == "run" else "not_used")
    assert slots["swim"]["planning"] == slots["swim"]["tss"] == {"value": 141, "source": "manual"}
    db.save_athlete_profile({"lthr": 157.5, "source": "intervals_icu"})
    effective = _get(client)["effective_thresholds"]
    assert effective["lthr"] == {"tss": {"value": 157.5, "source": "profile"}, "planning": EMPTY}
    slots = effective["lthr_by_sport"]
    assert slots["bike"]["tss"] == {"value": 157.5, "source": "legacy_profile"}
    assert slots["bike"]["planning"] == EMPTY
    assert slots["bike"]["profile_status"] == "legacy" and slots["bike"]["profile_value"] is None
    assert slots["run"]["tss"] == auto["tss"] and slots["swim"]["after_reset"] == auto


def test_read_all_sports_and_reset_preview_share_one_snapshot(api, monkeypatch):
    client, db = api
    _sync(db, 175.5)
    db.record_manual_threshold("lthr", "run", 185)
    read = db._get_athlete_profile
    calls = []

    def concurrent_write(conn):
        profile = read(conn)
        if not calls:
            calls.append(True)
            _sync(db, 180)
            db.record_manual_threshold("lthr", "run", 187)
        return profile

    monkeypatch.setattr(db, "_get_athlete_profile", concurrent_write)
    monkeypatch.setattr(db, "get_manual_threshold_state", lambda *args: pytest.fail("split snapshot"))
    for manual, imported in [(185, 175.5), (187, 180)]:
        raw = _get(client)
        slots = raw["effective_thresholds"]["lthr_by_sport"]
        assert raw["profile"]["lthr_by_sport"]["run"]["bpm"] == imported
        assert slots["run"]["profile_synced_at"] == raw["profile"]["synced_at"]
        assert slots["run"]["manual_value"] == manual and slots["run"]["manual_at"]
        assert slots["run"]["tss"] == slots["run"]["planning"] == {"value": manual, "source": "manual"}
        assert slots["run"]["profile_value"] == imported
        after = slots["run"]["after_reset"]
        assert after["tss"] == after["planning"] == {"value": imported, "source": "profile"}
        assert slots["bike"]["tss"] == {"value": 155, "source": "profile"}
        assert slots["swim"]["tss"] == {"value": 145, "source": "profile"}


def test_set_equal_to_import_sync_then_reset_per_sport(api):
    client, db = api
    _sync(db, 175)
    before = _get(client)
    for sport, bpm in [("run", 175), ("bike", 1), ("swim", 250)]:
        url = f"{ROOT}/{sport}"
        for _ in range(2):
            response = client.put(url, json={"value": bpm})
            assert response.status_code == 200
            slot = response.json()
            assert slot["tss"] == slot["planning"] == {"value": bpm, "source": "manual"}
            assert slot == _get(client)["effective_thresholds"]["lthr_by_sport"][sport]
        assert _events(db, sport) == [("set", bpm)]
    assert _get(client)["profile"] == before["profile"]
    assert client.put(f"{ROOT}/run", json={"value": 185}).status_code == 200
    _sync(db, 180)
    after = _get(client)["effective_thresholds"]
    assert after["lthr"] == before["effective_thresholds"]["lthr"]
    assert after["ftp"]["tss"] == before["effective_thresholds"]["ftp"]["tss"]
    slots = after["lthr_by_sport"]
    assert slots["run"]["manual_value"] == 185
    for _ in range(2):
        response = client.post(f"{ROOT}/run/reset")
        assert response.status_code == 200
        reset = response.json()
        assert reset["manual_value"] is reset["manual_at"] is None
        assert reset["tss"] == reset["planning"] == {"value": 180, "source": "profile"}
        assert slots["run"]["after_reset"] == reset["after_reset"]
    assert _events(db, "run") == [("set", 175), ("set", 185), ("reset", None)]
    now = _get(client)["effective_thresholds"]["lthr_by_sport"]
    assert now == {**slots, "run": reset}


def test_rejections_do_not_echo_append_or_erase(api):
    client, db = api
    db.record_manual_threshold("lthr", "run", 175)
    url = f"{ROOT}/run"
    bodies = [
        b'{"value":' + token + b'}' for token in
        (b'0', b'-1', b'251', b'239.0', b'2.39e2', b'0.5', b'1e-160',
         b'"239"', b'true', b'false', b'null', b'NaN', b'Infinity', b'9' * 10000)
    ] + [b'', b'[]', b'239', b'null', b'{}', b'{"value":239', b'{"value":239,"extra":1}',
         b'{"value":239,"value":240}', b'{"value":\xff}']
    headers = {"content-type": "application/json"}
    responses = [client.put(url, content=body, headers=headers) for body in bodies]
    responses += [
        client.post(url + "/reset", json={"value": 239}),
        client.post(url + "/reset", content="null", headers=headers),
        client.post(url + "/reset", headers={"content-type": "text/plain"}),
        client.put(url, content='{"value":239}', headers={"content-type": "text/plain"}),
        client.put(f"{ROOT}/unexpected239", json={"value": 239}),
        client.post(f"{ROOT}/unexpected239/reset"),
    ]
    for response in responses:
        assert response.status_code == 422 and "239" not in response.text
    assert _events(db, "run") == [("set", 175)]
    assert not _events(db, "swim") and not _events(db, "bike")
    rows = db.get_coach_decisions(limit=100)
    assert len(rows) == len(responses)
    for row in rows:
        trigger = row["trigger_source"].rsplit(":", 1)[0]
        assert trigger in {f"settings:thresholds:lthr:{s}:{a}" for s in ("run", "unknown") for a in ("set", "reset")}
        assert row["outcome"] == "rejected" and "239" not in row["reason"]


def test_concurrent_commands_return_their_own_snapshot(api):
    client, db = api

    def submit(value):
        response = client.put(f"{ROOT}/bike", json={"value": value})
        assert response.status_code == 200
        return response.json()["manual_value"]

    values = list(range(151, 161)) + [165] * 8
    with ThreadPoolExecutor(max_workers=5) as pool:
        assert list(pool.map(submit, values[:10])) == values[:10]
        assert list(pool.map(submit, values[10:])) == values[10:]
    assert len(_events(db, "bike")) == 11


def test_failed_audit_rolls_back_set_and_reset(api):
    client, db = api
    db.record_manual_threshold("lthr", "run", 175)
    with closing(db._connect()) as conn:
        conn.execute("""CREATE TRIGGER reject_audit BEFORE INSERT ON coach_decisions
                        BEGIN SELECT RAISE(ABORT, 'audit failed'); END""")
    for result in (client.put(f"{ROOT}/run", json={"value": 239}), client.post(f"{ROOT}/run/reset")):
        assert result.status_code == 500 and "239" not in result.text
    assert _events(db, "run") == [("set", 175)] and not db.get_coach_decisions()


def test_demo_audit_restore_and_full_reset(tmp_path, monkeypatch, caplog):
    first, demo = (Database(str(tmp_path / name)) for name in ("first.db", "demo.db"))
    monkeypatch.setattr(deps, "real_database", lambda: first)
    monkeypatch.setattr(deps, "demo_database", lambda: demo)
    client = TestClient(app)
    caplog.set_level("INFO")
    url = f"{ROOT}/swim?demo=1"
    for _ in range(2):
        assert client.put(url, json={"value": 239}).status_code == 200
    assert client.put(url, json={"value": "239"}).status_code == 422
    assert not _events(first, "swim") and not first.get_coach_decisions()
    rows = sorted(demo.get_coach_decisions(), key=lambda row: row["id"])
    assert [r["outcome"] for r in rows] == ["applied", "no_change", "rejected"]
    for row in rows:
        assert row["trigger_source"].startswith("settings:thresholds:lthr:swim:set:")
        assert "239" not in row["reason"]
    assert all("239" not in m for m in caplog.messages)
    saved, restored = tmp_path / "copy.db", tmp_path / "restored.db"
    backup_database(Path(demo.db_path), saved, confirm_stopped=True)
    restore_database(saved, restored, confirm_stopped=True)
    reopened = Database(str(restored))
    assert _events(reopened, "swim") == [("set", 239)]
    assert len(reopened.get_coach_decisions()) == 3
    reopened.clear_all_data()
    assert not _events(reopened, "swim") and not reopened.get_coach_decisions()
