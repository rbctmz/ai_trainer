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
        group.get_by_role("button", name="Применить оценку").click()
        assert writes == []
        expect(group).to_contain_text("Было")
        group.get_by_role("button", name="Подтвердить оценку").click()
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
        expect(group).to_contain_text("Станет: 175")
        group.get_by_role("button", name="Подтвердить оценку").click()
        assert requests == [{"token": "old-token"}]
    finally:
        page.close()
