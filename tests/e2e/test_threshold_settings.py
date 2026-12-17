"""Synthetic FTP settings interaction."""
import json
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("width", [320, 390, 1280])
def test_threshold_settings_preview_and_save(web_stack, width):
    page = web_stack.page
    ftp = {"manual_value": None, "manual_at": None, "profile_value": 240,
           "profile_synced_at": None, "tss": {"value": 240, "source": "profile"},
           "planning": {"value": 240, "source": "profile"},
           "after_reset": {"tss": {"value": 240, "source": "profile"},
                           "planning": {"value": 240, "source": "profile"}}}
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json={"has_data": True, "profile": None, "warnings": [], "effective_thresholds": {"ftp": ftp}}))
    requests = []
    def save(route):
        requests.append(json.loads(route.request.post_data))
        route.fulfill(json={**ftp, "manual_value": 255, "tss": {"value": 255, "source": "manual"}, "planning": {"value": 255, "source": "manual"}})
    page.route("**/api/settings/thresholds/ftp*", save)
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(web_stack.web_base + "/settings#thresholds")
    section = page.locator("#thresholds")
    expect(section.get_by_role("heading", name="Тренировки и пороги")).to_be_visible()
    section.get_by_label("FTP, Вт").fill("255")
    expect(section).to_contain_text("Было")
    expect(section).to_contain_text("Станет")
    section.get_by_role("button", name="Сохранить FTP").click()
    assert requests == [{"value": 255}]
    page.unroute_all(behavior="wait")


def test_invalid_and_failed_save_preserves_draft(web_stack):
    page = web_stack.page
    ftp = {"manual_value": None, "manual_at": None, "profile_value": 240,
           "profile_synced_at": None, "tss": {"value": 240, "source": "profile"},
           "planning": {"value": 240, "source": "profile"},
           "after_reset": {"tss": {"value": 240, "source": "profile"},
                           "planning": {"value": 240, "source": "profile"}}}
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json={"has_data": True, "profile": None, "warnings": [], "effective_thresholds": {"ftp": ftp}}))
    page.route("**/api/settings/thresholds/ftp*", lambda route: route.fulfill(status=503, json={"detail": "error"}))
    page.goto(web_stack.web_base + "/settings#thresholds")
    field = page.get_by_label("FTP, Вт")
    button = page.get_by_role("button", name="Сохранить FTP")
    for value in ("", "0", "1001", "1.5"):
        field.fill(value)
        expect(button).to_be_disabled()
    field.fill("255")
    button.click()
    expect(page.get_by_text("Не удалось сохранить изменение. Попробуйте ещё раз.")).to_be_visible()
    expect(field).to_have_value("255")
    page.unroute_all(behavior="wait")
