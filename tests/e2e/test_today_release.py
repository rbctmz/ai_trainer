"""One daily view on isolated browser fixtures for #792."""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.fixture
def today(web_stack):
    page = web_stack.page
    payload = json.loads((Path(__file__).parent / "fixtures/today_preview/ordinary.json").read_text())
    page.route("**/api/today?demo=1", lambda route: route.fulfill(json=payload))
    try:
        yield page, payload, web_stack.web_base + "/today"
    finally:
        page.unroute("**/api/today?demo=1")


def capture(page, name):
    if folder := os.getenv("TODAY_UI_SCREENSHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(folder) / f"{name}.png", full_page=True)


@pytest.mark.parametrize("status,score,label,width,theme", [
    ("strong", 82, "Готов к работе", 390, "dark"),
    ("limited", 50, "Ограниченная готовность", 1280, "light"),
])
def test_readiness_and_independent_sessions(today, status, score, label, width, theme):
    page, payload, url = today
    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f"localStorage.setItem('theme','{theme}')")
    payload["readiness"].update(status=status, score=score)
    story = payload["decision_story"]
    story["evidence"][1].update(status=status)
    why = "Недостаточно свежих данных о восстановлении (confidence 0.20 < 0.5) — детектор молчит."
    for field in ("next_action", "interpretation", "recommendation"):
        story[field]["summary"] = why
    story["next_action"]["kind"] = "sync_or_wait"
    payload["session"].update(name="Плавание", sport_label="плавание", duration_minutes=20,
                              tss=35, sessions=[
        dict(kind="single", sport_label="плавание", name="Техника", total_tss=15),
        dict(kind="single", sport_label="бег", name="Пробежка", total_tss=20),
    ])
    page.goto(url)
    summary = page.get_by_role("region", name="Сводка на сегодня")
    expect(page.get_by_role("region", name="Состояние сегодня")).to_contain_text(label)
    summary.get_by_text("Объяснение решения").press("Enter")
    expect(summary.get_by_text(label, exact=True)).to_be_visible(timeout=2000)
    expect(summary).to_contain_text("Тренировки автоплана · 35 TSS")
    assert "20 мин" not in summary.inner_text()
    assert "confidence" not in summary.inner_text() and "детектор" not in summary.inner_text()
    assert "15 TSS" in summary.inner_text() and "20 TSS" in summary.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    capture(page, f"today-{width}-{theme}")
