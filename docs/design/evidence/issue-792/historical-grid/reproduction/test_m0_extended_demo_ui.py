"""M0 audit capture for populated plan, decisions, recovery and Coach."""
from datetime import timedelta
import json
import os
from pathlib import Path

from playwright.sync_api import expect
import pytest

from data.database import Database
from models.chat_manager import ChatManager
from models.planning_checkpoints import build_planning_checkpoint
from tests.athlete_clock import athlete_today
from tests.planning_fixtures import seed_checkpoint
from tests.smoke._planning_cycle_regressions import plan

pytestmark = pytest.mark.e2e


@pytest.fixture(scope="module")
def demo_evidence(web_stack):
    db = Database(str(web_stack.tmp_dir / "demo.db"))
    today = athlete_today()
    seed_checkpoint(db, build_planning_checkpoint(plan(today, days=7)))
    db.save_coach_decision("Monitor", "Синтетическое решение для проверки журнала.",
                           date=f"{today - timedelta(days=1)}T09:00:00")
    for index in range(10):
        date = today - timedelta(days=20 - index)
        db.save_recovery_episode({
            "fingerprint": f"audit-episode-{index}", "target_key": f"session:audit-{index}",
            "session_id": f"audit-{index}", "session_date": date.isoformat(),
            "iso_week": date.strftime("%G-W%V"), "capture_mode": "prospective",
            "status": "eligible", "rule_version": "recovery_response_v1",
            "stimulus_family": "endurance", "sport": "bike", "actual_tss": 60,
            "load_bucket": "moderate", "adherence": "exact", "exclusion_reasons": [],
            "planned": {}, "actual": {}, "feedback": {},
            "outcome": {"readiness_deltas": {"d1": -5, "d2": -2, "d3": 1}},
            "confounders": {},
        })
    chats = ChatManager(str(web_stack.tmp_dir / "chats"))
    chat_id = chats.create_new_chat("Демонстрационный диалог")
    assert chats.add_message(chat_id, "user", "Что видно в синтетическом плане?")
    assert chats.add_message(chat_id, "assistant", "Сохранённый демонстрационный ответ.")
    return chat_id


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_populated_read_surfaces(web_stack, demo_evidence, width, theme):
    target = Path(os.environ["AI_TRAINER_M0_EXTENDED_EVIDENCE"])
    target.mkdir(parents=True, exist_ok=True)
    page = web_stack.page
    base = web_stack.web_base
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{base}/planning", wait_until="domcontentloaded")
    page.evaluate("(theme) => localStorage.setItem('theme', theme)", theme)
    page.reload(wait_until="domcontentloaded")

    def capture(screen):
        expect(page.locator("html")).to_have_class("dark" if theme == "dark" else "")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=target / f"{screen}--demo--{width}--{theme}.png",
                        full_page=True, animations="disabled")

    page.get_by_role("button", name="Экспорт", exact=True).click(timeout=30000)
    calendar = page.get_by_role("link", name="Весь план в календарь (ICS)", exact=False)
    expect(calendar).to_have_attribute("href", "/api/planning/export/ics?demo=1")
    expect(page.get_by_text("Доставить через Intervals.icu", exact=True)).to_be_visible()
    capture("planning-export")

    page.goto(f"{base}/decisions", wait_until="domcontentloaded")
    expect(page.get_by_text("Синтетическое решение для проверки журнала.", exact=True)).to_be_visible(
        timeout=30000
    )
    capture("decisions")

    page.goto(f"{base}/recovery", wait_until="domcontentloaded")
    expect(page.get_by_role("heading", name="Сопоставимые когорты")).to_be_visible(timeout=30000)
    expect(page.get_by_role("heading", name="endurance · bike · moderate · exact")).to_be_visible()
    expect(page.get_by_text("D+1", exact=True)).to_be_visible()
    page.get_by_text("Исключения и научные ограничения", exact=True).press("Enter")
    expect(page.get_by_text("Правила:", exact=False)).to_be_visible()
    capture("recovery")

    post_requests = []
    message = "Синтетический тестовый вопрос."

    def mock_stream(route):
        assert route.request.method == "POST"
        post_requests.append(route.request.post_data_json)
        chunks = [
            {"type": "meta", "chat_id": demo_evidence},
            {"type": "token", "content": "Синтетический потоковый "},
            {"type": "token", "content": "ответ."},
            {"type": "done"},
        ]
        body = "".join("data: " + json.dumps(chunk) + "\n\n" for chunk in chunks)
        route.fulfill(status=200, content_type="text/event-stream", body=body)

    page.route("**/api/coach/chat?*", mock_stream)
    try:
        page.goto(f"{base}/coach?chat={demo_evidence}", wait_until="domcontentloaded")
        expect(page.get_by_text("Сохранённый демонстрационный ответ.", exact=True).first).to_be_visible(
            timeout=30000
        )
        prompt = page.get_by_placeholder("Спросите тренера…", exact=False)
        prompt.fill(message)
        prompt.press("Enter")
        expect(page.get_by_text("Синтетический потоковый ответ.", exact=True)).to_be_visible()
        assert post_requests == [{"message": message, "chat_id": demo_evidence}]
        capture("coach")
    finally:
        page.unroute("**/api/coach/chat?*", mock_stream)
