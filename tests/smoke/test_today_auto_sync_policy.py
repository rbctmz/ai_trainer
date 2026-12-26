"""Server-owned Today auto admission: real scratch DB, stubbed provider runner."""
from datetime import datetime, timedelta, timezone
from threading import Event
import time

import pytest
from fastapi.testclient import TestClient

from api.main import app
from api.routers import system
from api.sync_jobs import sync_job_manager, SyncJobManager
from config.settings import Settings
from data.database import Database

pytestmark = pytest.mark.smoke


@pytest.fixture
def harness(tmp_path, monkeypatch):
    db = Database(str(tmp_path / "auto.db"))
    sync_job_manager.reset_for_tests()
    monkeypatch.setattr(system, "real_database", lambda: db)
    from api.deps import get_database
    app.dependency_overrides[get_database] = lambda: db
    monkeypatch.setattr(Settings, "ACCEPTANCE_MODE", False)
    monkeypatch.setattr(Settings, "ATHLETE_TIMEZONE", "UTC")
    monkeypatch.setattr(system.sync_provider_service, "connection_overview", lambda: {
        "recommended_source": "intervals", "providers": [{"source": "intervals", "configured": True}],
    })
    calls = []
    release = Event()
    release.set()
    outcome = {"sync_state": "succeeded", "title": "No changes"}

    def builder(source, days, _db, **kwargs):
        def runner(_progress, *, capture_run_id):
            calls.append((source, days))
            assert release.wait(5)
            if outcome["sync_state"] == "failed":
                raise RuntimeError("429 synthetic")
            if outcome["sync_state"] == "succeeded":
                for domain in ("activities", "wellness"):
                    db.set_sync_cursor(source, domain, now.astimezone().date())
            return dict(outcome)
        return runner
    monkeypatch.setattr(system, "_build_run_sync", builder)
    from api import today_sync_policy
    now = datetime.now(timezone.utc).replace(hour=12, minute=0, second=0, microsecond=0)
    monkeypatch.setattr(today_sync_policy, "utc_now", lambda: now)
    for domain in ("activities", "wellness"):
        db.set_sync_cursor("intervals", domain, (now.astimezone().date() - timedelta(days=1)))
    yield db, TestClient(app), calls, release, outcome
    release.set()
    for _ in range(250):
        if sync_job_manager.status(db=db)["sync_state"] != "running":
            break
        time.sleep(.02)
    app.dependency_overrides.pop(get_database, None)
    sync_job_manager.reset_for_tests()


def policy(client):
    response = client.get("/api/sync/today")
    assert response.status_code == 200
    return response.json()["today_sync"]


def auto(client, **extra):
    return client.post("/api/sync", json={"trigger": "today_open", **extra})


def done(client, state="succeeded"):
    for _ in range(250):
        job = client.get("/api/sync").json()
        if job["sync_state"] == state:
            return job
        time.sleep(.02)
    raise AssertionError(job)


def test_due_one_incremental_job_then_recent_across_restart(harness):
    db, client, calls, release, _ = harness
    assert policy(client)["decision"] == "due"
    release.clear()
    first = auto(client, source="garmin").json()
    assert first["source"] == "intervals" and first["days"] is None
    assert first["today_sync"]["decision"] == "running"
    second = auto(client).json()
    assert second["job_id"] == first["job_id"] and second["reused"]
    release.set()
    done(client)
    assert calls == [("intervals", None)]
    sync_job_manager.reset_for_tests()
    assert policy(client)["decision"] == "recent"
    assert policy(client)["last_success_at"]
    assert auto(client).json()["today_sync"]["decision"] == "recent"
    assert calls == [("intervals", None)]


@pytest.mark.parametrize("state", ["partial", "failed"])
def test_failure_backoff_manual_retry_and_no_auto_retry(harness, state):
    _, client, calls, _, outcome = harness
    outcome["sync_state"] = state
    auto(client)
    done(client, state)
    sync_job_manager.reset_for_tests()
    assert policy(client)["decision"] == "backoff"
    assert auto(client).json()["today_sync"]["decision"] == "backoff"
    assert len(calls) == 1
    outcome["sync_state"] = "succeeded"
    client.post("/api/sync", json={"source": "intervals"})
    done(client)
    assert len(calls) == 2
    assert policy(client)["last_success_at"]


