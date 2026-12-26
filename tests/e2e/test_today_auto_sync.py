"""Today opens before incremental sync completes; no focus/revalidation starts."""
from datetime import date
import re
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from data.database import Database
from models.planning_checkpoints import build_planning_checkpoint
from tests.planning_fixtures import seed_checkpoint
from tests.smoke.test_api_today import _goal_plan

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("width,terminal", [(390, "succeeded"), (1280, "partial"), (390, "failed")])
def test_today_auto_opens_plan_then_checks_once(web_stack, width, terminal):
    context = web_stack.page.context.browser.new_context(viewport={"width": width, "height": 900})
    page = context.new_page()
    try:
        db = Database(str(web_stack.tmp_dir / "e2e.db"))
        db.clear_all_data()
        day = date.fromisoformat(page.request.get(f"{web_stack.api_base}/api/planning/cycles/current").json()["athlete_day"])
        seed_checkpoint(db, build_planning_checkpoint(_goal_plan(day)))
        requests = []
        polls = 0
        enabled = True
        policy_decision = "due"
        start = {"job_id": "auto-944", "source": "intervals", "sync_state": "running"}
        done = {**start, "sync_state": terminal, "result": {"title": "test", "summary": "", "severity": "success"}}

        def policy(route):
            nonlocal enabled
            if route.request.method == "PUT":
                enabled = route.request.post_data_json["enabled"]
            route.fulfill(json={"job_id": None, "source": None, "sync_state": "idle", "today_sync": {
                "decision": policy_decision if enabled else "disabled", "source": "intervals", "enabled": enabled,
                "last_success_at": f"{day}T08:15:00+03:00" if policy_decision == "recent" else None, "retry_at": None,
            }})

        def job(route):
            nonlocal polls, policy_decision
            if route.request.method == "POST":
                requests.append(route.request.post_data_json)
                route.fulfill(json={**start, "today_sync": {"decision": "running", "source": "intervals", "enabled": True,
                                                           "last_success_at": None, "retry_at": None}})
                return
            polls += 1
            if polls <= 1:
                route.fulfill(json=start)
            else:
                policy_decision = "recent" if terminal == "succeeded" else "backoff"
                route.fulfill(json=done)

        page.route(re.compile(r"/api/sync/today(?:\?.*)?$"), policy)
        page.route(re.compile(r"/api/sync/providers(?:\?.*)?$"), lambda r: r.fulfill(json={
            "recommended_source": "intervals", "providers": [{"source": "intervals", "label": "Intervals.icu", "configured": True, "description": "", "connection": None}],
        }))
        page.route(re.compile(r"/api/sync(?:\?.*)?$"), job)
        page.goto(f"{web_stack.web_base}/today")
        expect(page.get_by_role("heading", name="Сегодня", exact=True)).to_be_visible()
        expect(page.get_by_role("region", name="Выполнение тренировки")).to_be_visible()
        expect(page.get_by_text("Обновляем данные…", exact=False).first).to_be_visible(timeout=5000)
        assert requests == [{"trigger": "today_open"}]
        if evidence := os.environ.get("TODAY_AUTO_SYNC_EVIDENCE_DIR"):
            target = Path(evidence)
            target.mkdir(parents=True, exist_ok=True)
            page.screenshot(path=target / f"today-{width}-{terminal}-running.png")
        if terminal == "succeeded":
            expect(page.get_by_text("Источник проверен", exact=False).first).to_be_visible(timeout=12000)
        elif terminal == "partial":
            expect(page.get_by_text("частично", exact=False).first).to_be_visible(timeout=12000)
        else:
            expect(page.get_by_text("Не удалось обновить данные", exact=False).first).to_be_visible(timeout=12000)
        if evidence:
            page.screenshot(path=target / f"today-{width}-{terminal}-terminal.png")
        page.reload()
        expect(page.get_by_role("heading", name="Сегодня", exact=True)).to_be_visible()
        expect(page.get_by_role("button", name="Обновить данные", exact=True)).to_be_enabled()
        page.wait_for_timeout(600)
        assert requests == [{"trigger": "today_open"}]
        page.get_by_role("checkbox", name="Автообновление").uncheck()
        expect(page.get_by_role("checkbox", name="Автообновление")).not_to_be_checked()
        expect(page.get_by_role("checkbox", name="Автообновление")).to_be_enabled()
        page.reload()
        expect(page.get_by_role("checkbox", name="Автообновление")).not_to_be_checked()
        assert len(requests) == 1
    finally:
        context.close()


@pytest.mark.parametrize("mode", ["fresh", "offline", "demo", "running"])
def test_today_does_not_start_ineligible_or_already_running_job(web_stack, mode):
    context = web_stack.page.context.browser.new_context(viewport={"width": 1280, "height": 900})
    if mode == "offline":
        context.add_init_script("Object.defineProperty(navigator, 'onLine', {get: () => false});")
    if mode == "demo":
        context.add_init_script("localStorage.setItem('demo', '1');")
    page = context.new_page()
    try:
        calls = []
        snapshots = []
        def policy(route):
            snapshots.append(route.request.method)
            status = "running" if mode == "running" and len(snapshots) == 1 else "recent"
            source = "intervals" if status == "running" else None
            route.fulfill(json={"job_id": "other-tab" if source else None, "source": source,
                "sync_state": "running" if source else "idle", "today_sync": {
                    "decision": status, "enabled": True, "source": "intervals",
                    "last_success_at": None, "retry_at": None,
                }})
        def job(route):
            calls.append(route.request.method)
            route.fulfill(json={"job_id": "other-tab", "source": "intervals", "sync_state": "succeeded"})
        page.route(re.compile(r"/api/sync/today(?:\?.*)?$"), policy)
        page.route(re.compile(r"/api/sync(?:\?.*)?$"), job)
        page.goto(f"{web_stack.web_base}/today")
        expect(page.get_by_role("heading", name="Сегодня", exact=True)).to_be_visible(timeout=10000)
        if mode == "running":
            expect(page.get_by_text("Источник проверен", exact=False).first).to_be_visible(timeout=8000)
            assert calls == ["GET"]
        elif mode == "fresh":
            expect(page.get_by_text("Источник проверен недавно.", exact=True)).to_be_visible()
        elif mode == "offline":
            expect(page.get_by_text("Нет подключения. Показываем сохранённые данные.", exact=True)).to_be_visible()
        else:
            expect(page.get_by_role("button", name="Обновить данные", exact=True)).to_have_count(0)
        assert "POST" not in calls
        if mode in {"offline", "demo"}:
            assert snapshots == []
    finally:
        context.close()
