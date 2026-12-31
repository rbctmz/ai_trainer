"""Synthetic LTHR history estimate UI."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_estimate_requires_explicit_confirmation(web_stack):
    page = web_stack.page.context.new_page()
    entry = {"status": "available", "reason": None, "quality": "consistent", "value": 175, "activity_count": 3, "evidence": [], "spread_bpm": 3, "current": {"value": 160, "source": "profile"}, "token": "sample-token"}
    page.route("**/api/settings/thresholds/lthr/estimates*", lambda route: route.fulfill(json={"method": "history_v1", "from_date": "2026-09-01", "to_date": "2026-11-30", "bike": entry, "run": entry, "swim": entry}))
    writes = []
    page.route("**/api/settings/thresholds/lthr/run/apply-estimate*", lambda route: (writes.append(route.request.post_data_json), route.fulfill(status=409, json={})))
    try:
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        group.get_by_role("button", name="Применить оценку").focus()
        page.keyboard.press("Enter")
        assert writes == []
        expect(group).to_contain_text("Было")
        expect(group.locator("[tabindex='-1']")).to_be_focused()
        group.get_by_role("button", name="Отмена").click()
        expect(group.get_by_role("button", name="Применить оценку")).to_be_focused()
        assert writes == []
        group.get_by_role("button", name="Применить оценку").click()
        group.get_by_role("button", name="Подтвердить оценку").focus()
        page.keyboard.press("Enter")
        assert writes == [{"token": "sample-token"}]
        expect(group).to_contain_text("обнов")
    finally:
        page.close()


def test_refusal_explains_reason_and_manual_remains_available(web_stack):
    page = web_stack.page.context.new_page()
    entry = {"status": "insufficient", "reason": "one_day", "quality": None, "value": None, "activity_count": 1, "evidence": [], "spread_bpm": None, "current": {"value": 160, "source": "profile"}, "token": None}
    page.route("**/api/settings/thresholds/lthr/estimates*", lambda route: route.fulfill(json={"method": "history_v1", "from_date": "2026-09-01", "to_date": "2026-11-30", "bike": entry, "run": entry, "swim": entry}))
    try:
        page.set_viewport_size({"width": 320, "height": 844})
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        expect(group).to_contain_text("разные дни")
        expect(group.get_by_role("button", name="Применить оценку")).to_have_count(0)
        group.get_by_label("LTHR, уд/мин").fill("180")
        expect(group.get_by_role("button", name="Сохранить LTHR")).to_be_enabled()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()


def test_revalidation_does_not_replace_confirmation_token(web_stack):
    page = web_stack.page.context.new_page()
    entry = {"status": "available", "reason": None, "quality": "consistent", "value": 175, "activity_count": 3, "evidence": [], "spread_bpm": 3, "current": {"value": 160, "source": "profile"}, "token": "old-token"}
    state = {"method": "history_v1", "from_date": "2026-09-01", "to_date": "2026-11-30", "bike": entry, "run": entry, "swim": entry}
    requests = []
    calls = []
    def get_estimates(route):
        calls.append(1)
        route.fulfill(json=state)
    page.route("**/api/settings/thresholds/lthr/estimates*", get_estimates)
    page.route("**/api/settings/thresholds/lthr/run/apply-estimate*", lambda route: (requests.append(route.request.post_data_json), route.fulfill(status=409, json={})))
    try:
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        group.get_by_role("button", name="Применить оценку").click()
        state["run"] = {**entry, "token": "new-token", "value": 185}
        page.wait_for_timeout(5500)
        page.evaluate("window.dispatchEvent(new Event('focus'))")
        page.wait_for_function("() => document.body.innerText.includes('185 уд/мин')", timeout=10000)
        assert len(calls) >= 2
        expect(group).to_contain_text("Станет — 175")
        group.get_by_role("button", name="Подтвердить оценку").click()
        assert requests == [{"token": "old-token"}]
    finally:
        page.close()


@pytest.mark.parametrize("width,theme", [(320, "light"), (390, "dark"), (1280, "light")])
def test_successful_apply_refreshes_and_preserves_manual_draft(web_stack, width, theme):
    page = web_stack.page.context.new_page()
    page.set_viewport_size({"width": width, "height": 844})
    page.add_init_script(f"localStorage.setItem('theme', '{theme}')")
    entry = {"status": "available", "reason": None, "quality": "consistent", "value": 175, "activity_count": 3, "evidence": [{"date": "2026-11-20", "source": "garmin_test", "minutes": 20.25, "avg_hr": 174.123, "basis": "pace", "intensity": 101.234}], "spread_bpm": 3, "current": {"value": 160, "source": "profile"}, "token": "sample-token"}
    response = {"method": "history_v1", "from_date": "2026-09-01", "to_date": "2026-11-30", "bike": entry, "run": entry, "swim": entry}
    calls = []
    def estimates(route):
        calls.append(1)
        route.fulfill(json=response)
    page.route("**/api/settings/thresholds/lthr/estimates*", estimates)
    result = {"manual_value": 175, "manual_at": None, "profile_value": 160, "profile_synced_at": None, "profile_status": "valid", "planning_usage": "run_fallback", "tss": {"value": 175, "source": "manual"}, "planning": {"value": 175, "source": "manual"}, "after_reset": {"tss": {"value": 160, "source": "profile"}, "planning": {"value": 160, "source": "profile"}}}
    page.route("**/api/settings/thresholds/lthr/run/apply-estimate*", lambda route: route.fulfill(json=result))
    try:
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        group.get_by_label("LTHR, уд/мин").fill("185")
        group.get_by_text("Основания и ограничения").click()
        expect(group).to_contain_text("просмотрено тренировок — 3")
        expect(group).to_contain_text("Отобрано наблюдений — 1")
        expect(group).to_contain_text("20.11.2026")
        expect(group).to_contain_text("пульс последних 20 минут")
        expect(group).to_contain_text("101,2 % пороговой скорости бега")
        group.get_by_role("button", name="Применить оценку").click()
        group.get_by_role("button", name="Подтвердить оценку").click()
        expect(group.get_by_text("Оценка закреплена вручную.")).to_be_visible()
        expect(group.get_by_label("LTHR, уд/мин")).to_have_value("185")
        page.wait_for_function("() => document.documentElement.scrollWidth <= innerWidth")
        assert len(calls) >= 2
    finally:
        page.close()


def test_manual_save_and_reset_refresh_estimates(web_stack):
    page = web_stack.page.context.new_page()
    entry = {"status": "insufficient", "reason": "one_day", "quality": None, "value": None, "activity_count": 1, "evidence": [], "spread_bpm": None, "current": {"value": 160, "source": "profile"}, "token": None}
    response = {"method": "history_v1", "from_date": "2026-09-01", "to_date": "2026-11-30", "bike": entry, "run": entry, "swim": entry}
    calls = []
    ftp = {"manual_value": None, "tss": {"value": 240, "source": "profile"}, "planning": {"value": 240, "source": "profile"}, "after_reset": {"tss": {"value": 240, "source": "profile"}, "planning": {"value": 240, "source": "profile"}}}
    base = {"manual_value": None, "manual_at": None, "profile_value": 160, "profile_synced_at": None, "profile_status": "valid", "planning_usage": "run_fallback", "tss": {"value": 160, "source": "profile"}, "planning": {"value": 160, "source": "profile"}, "after_reset": {"tss": {"value": 160, "source": "profile"}, "planning": {"value": 160, "source": "profile"}}}
    profile = {"has_data": False, "profile": None, "warnings": [], "effective_thresholds": {"ftp": ftp, "lthr_by_sport": {"bike": base, "run": base, "swim": base}}}
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json=profile))
    def get_estimates(route):
        calls.append(1)
        route.fulfill(json=response)
    page.route("**/api/settings/thresholds/lthr/estimates*", get_estimates)
    def write(route):
        reset = route.request.url.split("?")[0].endswith("/reset")
        result = {"manual_value": None if reset else 180, "manual_at": None, "profile_value": 160, "profile_synced_at": None, "profile_status": "valid", "planning_usage": "run_fallback", "tss": {"value": 160 if reset else 180, "source": "profile" if reset else "manual"}, "planning": {"value": 160 if reset else 180, "source": "profile" if reset else "manual"}, "after_reset": {"tss": {"value": 160, "source": "profile"}, "planning": {"value": 160, "source": "profile"}}}
        profile["effective_thresholds"]["lthr_by_sport"]["run"] = result
        route.fulfill(json=result)
    page.route("**/api/settings/thresholds/lthr/run*", write)
    try:
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        group.get_by_label("LTHR, уд/мин").fill("180")
        group.get_by_role("button", name="Сохранить LTHR").click()
        expect(group.get_by_role("status").filter(has_text="Порог сохранён")).to_be_visible()
        assert len(calls) >= 2
        group.get_by_role("button", name="Вернуть автоматический выбор").click()
        expect(group.get_by_text("Автоматический выбор восстановлен.")).to_be_visible()
        assert len(calls) >= 3
    finally:
        page.close()


def test_manual_save_closes_previous_estimate_preview(web_stack):
    page = web_stack.page.context.new_page()
    entry = {"status": "available", "reason": None, "quality": "consistent", "value": 175, "activity_count": 3, "evidence": [], "spread_bpm": 3, "current": {"value": 160, "source": "profile"}, "token": "old-token"}
    response = {"method": "history_v1", "from_date": "2026-09-01", "to_date": "2026-11-30", "bike": entry, "run": entry, "swim": entry}
    page.route("**/api/settings/thresholds/lthr/estimates*", lambda route: route.fulfill(json=response))
    page.route("**/api/settings/thresholds/lthr/run*", lambda route: route.fulfill(status=503, json={}))
    try:
        page.goto(web_stack.web_base + "/settings#thresholds")
        group = page.get_by_role("group", name="Бег")
        group.get_by_role("button", name="Применить оценку").click()
        group.get_by_label("LTHR, уд/мин").fill("185")
        group.get_by_role("button", name="Сохранить LTHR").click()
        expect(group.get_by_role("button", name="Подтвердить оценку")).to_have_count(0)
        expect(group.get_by_label("LTHR, уд/мин")).to_have_value("185")
    finally:
        page.close()