def test_demo_offline_optout_unconfigured_and_full_override(harness, monkeypatch):
    _, client, calls, _, _ = harness
    assert client.post("/api/sync?demo=1", json={"trigger": "today_open"}).json()["today_sync"]["decision"] == "disabled"
    assert auto(client, days=30).status_code == 422
    assert client.put("/api/sync/today", json={"enabled": False}).json()["today_sync"]["decision"] == "disabled"
    assert auto(client).json()["today_sync"]["decision"] == "disabled"
    assert client.put("/api/sync/today", json={"enabled": True}).json()["today_sync"]["decision"] == "due"
    monkeypatch.setattr(Settings, "ACCEPTANCE_MODE", True)
    assert auto(client).json()["today_sync"]["decision"] == "disabled"
    monkeypatch.setattr(Settings, "ACCEPTANCE_MODE", False)
    monkeypatch.setattr(system.sync_provider_service, "connection_overview", lambda: {
        "recommended_source": "garmin", "providers": [{"source": "garmin", "configured": False}],
    })
    assert auto(client).json()["today_sync"]["decision"] == "unconfigured"
    assert calls == []


def test_missing_or_long_cursor_is_manual_only(harness):
    db, client, calls, _, _ = harness
    from api.today_sync_policy import utc_now
    db.clear_all_data()
    db.set_sync_cursor("intervals", "activities", utc_now().astimezone().date() - timedelta(days=1))
    assert policy(client)["decision"] == "manual_required"
    db.set_sync_cursor("intervals", "wellness", utc_now().astimezone().date() - timedelta(days=20))
    assert auto(client).json()["today_sync"]["decision"] == "manual_required"
    assert calls == []


def test_recorded_running_receipt_is_cooled_down_after_restart(harness):
    from api.today_sync_policy import record_started, utc_now
    db, client, calls, _, _ = harness
    record_started(db, "intervals", utc_now())
    assert SyncJobManager().today_status(db=db, source="intervals", configured=True)["today_sync"]["decision"] == "backoff"
    assert auto(client).json()["today_sync"]["decision"] == "backoff"
    assert calls == []


def test_exact_cooldown_boundaries_and_new_athlete_day(tmp_path, monkeypatch):
    from api import today_sync_policy as policy_mod
    db = Database(str(tmp_path / "clock.db"))
    monkeypatch.setattr(Settings, "ACCEPTANCE_MODE", False)
    monkeypatch.setattr(Settings, "ATHLETE_TIMEZONE", "UTC")
    now = datetime(2026, 12, 23, 12, tzinfo=timezone.utc)
    for domain in ("activities", "wellness"):
        db.set_sync_cursor("intervals", domain, now.astimezone().date())
    db.set_sync_cursor("garmin", "activities", now.astimezone().date())
    policy_mod.record_started(db, "intervals", now - timedelta(minutes=3))
    policy_mod.record_finished(db, "intervals", now - timedelta(minutes=3), now, "succeeded")

    def decision(at, source="intervals"):
        return policy_mod.evaluate(db, source, configured=True, now=at)["decision"]

    assert decision(now + timedelta(minutes=29, seconds=59)) == "recent"
    assert decision(now + timedelta(minutes=30)) == "due"
    assert decision(now, "garmin") == "due"  # Different source has no receipt.
    fail_at = now + timedelta(hours=1)
    policy_mod.record_started(db, "intervals", fail_at)
    policy_mod.record_finished(db, "intervals", fail_at, fail_at, "partial")
    assert decision(fail_at + timedelta(hours=1, minutes=59)) == "backoff"
    assert decision(fail_at + timedelta(hours=2)) == "due"
    assert policy_mod.evaluate(db, "intervals", configured=True, now=fail_at)["last_success_at"] == now.isoformat()
    midnight = now.replace(hour=23, minute=55)
    policy_mod.record_started(db, "intervals", midnight)
    policy_mod.record_finished(db, "intervals", midnight, midnight, "succeeded")
    assert decision(midnight + timedelta(minutes=10)) == "cooldown"  # No claim of today's check.
    assert decision(midnight + timedelta(minutes=30)) == "due"
    db.clear_all_data()
    assert db.get_user_setting(policy_mod.RECEIPT_PREFIX + "intervals") is None
    assert decision(midnight + timedelta(minutes=30)) == "manual_required"


