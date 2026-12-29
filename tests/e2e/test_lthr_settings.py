"""Synthetic per-sport LTHR settings."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_lthr_editor_saves_one_sport(web_stack):
    page = web_stack.page.context.new_page()
    entry = {"manual_value": None, "manual_at": None, "profile_value": 175, "profile_synced_at": None, "profile_status": "valid", "planning_usage": "run_fallback", "tss": {"value": 175, "source": "profile"}, "planning": {"value": 175, "source": "profile"}, "after_reset": {"tss": {"value": 175, "source": "profile"}, "planning": {"value": 175, "source": "profile"}}}
    ftp = {"manual_value": None, "tss": {"value": 240, "source": "profile"}, "planning": {"value": 240, "source": "profile"}, "after_reset": {"tss": {"value": 240, "source": "profile"}, "planning": {"value": 240, "source": "profile"}}}
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json={"has_data": False, "profile": None, "warnings": [], "effective_thresholds": {"ftp": ftp, "lthr_by_sport": {"bike": entry, "run": entry, "swim": entry}}}))
    writes = []
    def save(route):
        writes.append(route.request.post_data_json)
        route.fulfill(json={**entry, "manual_value": 180, "tss": {"value": 180, "source": "manual"}, "planning": {"value": 180, "source": "manual"}})
    page.route("**/api/settings/thresholds/lthr/run*", save)
    try:
        page.set_viewport_size({"width": 320, "height": 844})
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        group.get_by_label("LTHR, уд/мин").fill("180")
        expect(group).to_contain_text("Было")
        group.get_by_role("button", name="Сохранить LTHR").click()
        assert writes == [{"value": 180}]
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()


def test_invalid_failed_save_and_reset_preview(web_stack):
    page = web_stack.page.context.new_page()
    entry = {"manual_value": 180, "manual_at": None, "profile_value": None, "profile_synced_at": None, "profile_status": "ambiguous", "planning_usage": "run_fallback", "tss": {"value": 180, "source": "manual"}, "planning": {"value": 180, "source": "manual"}, "after_reset": {"tss": {"value": 170, "source": "builtin_default"}, "planning": {"value": None, "source": None}}}
    ftp = {"manual_value": None, "tss": {"value": 240, "source": "profile"}, "planning": {"value": 240, "source": "profile"}, "after_reset": {"tss": {"value": 240, "source": "profile"}, "planning": {"value": 240, "source": "profile"}}}
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json={"has_data": False, "profile": None, "warnings": [], "effective_thresholds": {"ftp": ftp, "lthr_by_sport": {"bike": entry, "run": entry, "swim": entry}}}))
    page.route("**/api/settings/thresholds/lthr/run*", lambda route: route.fulfill(status=503, json={"detail": "error"}))
    try:
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        expect(group).to_contain_text("Неоднозначное значение")
        expect(group).to_contain_text("После сброса")
        field = group.get_by_label("LTHR, уд/мин")
        save = group.get_by_role("button", name="Сохранить LTHR")
        for value in ("", "0", "251", "1.5", "180"):
            field.fill(value)
            expect(save).to_be_disabled()
        field.fill("185")
        save.click()
        expect(group.get_by_role("alert")).to_be_visible()
        expect(field).to_have_value("185")
    finally:
        page.close()
