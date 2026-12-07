"""Static and API gates for the explicit full-reload range in the web sync (#838).

The legacy admin let an operator force a 7/14/30/60/90-day reload. The web
control must keep incremental sync as the default and send ``days`` only when the
operator explicitly picks a full-reload window.
"""
from __future__ import annotations

from pathlib import Path

import pytest

from api.routers import system as system_mod

pytestmark = pytest.mark.smoke

ROOT = Path(__file__).resolve().parents[2]
SYNC_CONTROL = ROOT / "web" / "components" / "sync" / "SyncControl.tsx"


def _control() -> str:
    return SYNC_CONTROL.read_text(encoding="utf-8")


def test_detailed_control_offers_the_full_reload_windows() -> None:
    control = _control()

    assert "SYNC_RANGE_OPTIONS = [7, 14, 30, 60, 90] as const" in control
    assert 'aria-label="Период синхронизации"' in control
    assert "Обычная (только новое)" in control
    assert "Полная за {days} дней" in control


def test_incremental_sync_remains_the_default_payload() -> None:
    control = _control()
    sync_body = control[control.index("async function sync()") :]

    # Default: no days field at all, so the server keeps cursor-based sync.
    assert "syncDays === null" in sync_body
    assert "{ source: selectedSource }" in sync_body
    assert "{ source: selectedSource, days: syncDays }" in sync_body


def test_full_reload_is_explicitly_announced() -> None:
    control = _control()

    assert "Полная перезагрузка" in control
    assert "данные за {syncDays} дней будут запрошены заново" in control
    assert "обычная синхронизация догружает только пропущенное" in control


def test_full_reload_window_is_not_hidden_in_compact_mode() -> None:
    control = _control()

    # The compact header control stays incremental-only; the selector lives in
    # the detailed block so the dashboard header does not gain a destructive knob.
    detailed_start = control.index("if (detailed)")
    selector_index = control.index("Период синхронизации")
    compact_index = control.index('aria-label="Источник синхронизации"')

    assert detailed_start < selector_index < compact_index
    assert "Период синхронизации" not in control[compact_index:]


def test_full_reload_button_states_the_window() -> None:
    control = _control()

    assert "🔄 Перезагрузить ${syncDays} дн." in control


def test_detailed_reload_is_reachable_on_a_populated_dashboard() -> None:
    """Review P2 (#838): the detailed control must not live only in onboarding."""
    dashboard = (ROOT / "web" / "app" / "dashboard" / "page.tsx").read_text(encoding="utf-8")

    details_mount = dashboard.index("<SyncControl detailed")
    onboarding_mount = dashboard.index("function Onboarding()")
    assert details_mount < onboarding_mount
    assert "Синхронизация: подробнее и полная перезагрузка" in dashboard
    assert "data?.has_data ?" in dashboard


def test_detailed_reload_sits_right_below_the_header() -> None:
    """#842: sync is a header action, so its details must not be buried mid-page."""
    dashboard = (ROOT / "web" / "app" / "dashboard" / "page.tsx").read_text(encoding="utf-8")

    header_end = dashboard.index("</header>")
    details = dashboard.index("Синхронизация: подробнее и полная перезагрузка")
    first_card = dashboard.index("<SubjectiveWellnessCard")
    assert header_end < details < first_card


# --- API side: the existing days contract is what the web now uses ------------


def test_sync_request_carries_days_to_the_runner(tmp_path, monkeypatch):
    """Characterization: ``days`` reaches the provider runner unchanged."""
    import threading

    from api.sync_jobs import sync_job_manager
    from data.database import Database
    from services import sync as sync_service

    sync_job_manager.reset_for_tests()
    db = Database(str(tmp_path / "sync-range.db"))
    release = threading.Event()
    calls: list[int | None] = []

    def fake_sync(_state, days=None, on_progress=None, capture_run_id=None):
        calls.append(days)
        release.wait(timeout=5)
        return sync_service.GarminSyncResult(
            activity_result={"new": 0, "updated": 0, "skipped": 0},
            hrv_result={"new": 0, "updated": 0},
            sleep_result={"new": 0, "updated": 0},
            health_result={"new": 0, "updated": 0},
            training_status_result={"new": 0, "updated": 0},
            warnings=[],
            mode="full",
            days=days or 1,
        )

    monkeypatch.setattr(system_mod.Settings, "GARMIN_EMAIL", "user@example.com", raising=False)
    monkeypatch.setattr(system_mod.Settings, "GARMIN_PASSWORD", "secret", raising=False)
    monkeypatch.setattr(system_mod, "real_database", lambda: db)
    monkeypatch.setattr(system_mod.garmin_service, "authenticate", lambda *_args, **_kwargs: True)
    monkeypatch.setattr(system_mod.sync_service, "sync_garmin_data", fake_sync)

    started = system_mod.sync(system_mod.SyncRequest(source="garmin", days=60))
    assert started["sync_state"] == "running"

    release.set()
    for _ in range(200):
        status = system_mod.sync_status(db=db)
        if status.get("sync_state") in {"succeeded", "partial", "failed"}:
            break
        import time

        time.sleep(0.02)

    sync_job_manager.reset_for_tests()
    assert calls == [60]