def test_invalid_receipt_or_future_cursor_fail_closed(harness):
    from api.today_sync_policy import RECEIPT_PREFIX, utc_now
    db, client, calls, _, _ = harness
    db.set_user_setting(RECEIPT_PREFIX + "intervals", "broken")
    assert auto(client).json()["today_sync"]["decision"] == "unavailable"
    assert calls == []
    # Explicit manual retry repairs the metadata without changing normal sync mechanics.
    client.post("/api/sync", json={"source": "intervals"})
    done(client)
    assert policy(client)["decision"] == "recent"
    db.set_sync_cursor("intervals", "wellness", utc_now().astimezone().date() + timedelta(days=1))
    assert auto(client).json()["today_sync"]["decision"] == "manual_required"
    assert len(calls) == 1


def test_concurrent_auto_requests_and_other_source_manual_reuse_the_same_job(harness):
    from concurrent.futures import ThreadPoolExecutor
    _, client, calls, release, _ = harness
    release.clear()
    with ThreadPoolExecutor(max_workers=4) as executor:
        jobs = list(executor.map(lambda _: auto(client).json(), range(4)))
    assert len({job["job_id"] for job in jobs}) == 1
    assert sum(not job["reused"] for job in jobs) == 1
    manual = client.post("/api/sync", json={"source": "garmin", "days": 30}).json()
    assert manual["job_id"] == jobs[0]["job_id"] and manual["source"] == "intervals"
    release.set()
    done(client)
    assert calls == [("intervals", None)]


def test_actual_cursor_readers_cannot_fallback_to_bootstrap_or_full_reload(tmp_path):
    from services.sync import resolve_sync_window
    from services.sync_cursor import run_windowed_sync
    from services.wellness_ingest import sync_intervals_wellness
    db = Database(str(tmp_path / "windows.db"))
    now = datetime(2026, 12, 23, 12)
    assert resolve_sync_window(db, now=now).mode == "full"
    with pytest.raises(ValueError):
        resolve_sync_window(db, now=now, max_cursor_age_days=7)
    with pytest.raises(ValueError):
        run_windowed_sync(db, "intervals", "activities", now=now, max_cursor_age_days=7,
                          fetch_chunk=lambda *_: pytest.fail("must not fetch bootstrap"))
    class NoProvider:
        def list_wellness(self, *_):
            pytest.fail("must not fetch bootstrap")
    with pytest.raises(ValueError):
        sync_intervals_wellness(db, NoProvider(), now=now, max_cursor_age_days=7)
    db.set_sync_cursor("garmin", "activities", now.date() - timedelta(days=7))
    assert resolve_sync_window(db, now=now, max_cursor_age_days=7).days == 8  # Includes overlap.
    with pytest.raises(ValueError):
        resolve_sync_window(db, now=now, days=30, max_cursor_age_days=7)
    with pytest.raises(ValueError):
        run_windowed_sync(db, "intervals", "activities", now=now, window_days=30, max_cursor_age_days=7,
                          fetch_chunk=lambda *_: pytest.fail("must not fetch historical window"))


def test_auto_garmin_refuses_mfa_prompt(monkeypatch):
    from data import garmin_client
    captured = []
    class FakeGarmin:
        def __init__(self, _email, _password, *, prompt_mfa):
            captured.append(prompt_mfa)
        def login(self):
            captured[0]()
    monkeypatch.setattr(garmin_client, "Garmin", FakeGarmin)
    client = garmin_client.GarminClient()
    assert client.authenticate("test@example.invalid", "test", noninteractive=True) is False
    assert len(captured) == 1 and not client.is_authenticated
