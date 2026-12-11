"""Audit the Today-to-Planning path against one owned temporary SQLite DB."""
from datetime import timedelta
import json
import os
from pathlib import Path
from time import monotonic
from urllib.parse import parse_qs, urlsplit

from playwright.sync_api import TimeoutError as PlaywrightTimeoutError, expect
import pytest

from data.database import Database
from models.planning_checkpoints import build_planning_checkpoint
from tests.athlete_clock import athlete_today
from tests.planning_fixtures import seed_checkpoint
from tests.smoke._planning_cycle_regressions import plan

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("width,theme", [(390, "light"), (390, "dark"), (1280, "light"), (1280, "dark")])
def test_ambiguous_today_plan_and_back(web_stack, width, theme):
    target = Path(os.environ["AI_TRAINER_M0_MATCH_EVIDENCE"])
    target.mkdir(parents=True, exist_ok=True)
    profile = f"{width}--{theme}"
    fast_return = os.environ.get("AI_TRAINER_M0_FAST_RETURN") == "1"
    db = Database(str(web_stack.tmp_dir / "demo.db"))
    db.clear_all_data()
    today = athlete_today()
    checkpoint = seed_checkpoint(db, build_planning_checkpoint(plan(today - timedelta(days=2))))
    db.save_activities([
        {"activity_id": activity_id, "date": today.isoformat(), "sport": "running",
         "duration_minutes": minutes, "tss": tss, "distance_km": distance}
        for activity_id, minutes, tss, distance in (
            ("audit-activity-one", 30, 20, 4), ("audit-activity-two", 25, 16, 3),
        )
    ])
    page = web_stack.page
    page.set_viewport_size({"width": width, "height": 900})
    if fast_return:
        page.goto(f"{web_stack.web_base}/planning", wait_until="networkidle")
    page.goto(f"{web_stack.web_base}/today", wait_until="domcontentloaded")
    page.evaluate("(theme) => localStorage.setItem('theme', theme)", theme)
    page.reload(wait_until="domcontentloaded")
    api_base = web_stack.api_base
    response = page.request.get(f"{api_base}/api/planning/reconciliation?demo=1&include_provider=false")
    assert response.ok, response.text()
    today_row = next(row for row in response.json()["rows"] if row["date"] == today.isoformat())
    session_id = today_row["session_id"]
    assert today_row["match_status"] == "ambiguous"
    assert {item["activity_id"] for item in today_row["candidate_activities"]} == {
        "audit-activity-one", "audit-activity-two"
    }

    writes = []
    browser_projection_reads = []


    def capture_request(request):
        path = urlsplit(request.url).path
        if request.method == "POST" and path == "/api/planning/reconciliation/matches":
            writes.append(request.post_data_json)
        if request.method == "GET" and path == f"/api/planning/session-projection/{session_id}":
            browser_projection_reads.append(monotonic())

    def capture(screen):
        expect(page.locator("html")).to_have_class("dark" if theme == "dark" else "")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=target / f"{screen}--{profile}.png", full_page=True, animations="disabled")

    page.on("request", capture_request)
    try:
        match_link = page.get_by_role("link", name="Уточнить в плане", exact=True)
        expect(match_link).to_be_visible(timeout=30000)
        assert parse_qs(urlsplit(match_link.get_attribute("href")).query) == {"session_id": [session_id]}
        result = page.get_by_role("region", name="Выполнение тренировки")
        expect(result.get_by_text("Нужно уточнить выполнение", exact=True)).to_be_visible()
        if not fast_return:
            capture("today-ambiguous")
        match_link.press("Enter")

        page.wait_for_url("**/planning?session_id=*")
        assert parse_qs(urlsplit(page.url).query) == {"session_id": [session_id]}
        current = page.get_by_role("row").and_(page.locator('[aria-current="true"]'))
        expect(current).to_have_count(1, timeout=30000)
        candidates = current.get_by_role("checkbox")
        expect(candidates).to_have_count(2)
        assert not any(check.is_checked() for check in candidates.all())
        confirm = current.get_by_role("button", name="Подтвердить", exact=True)
        expect(confirm).to_be_disabled()
        assert writes == []
        page.evaluate("() => new Promise(resolve => requestAnimationFrame(() => requestAnimationFrame(resolve)))")
        focus_reached_row = current.evaluate("(row) => row.contains(document.activeElement)")
        focus_tag = page.evaluate("document.activeElement.tagName")
        expect(current).to_be_in_viewport(timeout=30000)
        if not fast_return:
            capture("planning-ambiguous")
        disabled_confirm_can_focus = confirm.evaluate(
            "(button) => { button.focus(); return document.activeElement === button; }"
        )
        row_can_focus = current.evaluate("(row) => { row.focus(); return document.activeElement === row; }")
        assert not disabled_confirm_can_focus
        assert row_can_focus

        candidate = current.get_by_role("checkbox", name="audit-activity-one", exact=False)
        candidate.check()
        expect(confirm).to_be_enabled()
        assert writes == []
        with page.expect_response("**/api/planning/reconciliation/matches?*") as received:
            confirm.click()
        assert received.value.ok, received.value.text()
        assert len(writes) == 1
        assert writes[0]["session_id"] == session_id
        assert writes[0]["activity_ids"] == ["audit-activity-one"]
        assert writes[0]["action"] == "confirm"
        assert writes[0]["base_checkpoint_id"] == checkpoint["id"]
        expect(current.get_by_text("Сопоставлено", exact=True)).to_be_visible()
        assert db.get_current_planning_checkpoint()["id"] == checkpoint["id"]
        stored = db.get_latest_plan_actual_match_for_session(session_id)
        assert stored is not None
        if not fast_return:
            capture("planning-confirmed")

        before_return_reads = len(browser_projection_reads)
        elapsed_before_return_s = monotonic() - browser_projection_reads[-1]
        page.locator("nav").first.get_by_role("link", name="Сегодня", exact=True).click()
        page.wait_for_url("**/today")
        complete = result.get_by_text("✓ Выполнено", exact=True)
        uncertain = result.get_by_text("Нужно уточнить выполнение", exact=True)
        try:
            complete.wait_for(state="visible", timeout=3500)
            completion_visible_on_return = True
        except PlaywrightTimeoutError:
            expect(uncertain).to_be_visible()
            completion_visible_on_return = False
            capture("today-stale-on-return")

        browser_reads_on_return = len(browser_projection_reads) - before_return_reads
        canonical = page.request.get(f"{api_base}/api/planning/session-projection/{session_id}?demo=1")
        assert canonical.ok, canonical.text()
        fact = canonical.json()
        assert fact["fact"]["completion_status"] == "complete"
        assert fact["projection_status"] == "matched"
        if not completion_visible_on_return:
            page.reload(wait_until="domcontentloaded")
            expect(complete).to_be_visible(timeout=30000)
        capture("today-confirmed")
    finally:
        page.remove_listener("request", capture_request)

    summary = {
        "width": width, "theme": theme, "candidates": 2, "preselected_candidates": 0,
        "initial_target_focus_within_row": focus_reached_row, "initial_focus_tag": focus_tag,
        "disabled_confirm_can_focus": disabled_confirm_can_focus, "row_can_focus": row_can_focus,
        "explicit_confirm_requests": len(writes), "same_plan_checkpoint": True,
        "completion_visible_on_return": completion_visible_on_return,
        "browser_projection_reads_on_return": browser_reads_on_return,
        "seconds_from_projection_request_to_return_action": round(elapsed_before_return_s, 3),
        "server_completion_after_confirm": "complete",
        "completion_visible_after_reload": True if not completion_visible_on_return else None,
    }
    (target / f"ambiguous-journey--{profile}.json").write_text(json.dumps(summary, indent=2) + "\n")
