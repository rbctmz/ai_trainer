"""Walk the reparse flow through real HTTP, SQLite and a synthetic tool call."""

import os
from pathlib import Path
import re
from uuid import uuid4

import pytest
from playwright.sync_api import expect

from tests.e2e.test_swim_coach_journey import api_get
from tests.e2e.test_swim_import_ui import api_post, seeded_draft
from tests.e2e.test_swim_visual_acceptance import contrast
from tests.smoke._swim_import_fixtures import SERIES_WEEK, flat_series_week

pytestmark = [pytest.mark.e2e, pytest.mark.parametrize("web_stack", ["swim_native"], indirect=True)]


def _capture(target, name):
    """Optional PR evidence. The test only runs against the isolated E2E app."""
    if os.environ.get("AI_TRAINER_CAPTURE_899") == "1":
        folder = Path(__file__).resolve().parents[2] / "docs/design/evidence/issue-899"
        folder.mkdir(parents=True, exist_ok=True)
        target.screenshot(path=folder / f"{name}.png", animations="disabled")


def test_reparse_compares_then_replaces_same_week(web_stack):
    page = web_stack.page
    original = seeded_draft(web_stack, {**flat_series_week(), "source_text": SERIES_WEEK})
    assert original["summary"]["distance_meters"] == 4150
    path = f"/api/swim-imports/{original['import_id']}"
    address = web_stack.web_base + f"/coach/swim?draft={original['import_id']}"
    page.goto(address)

    def compare(*, every_round=False):
        page.get_by_role("button", name="Разобрать заново", exact=True).click()
        dialog = page.get_by_role("dialog", name="Разобрать заново")
        dialog.get_by_role("button", name="Начать разбор").click()
        expect(dialog).to_contain_text("в каждом круге")
        dialog.get_by_label("Ответ Коучу").fill("В каждом круге." if every_round else "Один раз после всех кругов")
        dialog.get_by_role("button", name="Отправить ответ").click()
        if every_round:
            expect(dialog).to_contain_text("Сколько выдохов между сотнями")
            assert api_get(web_stack, path) == original
            dialog.get_by_label("Ответ Коучу").fill("Три выдоха в воду.")
            dialog.get_by_role("button", name="Отправить ответ").click()
        total = r"7\s?100\s?м" if every_round else r"6\s?800\s?м"
        expect(dialog.get_by_role("region", name="Сейчас", exact=True)).to_contain_text(re.compile(r"4\s?150\s?м"))
        expect(dialog.get_by_role("region", name="Новый разбор", exact=True)).to_contain_text(re.compile(total))
        assert api_get(web_stack, path) == original
        return dialog

    compare(every_round=True).get_by_role("button", name="Отмена").click()
    expect(page.get_by_role("dialog")).to_have_count(0)
    assert api_get(web_stack, path) == original
    dialog = compare()
    _capture(dialog, "compare")
    with page.expect_response(re.compile(r"/reparse/confirm(?:\?|$)")) as confirmation:
        dialog.get_by_role("button", name="Заменить структуру").click()
    assert confirmation.value.ok
    expect(dialog).not_to_be_visible()
    expect(page).to_have_url(address)
    history = page.get_by_text("Предыдущая версия черновика", exact=True)
    history.click()
    expect(history.locator("..")).to_contain_text(re.compile(r"4\s?150\s?м"))
    page.reload()
    expect(page.get_by_role("region", name="Объём программы")).to_contain_text(re.compile(r"6\s?800\s?м"))
    _capture(page.get_by_role("region", name="Программа тренера", exact=True), "result")
    current, = api_get(web_stack, "/api/swim-imports")["items"]
    assert current["import_id"] == original["import_id"]
    assert current["revision"] == original["revision"] + 1
    assert current["source_text"] == SERIES_WEEK
    assert current["summary"]["source_gaps"] == []
    assert api_get(web_stack, path + f"/revisions/{original['revision']}") == original
    assert api_get(web_stack, "/api/swim-programs")["items"] == []


def test_archive_and_restore_same_id_on_mobile(web_stack):
    page = web_stack.page
    draft = api_post(web_stack, "/api/swim-imports", {
        "source_text": "## Неделя 87\n### ДЗ 1\n- 4 × 50 м кроль",
        "source_week_label": "Техника кроля · Неделя 87",
        "request_id": str(uuid4()),
    })
    path = "/api/swim-imports/" + draft["import_id"]
    page.goto(web_stack.web_base + "/coach/swim")
    listing = page.get_by_role("region", name="Черновики программ")
    row = listing.get_by_role("listitem").filter(has_text=draft["source_week_label"])
    expect(row).to_be_visible()
    _capture(listing, "active")
    page.set_viewport_size({"width": 390, "height": 844})
    page.evaluate("document.documentElement.classList.add('dark')")
    action = row.get_by_role("button", name="Архивировать", exact=True)
    action.focus()
    page.keyboard.press("Enter")
    dialog = page.get_by_role("dialog")
    dialog.get_by_role("button", name="Архивировать", exact=True).click()
    expect(row).to_have_count(0)
    listing.get_by_role("link", name="Архив", exact=True).click()
    expect(row.get_by_role("button", name="Восстановить")).to_be_visible()
    assert api_get(web_stack, path)["archived"] is True
    assert listing.evaluate("node => node.scrollWidth <= node.clientWidth")
    fg = row.get_by_role("link").evaluate("node => getComputedStyle(node).color")
    bg = listing.evaluate("node => getComputedStyle(node).backgroundColor")
    assert contrast(fg, bg) >= 4.5, (fg, bg)
    _capture(listing, "archive")
    row.get_by_role("button", name="Удалить черновик").click()
    expect(dialog).to_contain_text(draft["source_week_label"])
    _capture(dialog, "delete")
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    assert api_get(web_stack, path)["archived"] is True
    row.get_by_role("button", name="Восстановить").click()
    dialog.get_by_role("button", name="Восстановить", exact=True).click()
    expect(row).to_have_count(0)
    listing.get_by_role("link", name="Активные", exact=True).click()
    expect(row).to_be_visible()
    current = api_get(web_stack, path)
    assert current["archived"] is False
    assert current["source_text"] == draft["source_text"]
    assert current["revision"] == draft["revision"] + 2
