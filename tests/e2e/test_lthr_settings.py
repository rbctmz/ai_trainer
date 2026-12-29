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


def _profile_payload():
    ftp = {"manual_value": None, "tss": {"value": 240, "source": "profile"}, "planning": {"value": 240, "source": "profile"}, "after_reset": {"tss": {"value": 240, "source": "profile"}, "planning": {"value": 240, "source": "profile"}}}
    def entry(number):
        return {"manual_value": number, "manual_at": None, "profile_value": None, "profile_synced_at": None, "profile_status": "missing", "planning_usage": "run_fallback", "tss": {"value": number, "source": "manual"}, "planning": {"value": number, "source": "manual"}, "after_reset": {"tss": {"value": 170, "source": "builtin_default"}, "planning": {"value": None, "source": None}}}
    return {"has_data": False, "profile": None, "warnings": [], "effective_thresholds": {"ftp": ftp, "lthr_by_sport": {"bike": entry(155), "run": entry(175), "swim": entry(145)}}}


@pytest.mark.parametrize("anchor", ["thresholds", "coverage"])
def test_late_profile_keeps_anchor_and_does_not_override_navigation(web_stack, anchor):
    import time

    page = web_stack.page.context.new_page()
    page.set_viewport_size({"width": 390, "height": 844})
    def delayed(route):
        time.sleep(0.7)
        route.fulfill(json=_profile_payload())
    page.route("**/api/athlete-profile*", delayed)
    try:
        page.goto(web_stack.web_base + "/settings#" + anchor, wait_until="domcontentloaded")
        expect(page.get_by_role("group", name="Бег")).to_be_visible(timeout=15000)
        target = page.locator("#" + anchor)
        assert target.evaluate("e => { const r = e.getBoundingClientRect(); return r.top < innerHeight && r.bottom > 0; }")
        page.evaluate("location.hash = '#thresholds'")
        field = page.get_by_role("group", name="Бег").get_by_label("LTHR, уд/мин")
        field.fill("185")
        field.evaluate("e => e.scrollIntoView({block: 'center'})")
        before = page.evaluate("scrollY")
        page.wait_for_timeout(800)
        assert abs(page.evaluate("scrollY") - before) < 10
        page.evaluate("location.hash = '#coverage'")
        expect(page.locator("#coverage")).to_be_in_viewport()
    finally:
        page.close()


def test_keyboard_reset_and_dashboard_empty_profile(web_stack):
    page = web_stack.page.context.new_page()
    state = _profile_payload()
    requests = []
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json=state))
    def reset(route):
        requests.append((route.request.method, route.request.post_data))
        previous = state["effective_thresholds"]["lthr_by_sport"]["run"]
        result = {**previous, "manual_value": None, **previous["after_reset"]}
        state["effective_thresholds"]["lthr_by_sport"]["run"] = result
        route.fulfill(json=result)
    page.route("**/api/settings/thresholds/lthr/run/reset*", reset)
    try:
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        field = group.get_by_label("LTHR, уд/мин")
        field.focus()
        page.keyboard.press("Tab")
        expect(group.get_by_role("button", name="Вернуть автоматический выбор")).to_be_focused()
        page.keyboard.press("Enter")
        expect(group.get_by_text("Автоматический выбор восстановлен.")).to_be_visible()
        assert requests == [("POST", None)]
        page.goto(web_stack.web_base + "/dashboard")
        card = page.get_by_text("Порог ЧСС для нагрузки (LTHR)", exact=True).locator("..")
        for number in ("155", "170", "145"):
            expect(card).to_contain_text(number + " уд/мин")
    finally:
        page.close()
