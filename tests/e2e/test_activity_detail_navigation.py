"""Activity routes preserve the source position and access to recorded details."""

from datetime import timedelta
import re

import pytest
from playwright.sync_api import expect

from data.database import Database
from tests.athlete_clock import athlete_today

pytestmark = pytest.mark.e2e


@pytest.fixture
def recorded_activities(web_stack):
    db = Database(str(web_stack.tmp_dir / "demo.db"))
    db.clear_all_data()
    today = athlete_today()
    db.save_activities([
        {
            "activity_id": f"synthetic-run-{index}",
            "date": (today - timedelta(days=index)).isoformat(),
            "sport": "running", "duration_minutes": 30, "tss": 24,
        }
        for index in range(19)
    ] + [
        {
            "activity_id": "synthetic-ride",
            "date": (today - timedelta(days=19)).isoformat(),
            "sport": "cycling", "activity_name": "Проверочный заезд",
            "duration_minutes": 75, "moving_duration_minutes": 72, "distance_km": 32, "tss": 42,
        },
        {
            "activity_id": "older-than-list",
            "date": (today - timedelta(days=40)).isoformat(),
            "sport": "swimming", "activity_name": "Заплыв месяц назад",
            "duration_minutes": 40, "tss": 31,
        },
    ])
    db.save_activity_coach_notes("synthetic-ride", "Исходная заметка", source="coach")


def test_open_from_list_and_restore_source_with_browser_back(web_stack, recorded_activities):
    page = web_stack.page
    page.set_viewport_size({"width": 390, "height": 780})
    page.goto(f"{web_stack.web_base}/activities")
    row = page.get_by_role("row").filter(has_text="42")
    row.scroll_into_view_if_needed()
    held_details = []
    details_route = "**/api/activities/synthetic-ride?*"
    page.route(details_route, lambda route: held_details.append(route))
    row.click()
    expect(page).to_have_url(re.compile(r"/activities/synthetic-ride(?:\?|$)"))
    expect(page.get_by_role("heading", name="Проверочный заезд", exact=True)).to_be_visible()
    expect(page.get_by_text("42 TSS", exact=False).first).to_be_visible()
    expect(page.get_by_text("Исходная заметка", exact=True)).to_be_visible()
    expect(page.get_by_role("status").filter(has_text="Загружаем подробности")).to_be_visible()
    assert len(held_details) == 1
    held_details[0].continue_()
    page.unroute(details_route)
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")

    page.get_by_placeholder("Добавить тег…").fill("Тестовый тег")
    page.get_by_role("button", name="Добавить", exact=True).click()
    expect(page.get_by_role("button", name="Удалить тег Тестовый тег")).to_be_visible()
    page.get_by_role("button", name="Разобрать", exact=True).click()
    expect(page.get_by_role("status").filter(has_text="Разбор сохранён")).to_be_visible()
    page.get_by_role("textbox", name="Заметка о тренировке").fill("Тестовая заметка")
    page.get_by_role("button", name="Сохранить заметку").click()
    expect(page.get_by_role("status").filter(has_text="Заметка сохранена")).to_be_visible()
    page.go_back()
    expect(row.get_by_role("link")).to_be_focused()
    row.get_by_role("link").press("Enter")
    expect(page.get_by_role("textbox", name="Заметка о тренировке")).to_have_value("Тестовая заметка")
    page.get_by_role("button", name="Удалить тег Тестовый тег").click()
    expect(page.get_by_role("button", name="Удалить тег Тестовый тег")).to_have_count(0)
    page.reload()
    expect(page.get_by_role("textbox", name="Заметка о тренировке")).to_have_value("Тестовая заметка")

    page.go_back()
    expect(row.get_by_role("link")).to_be_focused()
    expect(row).to_be_in_viewport()
    assert not web_stack.js_errors


def test_list_summary_and_notes_survive_a_detail_error(web_stack, recorded_activities):
    page = web_stack.page
    details_route = "**/api/activities/synthetic-ride?*"
    page.route(details_route, lambda route: route.fulfill(status=503, json={"detail": "synthetic failure"}))
    try:
        page.goto(f"{web_stack.web_base}/activities")
        page.get_by_role("link", name="Проверочный заезд", exact=True).click()
        expect(page.get_by_role("alert").filter(has_text="Не удалось загрузить подробности")).to_be_visible()
        note = page.get_by_role("textbox", name="Заметка о тренировке")
        expect(note).to_have_value("Исходная заметка")
        note.fill("Заметка при недоступных подробностях")
        note_route = "**/api/activities/synthetic-ride/coach-notes"
        retry = page.get_by_role("button", name="Повторить")

        def verify_during_save(route):
            expect(retry).to_be_disabled()
            route.continue_()

        page.route(note_route, verify_during_save)
        page.get_by_role("button", name="Сохранить заметку").click()
        expect(page.get_by_role("status").filter(has_text="Заметка сохранена")).to_be_visible()
        page.unroute(note_route)
        expect(retry).to_be_enabled()
        page.go_back()
        page.get_by_role("link", name="Проверочный заезд", exact=True).click()
        expect(note).to_have_value("Заметка при недоступных подробностях")
    finally:
        page.unroute(details_route)


def test_direct_legacy_and_missing_activity(web_stack, recorded_activities):
    page = web_stack.page
    for url in ("/activities/older-than-list", "/activities?activity_id=older-than-list"):
        page.goto(f"{web_stack.web_base}{url}")
        expect(page).to_have_url(f"{web_stack.web_base}/activities/older-than-list")
        expect(page.get_by_role("heading", name="Заплыв месяц назад", exact=True)).to_be_visible()
        expect(page.get_by_role("link", name="К списку активностей")).to_be_visible()
        expect(page.get_by_role("heading", name="Активности", exact=True)).to_have_count(0)

    page.goto(f"{web_stack.web_base}/activities/missing-activity")
    expect(page.get_by_text("Активность не найдена", exact=True)).to_be_visible()
    page.get_by_role("link", name="К списку активностей").click()
    expect(page.get_by_role("heading", name="Активности", exact=True)).to_be_visible()
