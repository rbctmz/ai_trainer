"""A locally confirmed authored workout opens its recorded activity from Weeks."""

from datetime import date
import os
from pathlib import Path
from uuid import UUID, uuid4

from playwright.sync_api import expect
import pytest

from data.database import Database
from data.swim_program_store import confirm_preview, create_preview
from models.activity_intervals import normalize_intervals_payload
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
        "distance": 2150, "moving_time": 3526, "average_heartrate": 130,
        "icu_training_load": 58.1, "paired_event_id": receipt["provider_event_id"],
    }, "intervals")
    activity_id = ingest_provider_activity(db, candidate, primary_source="intervals")["canonical_activity_id"]
    db.save_activity_intervals(activity_id, normalize_intervals_payload({
        "paired_event_id": receipt["provider_event_id"],
        "icu_intervals": [{"distance": 500, "moving_time": 615, "elapsed_time": 655}],
    }))
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{web_stack.web_base}/planning")
    page.evaluate("""theme => {
        localStorage.setItem('theme', theme);
        document.documentElement.classList.toggle('dark', theme === 'dark');
    }""", theme)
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
    expect(link).to_have_attribute("href", f"/activities/{activity_id}?day={today.isoformat()}")
    link.focus()
    page.keyboard.press("Enter")
    expect(page).to_have_url(f"{web_stack.web_base}/activities/{activity_id}?day={today.isoformat()}")
    assert page.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark")
    report = page.get_by_role("article", name="Неделя 10 — ДЗ 3")
    expect(report).to_contain_text("58,1 TSS")
    series = report.get_by_role("region", name="Серии по заданию тренера")
    expect(series).to_be_visible()
    if evidence_dir:
        page.screenshot(path=target / f"activity-detail-{theme}-{width}.png", full_page=True)
    series.get_by_text("Темп, отрезки и отдых", exact=True).click()
    expect(series.get_by_text("10:15", exact=True)).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    page.get_by_role("link", name="К неделям плана").click()
    expect(page.get_by_role("button", name="Недели", exact=True)).to_have_attribute("aria-current", "page")
    expect(day).to_be_focused()
    expect(day).to_be_in_viewport()

    link.click()
    expect(report).to_be_visible()
    page.go_back()
    expect(day).to_be_focused()
    expect(day).to_be_in_viewport()

    page.goto(f"{web_stack.web_base}/today")
    trainer = page.get_by_role("list", name="Тренировки тренера на сегодня")
    expect(trainer.get_by_text("Выполнено", exact=True)).to_be_visible()
    expect(trainer).to_contain_text("70,8 мин")
    expect(trainer).to_contain_text("58,1 TSS")
    expect(trainer.get_by_role("link", name="Неделя 10 — ДЗ 3")).to_have_attribute(
        "href", f"/coach/swim?program={saved['program_id']}&revision=1&workout=one"
    )
    expect(trainer.get_by_text("Оценить тренировку")).to_have_count(0)
    if folder := os.getenv("TODAY_UI_SCREENSHOTS"):
        trainer.screenshot(path=Path(folder) / f"swim-{width}.png")
    trainer.get_by_role("link", name="Открыть активность").click()
    expect(series).to_be_visible()
    page.get_by_role("link", name="К сегодняшним тренировкам").click()
    trainer.get_by_role("link", name="Неделя 10 — ДЗ 3").click()
    workout = page.get_by_role("article", name="Неделя 10 — ДЗ 3")
    expect(workout).to_be_focused()
    expect(workout).to_be_in_viewport()
