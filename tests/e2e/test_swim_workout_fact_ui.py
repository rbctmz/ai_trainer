"""A locally confirmed authored workout opens its recorded activity from Weeks."""

from datetime import date, timedelta
import os
from pathlib import Path
from uuid import UUID, uuid4

from playwright.sync_api import expect
import pytest

from data.database import Database
from data.swim_program_store import confirm_preview, create_preview
from models.planning_checkpoints import build_planning_checkpoint
from models.swim_calendar import SwimCalendarRequest
from services.activity_ingest import ingest_provider_activity, normalize_provider_activity
from services.swim_calendar import confirm_calendar, preview_calendar
from services.swim_delivery import confirm_swim_delivery, preview_swim_delivery
from tests.planning_fixtures import seed_checkpoint
from tests.smoke._planning_cycle_regressions import plan
from tests.smoke._swim_program_fixtures import example_program
from tests.swim_delivery_fixtures import IntervalsSandbox

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize(("width", "theme"), [(390, "dark"), (1280, "light")])
def test_completed_assignment_links_to_its_activity(web_stack, width, theme):
    page = web_stack.page
    db = Database(str(web_stack.tmp_dir / "demo.db"))
    db.clear_all_data()
    response = page.request.get(f"{web_stack.api_base}/api/planning/cycles/current?demo=1")
    today = date.fromisoformat(response.json()["athlete_day"])
    seed_checkpoint(db, build_planning_checkpoint(plan(today, days=7)))
    document = example_program()
    document["workouts"][0]["title"] = "Неделя 10 — ДЗ 3"
    saved = confirm_preview(db, create_preview(db, document, base_revision=0)["preview_id"])
    change = preview_calendar(db, SwimCalendarRequest.model_validate({
        "request_id": str(uuid4()), "expected_checkpoint_id": db.get_current_planning_checkpoint()["id"],
        "operation": {"kind": "place", "program_id": saved["program_id"],
                      "program_revision": 1, "dates": {"one": today.isoformat()}},
    }))
    calendar = confirm_calendar(db, change["preview_id"])
    assignment_id = UUID(change["changes"][0]["after"]["assignment_id"])
    preview = preview_swim_delivery(db, uuid4(), assignment_id, calendar["checkpoint_id"])
    receipt = confirm_swim_delivery(db, preview["preview_id"], client=IntervalsSandbox())
    candidate = normalize_provider_activity({
        "id": "test-authored-swim", "type": "Swim", "name": "Неделя 10 — ДЗ 3",
        "start_date_local": f"{today.isoformat()}T10:00:00", "elapsed_time": 4248,
        "icu_training_load": 58.1, "paired_event_id": receipt["provider_event_id"],
    }, "intervals")
    activity_id = ingest_provider_activity(db, candidate, primary_source="intervals")["canonical_activity_id"]
    db.save_activities([{
        "activity_id": "older-than-list", "date": (today - timedelta(days=40)).isoformat(),
        "sport": "lap_swimming", "duration_minutes": 40, "tss": 31,
    }])

    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f"localStorage.setItem('theme', '{theme}')")
    page.goto(f"{web_stack.web_base}/planning")
    page.get_by_role("button", name="Недели", exact=True).click()
    day = page.locator("article").filter(has_text="Неделя 10 — ДЗ 3")
    expect(day.get_by_text("Выполнено", exact=True)).to_be_visible()
    expect(day.get_by_text("70,8 мин", exact=True)).to_be_visible()
    expect(day.get_by_text("58,1 TSS", exact=True)).to_be_visible()
    expect(day.get_by_text("Плановый TSS неизвестен", exact=True)).to_be_visible()
    expect(day).not_to_contain_text("Вне плана")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    evidence_dir = os.environ.get("AI_TRAINER_SWIM_FACT_EVIDENCE")
    if evidence_dir:
        target = Path(evidence_dir)
        target.mkdir(parents=True, exist_ok=True)
        day.screenshot(path=target / f"week-fact-{theme}-{width}.png")

    link = day.get_by_role("link", name="Открыть активность")
    expect(link).to_have_attribute("href", f"/activities?activity_id={activity_id}")
    link.focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog", name="Карточка активности")
    expect(dialog).to_contain_text("58.1 TSS")
    expect(dialog.get_by_role("button", name="Закрыть карточку активности")).to_be_focused()
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    expect(page.get_by_role("main")).to_be_focused()

    page.goto(f"{web_stack.web_base}/activities?activity_id=older-than-list")
    expect(dialog).to_contain_text("31 TSS")
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
