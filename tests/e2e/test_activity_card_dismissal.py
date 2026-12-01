"""UX-49: dismiss an activity card and restore focus to its opener."""

import os

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_activity_card_dismissal_restores_focus(web_stack):
    page = web_stack.page
    page.goto(f"{web_stack.web_base}/activities")
    row = page.get_by_role("row").nth(1)
    card = page.get_by_role("dialog")

    for dismiss in ("escape", "button", "backdrop"):
        row.click()
        expect(page.get_by_text("Оценка тренировки", exact=True)).to_be_visible()
        close_button = card.get_by_role("button", name="Закрыть карточку активности")
        if dismiss == "escape":
            expect(close_button).to_be_focused()
            page.keyboard.press("Escape")
        elif dismiss == "button":
            close_button.click()
        else:
            card.locator("..").click(position={"x": 8, "y": 450})
        expect(card, f"card should close via {dismiss}").to_have_count(0)
        expect(row).to_be_focused()

    row.press("Enter")
    expect(card).to_be_visible()
    if screenshot := os.environ.get("AI_TRAINER_ACTIVITY_DISMISSAL_SCREENSHOT"):
        page.screenshot(path=screenshot)
    page.keyboard.press("Escape")
    expect(card).to_have_count(0)
    expect(row).to_be_focused()
