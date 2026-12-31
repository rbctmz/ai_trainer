"""#953: local evidence, conditional adoption and the #887 lifecycle on disposable stores."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from api import deps
from api.main import app
from data.database import Database
from models.activity_intervals import normalize_garmin_splits_payload
from scripts.sqlite_backup_restore import backup_database, restore_database
from tests.smoke._lthr_estimate_fixtures import EXPECTED, efforts, profile, seed_estimates
from utils.athlete_time import athlete_local_date

pytestmark = pytest.mark.smoke
ROOT = "/api/settings/thresholds/lthr"
READ = ROOT + "/estimates"


@pytest.fixture
def api(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "synthetic.db"))
    monkeypatch.setitem(app.dependency_overrides, deps.get_database, lambda: db)
    return TestClient(app, raise_server_exceptions=False), db


def _read(client, query=""):
    response = client.get(READ + query)
    assert response.status_code == 200, response.text
    return response.json()


def _apply(client, sport, token, query=""):
    return client.post(f"{ROOT}/{sport}/apply-estimate{query}", json={"token": token})


def _events(db, sport):
    return [(e["action"], e["value"]) for e in db.get_manual_threshold_history("lthr", sport)]


def _sql(db, sql, args=()):
    with closing(db._connect()) as conn, conn:
        return conn.execute(sql, args).fetchall()


def test_no_history_then_live_recomputation_without_writes_or_private_payload(api, monkeypatch):
    client, db = api
    today = athlete_local_date()
    empty = _read(client)
    assert empty["method"] == "history_v1"
    assert empty["from_date"] == str(today - timedelta(days=90))
    assert empty["to_date"] == str(today - timedelta(days=1))
    for sport in EXPECTED:
        slot = empty[sport]
        assert slot["reason"] == "no_history" and slot["activity_count"] == 0
        assert slot["value"] is slot["quality"] is slot["token"] is None
        assert slot["evidence"] == []

    seed_estimates(db, today)
    before = client.get("/api/athlete-profile").json()
    connections = []
    original = db._connect

    def track():
        conn = original()
        conn.execute("PRAGMA query_only=ON")
        connections.append(conn)
        return conn

    with monkeypatch.context() as patch:
        patch.setattr(db, "_connect", track)
        estimates = _read(client)
        assert len(connections) == 1
        assert _read(client) == estimates

    for sport, expected in EXPECTED.items():
        slot = estimates[sport]
        assert slot["status"] == "available" and slot["reason"] is None
        assert slot["value"] == expected and slot["quality"] == "limited"
        assert slot["activity_count"] == len(slot["evidence"]) == 2
        assert slot["token"] and slot["spread_bpm"] == (3 if sport == "run" else 4)
        assert slot["current"] == before["effective_thresholds"]["lthr_by_sport"][sport]["tss"]
        assert not _events(db, sport)
    assert estimates["swim"]["evidence"][0]["basis"] == "css"
    for private in ("private-", "secret-activity-name", "intervals_json", "activity_id", str(db.db_path)):
        assert private not in str(estimates)
    assert not db.get_coach_decisions()
    _sql(db, "DELETE FROM activities WHERE activity_id = 'private-running-0'")
    assert _read(client)["run"]["reason"] == "one_day"


@pytest.mark.parametrize("sport", EXPECTED)
def test_adopt_once_same_as_import_or_over_manual_then_sync_reset(api, sport):
    client, db = api
    seed_estimates(db)
    if sport == "run":
        db.save_athlete_profile(profile(run=EXPECTED["run"]))
    if sport == "bike":
        db.record_manual_threshold("lthr", sport, 150)
    history = _events(db, sport)
    original = client.get("/api/athlete-profile").json()
    shown = _read(client)
    token = shown[sport]["token"]
    assert token
    facts = _sql(db, "SELECT * FROM activities ORDER BY activity_id")
    result = _apply(client, sport, token)
    assert result.status_code == 200, result.text
    saved = result.json()
    assert saved["manual_value"] == EXPECTED[sport]
    assert saved["tss"] == saved["planning"] == {"source": "manual", "value": EXPECTED[sport]}
    assert _apply(client, sport, token).status_code == 409
    assert _events(db, sport) == history + [("set", EXPECTED[sport])]
    updated = _read(client)
    assert updated[sport]["reason"] == "already_manual"
    assert updated[sport]["token"] is None and updated[sport]["value"] == EXPECTED[sport]
    assert all(updated[s] == shown[s] for s in EXPECTED if s != sport)
    current = client.get("/api/athlete-profile").json()
    assert current["profile"] == original["profile"]
    assert current["effective_thresholds"]["ftp"] == original["effective_thresholds"]["ftp"]
    assert current["effective_thresholds"]["lthr_by_sport"][sport] == saved
    assert facts == _sql(db, "SELECT * FROM activities ORDER BY activity_id")
    db.save_athlete_profile(profile(run=177))
    assert _read(client)[sport]["current"] == saved["tss"]
    reset = client.post(f"{ROOT}/{sport}/reset").json()
    assert reset["tss"] == {"value": {"bike": 158, "run": 177, "swim": 145}[sport], "source": "profile"}
    assert _apply(client, sport, token).status_code == 409
    assert _events(db, sport)[-1] == ("reset", None)


@pytest.mark.parametrize("change", ["new_manual", "reset_cycle", "observation", "identity", "profile",
                                    "reference", "missing", "ambiguous", "day"])
def test_stale_preview_cannot_overwrite_changed_state_even_for_identical_bpm(api, change, monkeypatch):
    client, db = api
    seed_estimates(db)
    token = _read(client)["run"]["token"]
    if change == "new_manual":
        db.record_manual_threshold("lthr", "run", 178)
    elif change == "reset_cycle":
        db.record_manual_threshold("lthr", "run", 178)
        db.reset_manual_threshold("lthr", "run")
    elif change == "observation":
        _sql(db, "UPDATE activities SET avg_hr=avg_hr+1 WHERE activity_id='private-running-0'")
    elif change == "identity":
        _sql(db, "UPDATE activities SET activity_id='another-id' WHERE activity_id='private-running-0'")
    elif change == "profile":
        db.save_athlete_profile(profile(run=168))
    elif change == "reference":
        db.save_athlete_profile({**profile(), "threshold_pace_seconds_per_km": 301})
    elif change == "missing":
        _sql(db, "DELETE FROM activities")
    elif change == "ambiguous":
        _sql(db, """INSERT INTO activity_provider_links
            (canonical_activity_id, provider, provider_activity_id, match_status)
            VALUES ('private-running-0', 'intervals', 'untrusted', 'ambiguous')""")
    else:
        today = athlete_local_date()
        monkeypatch.setattr("api.lthr_estimates.athlete_local_date", lambda: today + timedelta(days=1))
    history = _events(db, "run")
    response = _apply(client, "run", token)
    assert response.status_code == 409 and token not in response.text
    assert _events(db, "run") == history


def test_reject_foreign_sport_body_and_malformed_requests_without_echo(api, caplog):
    client, db = api
    seed_estimates(db)
    token = _read(client)["bike"]["token"]
    assert _apply(client, "run", token).status_code == 409
    assert _apply(client, "other", token).status_code == 422
    assert _apply(client, "bike", "0" * 64).status_code == 409
    url = f"{ROOT}/bike/apply-estimate"
    headers = {"Content-Type": "application/json"}
    for body in ("", "null", "[]", '{"token":true}', '{"value":153}', '{"token":{}}',
                 '{"token":"private-secret"}', f'{{"token":"{token}","value":153}}',
                 f'{{"token":"{token}","token":"{token}"}}'):
        response = client.post(url, content=body, headers=headers)
        assert response.status_code == 422
        assert token not in response.text and "private-secret" not in response.text
    assert client.post(url, content=f'{{"token":"{token}"}}').status_code == 422
    assert all(not _events(db, sport) for sport in EXPECTED)
    assert all(token not in m for m in caplog.messages)
    assert not any(token in str(line) or "private-secret" in str(line) for line in db.get_coach_decisions())


def test_concurrent_replays_once_and_audit_is_atomic(api):
    client, db = api
    seed_estimates(db)
    token = _read(client)["run"]["token"]
    _sql(db, """CREATE TRIGGER reject_audit BEFORE INSERT ON coach_decisions
             BEGIN SELECT RAISE(ABORT, 'audit failed'); END""")
    assert _apply(client, "run", token).status_code == 500
    assert not _events(db, "run")
    _sql(db, "DROP TRIGGER reject_audit")
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _apply(client, "run", token).status_code, range(6)))
    assert sorted(results) == [200] + [409] * 5
    assert _events(db, "run") == [("set", 164)]
    applied = [row for row in db.get_coach_decisions() if row["outcome"] == "applied"]
    assert len(applied) == 1
    assert "164" not in applied[0]["reason"] and "private-" not in str(applied[0])
    assert token not in str(applied[0])


def test_demo_scope_restore_and_full_reset(tmp_path, monkeypatch):
    primary, demo = [Database(str(tmp_path / f"{n}.db")) for n in ("primary", "demo")]
    for store in primary, demo:
        seed_estimates(store)
    monkeypatch.setattr(deps, "real_database", lambda: primary)
    monkeypatch.setattr(deps, "demo_database", lambda: demo)
    client = TestClient(app)
    shown = _read(client, "?demo=1")
    token = shown["swim"]["token"]
    assert token != _read(client)["swim"]["token"]
    assert _apply(client, "swim", token).status_code == 409
    assert _apply(client, "swim", token, "?demo=1").status_code == 200
    assert not _events(primary, "swim")
    assert _events(demo, "swim") == [("set", 141)]
    saved, restored = tmp_path / "backup.db", tmp_path / "restored.db"
    backup_database(Path(demo.db_path), saved, confirm_stopped=True)
    restore_database(saved, restored, confirm_stopped=True)
    reopened = Database(str(restored))
    assert _events(reopened, "swim") == [("set", 141)]
    monkeypatch.setattr(deps, "demo_database", lambda: reopened)
    assert _read(client, "?demo=1")["swim"]["reason"] == "already_manual"
    reopened.clear_all_data()
    assert not _events(reopened, "swim")
    assert _read(client, "?demo=1")["swim"]["reason"] == "no_history"
    assert _apply(client, "swim", token, "?demo=1").status_code == 409


def test_cached_garmin_test_not_counted_twice_or_fetched(api, monkeypatch):
    client, db = api
    today = athlete_local_date()
    db.save_athlete_profile(profile())
    bike = [row for row in efforts(today) if row["sport"] == "cycling"]
    db.save_activities([{**row, "duration_minutes": 75, "moving_duration_minutes": 70} for row in bike])
    assert _read(client)["bike"]["value"] is None
    for row in bike:
        activity_id = row["activity_id"]
        laps = normalize_garmin_splits_payload({"lapDTOs": [
            {"duration": seconds, "elapsedDuration": seconds, "movingDuration": seconds,
             "averagePower": 245, "averageHR": hr, "maxHR": hr + 8, "intensityType": "ACTIVE"}
            for seconds, hr in [(600, 147), (1200, row["avg_hr"])]
        ]})
        db.save_activity_intervals(activity_id, {
            "source": "intervals", "intervals": [], "groups": [], "garmin_laps": laps["intervals"],
        })
        for provider in ("garmin", "intervals"):
            _sql(db, """INSERT INTO activity_provider_links
                (canonical_activity_id, provider, provider_activity_id, match_status)
                VALUES (?, ?, ?, 'matched')""", (activity_id, provider, activity_id))
    monkeypatch.setattr("services.intervals_icu.get_client", lambda: pytest.fail("unexpected provider"))
    slot = _read(client)["bike"]
    assert slot["value"] == 153 and slot["activity_count"] == 2
    assert [row["source"] for row in slot["evidence"]] == ["garmin_test", "garmin_test"]
    _sql(db, "UPDATE activity_intervals SET intervals_json='{' WHERE activity_id=?", (bike[0]["activity_id"],))
    assert _read(client)["bike"]["reason"] == "one_day"
    assert _apply(client, "bike", slot["token"]).status_code == 409


def _feedback(db, key, ids, score, *, status="active", revision=1):
    db.save_session_feedback({
        "fingerprint": f"{key}-{revision}", "target_key": key, "session_id": key,
        "match_snapshot": {}, "actual_activity_ids": ids, "completion_status": "completed",
        "session_rpe_1_10": score, "source": "user_web", "session_end_provenance": "observed",
        "status": status, "rule_version": "synthetic", "submitted_at": f"{athlete_local_date()}T10:00:00Z",
    })


def test_feedback_only_current_unambiguous_single_activity_can_establish_effort(api):
    client, db = api
    rows = [r for r in efforts(athlete_local_date()) if r["sport"] == "running"]
    db.save_activities(rows)
    assert _read(client)["run"]["reason"] == "no_intensity"
    a, b = [row["activity_id"] for row in rows]
    _feedback(db, "one", [a], 8)
    _feedback(db, "two", [b, "other"], 9)
    assert _read(client)["run"]["reason"] == "one_day"
    _feedback(db, "two", [b], 9, revision=2)
    shown = _read(client)["run"]
    assert shown["value"] == 164 and shown["evidence"][0]["basis"] == "rpe"
    _feedback(db, "two", [b], None, status="tombstone", revision=3)
    assert _apply(client, "run", shown["token"]).status_code == 409
    assert _read(client)["run"]["reason"] == "one_day"
    _feedback(db, "extra", [a], 6)
    assert _read(client)["run"]["value"] is None


def test_no_implicit_ftp_and_explicit_manual_override_changes_eligibility(api, monkeypatch):
    from config.settings import Settings

    client, db = api
    monkeypatch.setattr(Settings, "USER_FTP", 240)
    monkeypatch.setattr(Settings, "USER_FTP_EXPLICIT", True)
    db.save_activities(efforts(athlete_local_date()))
    assert _read(client)["bike"]["reason"] == "no_intensity"
    db.record_manual_threshold("ftp", "bike", 240)
    slot = _read(client)["bike"]
    assert slot["value"] == 153
    db.reset_manual_threshold("ftp", "bike")
    assert _apply(client, "bike", slot["token"]).status_code == 409


def test_read_profile_history_and_journal_in_one_snapshot(api, monkeypatch):
    client, db = api
    seed_estimates(db)
    read_profile = db._get_athlete_profile

    def change_after_profile(conn):
        result = read_profile(conn)
        db.record_manual_threshold("lthr", "run", 189)
        _sql(db, "DELETE FROM activities WHERE sport='running'")
        return result

    with monkeypatch.context() as patch:
        patch.setattr(db, "_get_athlete_profile", change_after_profile)
        snapshot = _read(client)
    assert snapshot["run"]["value"] == 164
    assert snapshot["run"]["current"] == {"source": "profile", "value": 170}
    latest = _read(client)["run"]
    assert latest["reason"] == "no_history"
    assert latest["current"] == {"source": "manual", "value": 189}


@pytest.mark.parametrize("primary", ["intervals", "garmin"])
def test_real_provider_normalization_merge_and_adoption_preserve_provider_facts(api, primary):
    from services.activity_ingest import ingest_provider_activity, normalize_provider_activity

    client, db = api
    db.save_athlete_profile(profile())
    bike = [row for row in efforts(athlete_local_date()) if row["sport"] == "cycling"]
    for index, row in enumerate(bike):
        key = str(333 + index)
        native = normalize_provider_activity({**row, "activity_id": key, "source_tss": 81}, "garmin")
        copy = normalize_provider_activity({
            "id": f"i{key}", "type": "Ride", "external_id": key, "source": "GARMIN_CONNECT",
            "start_date_local": row["started_at_utc"], "start_date": row["started_at_utc"],
            "moving_time": 3000, "elapsed_time": 3000, "icu_average_watts": 240,
            "average_heartrate": row["avg_hr"], "max_heartrate": row["max_hr"],
            "icu_training_load": 90, "distance": 25000,
        }, "intervals")
        # The two days arrive in opposite orders, each with a duplicate import.
        for candidate in ((native, copy, native) if index else (copy, native, copy)):
            ingest_provider_activity(db, candidate, primary_source=primary)
        if not index:
            first = _read(client)["bike"]
            assert first["reason"] == "one_day" and first["activity_count"] == 1
    shown = _read(client)["bike"]
    assert shown["value"] == 153 and shown["activity_count"] == 2
    links = _sql(db, "SELECT * FROM activity_provider_links ORDER BY id")
    facts = _sql(db, "SELECT * FROM activities ORDER BY activity_id")
    assert len(links) == 4 and len(facts) == 2
    assert _apply(client, "bike", shown["token"]).status_code == 200
    assert links == _sql(db, "SELECT * FROM activity_provider_links ORDER BY id")
    assert facts == _sql(db, "SELECT * FROM activities ORDER BY activity_id")


def test_only_attributed_athlete_feedback_can_fill_a_missing_reference(api):
    client, db = api
    rows = [r for r in efforts(athlete_local_date()) if r["sport"] == "running"]
    db.save_activities(rows)
    for index, row in enumerate(rows):
        _feedback(db, f"rating-{index}", [row["activity_id"]], 9)
    assert _read(client)["run"]["value"] == 164
    for clause in (
        "source='admin_resolve'", "completion_status='partial'", "actual_activity_ids_json='{'",
    ):
        _sql(db, f"UPDATE session_feedback SET {clause} WHERE target_key='rating-0'")
        assert _read(client)["run"]["reason"] == "one_day"
        _sql(db, """UPDATE session_feedback SET source='user_web', completion_status='completed',
                  actual_activity_ids_json=json_array(?) WHERE target_key='rating-0'""",
             (rows[0]["activity_id"],))
    _feedback(db, "conflict", [rows[0]["activity_id"]], 5)
    assert _read(client)["run"]["reason"] == "one_day"


@pytest.mark.parametrize("sport", EXPECTED)
def test_high_hr_on_easy_days_and_an_isolated_peak_do_not_recommend_a_threshold(api, sport):
    client, db = api
    db.save_athlete_profile(profile())
    rows = efforts(athlete_local_date())
    db.save_activities([{
        **row, "avg_hr": 179, "max_hr": 195 if index % 2 else 215,
        "avg_power": 120, "distance_km": row["distance_km"] * .6,
    } for index, row in enumerate(rows)])
    slot = _read(client)[sport]
    assert slot["activity_count"] == 2 and slot["reason"] == "no_intensity"
    assert slot["value"] is slot["quality"] is slot["token"] is None
    assert not _events(db, sport)
