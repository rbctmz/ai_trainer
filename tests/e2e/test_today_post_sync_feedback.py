"""A freshly synced activity can be assessed on Today without navigation."""

from datetime import date, datetime, timedelta, timezone
import os
from pathlib import Path

from playwright.sync_api import expect
import pytest

from data.database import Database
from models.planning_checkpoints import build_planning_checkpoint
from tests.planning_fixtures import seed_checkpoint
from tests.smoke.test_api_today import _goal_plan

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize(("width", "theme", "terminal", "fail_first"), [
    (390, "dark", "succeeded", False),
    (1280, "light", "partial", True),
])
def test_today_shows_synced_activity_and_saves_assessment(web_stack, width, theme, terminal, fail_first):
    context = web_stack.page.context.browser.new_context(viewport={"width": width, "height": 900})
    context.add_init_script(f"localStorage.setItem('theme', '{theme}')")
    page = context.new_page()
    try:
        db = Database(str(web_stack.tmp_dir / "e2e.db"))
        db.clear_all_data()
        api = web_stack.api_base
        day = date.fromisoformat(page.request.get(f"{api}/api/planning/cycles/current").json()["athlete_day"])
        seed_checkpoint(db, build_planning_checkpoint(_goal_plan(day)))
        requests = []
        polls = 0
        start = {"job_id": "test-incremental", "source": "intervals", "sync_state": "running"}
        activity_id = f"intervals:e2e-today-{terminal}"
        status_text = "Синхронизация Intervals.icu завершена"
        if terminal == "partial":
            status_text += " частично"

        page.route("**/api/sync/providers", lambda route: route.fulfill(json={
            "recommended_source": "intervals",
            "providers": [{
                "source": "intervals", "label": "Intervals.icu", "description": "",
                "configured": True, "connection": None,
            }],
        }))

        def sync_job(route):
            nonlocal polls
            if route.request.method == "POST":
                requests.append(route.request.post_data_json)
                route.fulfill(status=202, json=start)
                return
            if fail_first and len(requests) == 1:
                route.fulfill(json={
                    **start, "sync_state": "failed",
                    "error": {"message": "Сбой синхронизации Intervals.icu"},
                })
                return
            polls += 1
            if polls == 1:
                route.fulfill(json={**start, "progress": {"percent": 100, "message": "Готово"}})
                return
            db.save_activities([{
                "activity_id": activity_id,
                "date": day.isoformat(),
                "started_at_utc": (datetime.now(timezone.utc) - timedelta(hours=2)).isoformat(),
                "sport": "cycling",
                "duration_minutes": 56,
                "tss": 58,
                "source": "intervals",
            }])
            route.fulfill(json={
                **start, "sync_state": terminal,
                "result": {
                    "title": status_text, "summary": "",
                    "severity": "warning" if terminal == "partial" else "success",
                    "counts": {"new": 1, "updated": 0, "skipped": 0},
                },
            })

        page.route("**/api/sync", sync_job)
        page.goto(f"{web_stack.web_base}/today")
        expect(page.get_by_role("heading", name="Сегодня", exact=True)).to_be_visible()
        assert page.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark")
        result = page.get_by_role("region", name="Выполнение тренировки")
        expect(result).to_contain_text("Выполнение пока не найдено")
        expect(page.get_by_text("Оценить тренировку", exact=True)).to_have_count(0)
        session_id = result.get_attribute("data-session-result")
        assert session_id and requests == []
        navigations = []
        save_requests = []

        def track_navigation(frame):
            if frame == page.main_frame:
                navigations.append(frame.url)

        def track_save(request):
            if request.method == "POST" and request.url.endswith("/api/session-feedback"):
                save_requests.append(request.post_data_json)

        page.on("framenavigated", track_navigation)
        page.on("request", track_save)

        sync = page.get_by_role("button", name="Обновить данные", exact=True)
        expect(sync).to_be_enabled(timeout=5000)
        sync.press("Enter")
        if fail_first:
            expect(page.get_by_text("Сбой синхронизации Intervals.icu", exact=True)).to_be_visible()
            expect(result).to_contain_text("Выполнение пока не найдено")
            expect(result.get_by_text("Оценить тренировку", exact=True)).to_have_count(0)
            sync.press("Enter")
        expect(page.get_by_text("Завершаем синхронизацию…", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Синхронизация…", exact=True)).to_be_disabled()
        expect(page.get_by_text(status_text, exact=False)).to_be_visible()
        expect(result.get_by_text("✓ Выполнено", exact=True)).to_be_visible()
        expect(result.get_by_text("56 мин", exact=True)).to_be_visible()
        assert result.get_attribute("data-session-result") == session_id
        result.get_by_text("Оценить тренировку", exact=True).press("Enter")
        result.get_by_role("group", name="Насколько тяжёлой ощущалась вся сессия?").get_by_role(
            "button", name="6", exact=True,
        ).click()
        result.get_by_role("group", name="Удалось реализовать задуманное качество?").get_by_role(
            "button", name="4", exact=True,
        ).click()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        evidence = os.environ.get("AI_TRAINER_TODAY_POST_SYNC_EVIDENCE")
        if evidence:
            evidence_dir = Path(evidence)
            evidence_dir.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=evidence_dir / f"today-sync-{width}-{theme}.png", full_page=True)
        result.get_by_role("button", name="Сохранить факт", exact=True).click()
        expect(page.get_by_text("Фидбек сохранён · версия 1", exact=True)).to_be_visible()
        expect(result.get_by_text("Оценка сохранена · посмотреть", exact=True)).to_be_visible()
        expect(result.get_by_text("RPE 6/10 · качество 4/5", exact=False)).to_be_visible()
        history = page.request.get(f"{api}/api/session-feedback/{session_id}/history")
        assert history.ok, history.text()
        (saved,) = history.json()["history"]
        assert saved["session_id"] == session_id
        assert saved["actual_activity_ids"] == [activity_id]
        assert saved["session_rpe_1_10"] == 6 and saved["quality_rating_1_5"] == 4
        assert requests == [{"source": "intervals"}] * (2 if fail_first else 1)
        assert [payload["session_id"] for payload in save_requests] == [session_id]
        assert navigations == []
    finally:
        context.close()


def test_today_hides_personal_sync_in_demo(web_stack):
    page = web_stack.page
    page.goto(f"{web_stack.web_base}/today")
    expect(page.get_by_role("heading", name="Сегодня", exact=True)).to_be_visible()
    expect(page.get_by_role("button", name="Обновить данные", exact=True)).to_have_count(0)
