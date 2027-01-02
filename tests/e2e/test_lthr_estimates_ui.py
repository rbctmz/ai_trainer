"""Controlled races, errors and keyboard interactions for the LTHR editor."""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e
READ = "**/api/settings/thresholds/lthr/estimates*"
WRITE = "**/api/settings/thresholds/lthr/run*"
APPLY = "**/api/settings/thresholds/lthr/run/apply-estimate*"
TOKEN = "a" * 64


def _entry(value=175, token=TOKEN):
    evidence = [{
        "date": f"2026-11-{day}", "source": "garmin_test", "minutes": 20.05,
        "avg_hr": value + offset, "basis": "pace", "intensity": 101.234,
    } for day, offset in [(20, -.9), (12, 0), (3, 2.1)]]
    return {
        "status": "available", "reason": None, "quality": "consistent", "value": value,
        "activity_count": 4, "evidence": evidence, "spread_bpm": 3,
        "current": {"value": 160, "source": "profile"}, "token": token,
    }


def _threshold(manual=None):
    imported = {"value": 160, "source": "profile"}
    current = imported if manual is None else {"value": manual, "source": "manual"}
    return {
        "manual_value": manual, "manual_at": None, "profile_value": 160, "profile_synced_at": None,
        "profile_status": "valid", "planning_usage": "run_fallback",
        "tss": current, "planning": current, "after_reset": {"tss": imported, "planning": imported},
    }


@pytest.fixture
def settings(web_stack):
    page = web_stack.page.context.new_page()
    empty = {
        "status": "insufficient", "reason": "no_history", "quality": None, "value": None,
        "activity_count": 0, "evidence": [], "spread_bpm": None,
        "current": {"value": 160, "source": "profile"}, "token": None,
    }
    state = {
        "method": "history_v1", "from_date": "2026-09-02", "to_date": "2026-11-30",
        "bike": empty, "run": _entry(), "swim": empty,
    }
    ftp = {"value": 240, "source": "profile"}
    values = {sport: _threshold() for sport in ("bike", "run", "swim")}
    profile = {"has_data": True, "profile": None, "warnings": [], "effective_thresholds": {
        "ftp": {"manual_value": None, "tss": ftp, "planning": ftp,
                "after_reset": {"tss": ftp, "planning": ftp}},
        "lthr_by_sport": values,
    }}
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json=profile))
    page.route(READ, lambda route: route.fulfill(json=state))
    try:
        yield page, state, values
    finally:
        page.close()


def _open(page, web_stack):
    page.goto(web_stack.web_base + "/settings#thresholds")
    return page.get_by_role("group", name="Бег", exact=True)


def test_estimate_requires_explicit_confirmation(web_stack, settings):
    page, _, _ = settings
    writes = []

    def reject(route):
        writes.append(route.request.post_data_json)
        route.fulfill(status=409, json={})

    page.route(APPLY, reject)
    group = _open(page, web_stack)
    apply = group.get_by_role("button", name="Применить оценку")
    apply.focus()
    page.keyboard.press("Enter")
    expect(group).to_contain_text("Было")
    expect(group.locator("[tabindex='-1']")).to_be_focused()
    assert not writes
    group.get_by_role("button", name="Отмена").click()
    expect(apply).to_be_focused()
    assert not writes
    apply.click()
    group.get_by_role("button", name="Подтвердить оценку").focus()
    with page.expect_response(APPLY):
        page.keyboard.press("Enter")
    assert writes == [{"token": TOKEN}]
    expect(group).to_contain_text("Данные изменились")


def test_refusal_explains_reason_and_manual_remains_available(web_stack, settings):
    page, state, _ = settings
    state["run"] = {**state["bike"], "reason": "one_day", "activity_count": 1,
                    "evidence": _entry()["evidence"][:1]}
    page.set_viewport_size({"width": 320, "height": 844})
    group = _open(page, web_stack)
    expect(group).to_contain_text("разные дни")
    expect(group.get_by_role("button", name="Применить оценку")).to_have_count(0)
    group.get_by_label("LTHR, уд/мин").fill("180")
    expect(group.get_by_role("button", name="Сохранить LTHR")).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_revalidation_does_not_replace_confirmation_token(web_stack, settings):
    page, state, _ = settings
    page.clock.install()
    page.route(APPLY, lambda route: route.fulfill(status=409, json={}))
    group = _open(page, web_stack)
    group.get_by_role("button", name="Применить оценку").click()
    state["run"] = _entry(value=185, token="b" * 64)
    # Pass SWR's focus throttle without waiting on the wall clock.
    page.clock.fast_forward(6000)
    with page.expect_response(READ):
        page.evaluate("window.dispatchEvent(new Event('focus'))")
    expect(group).to_contain_text("185 уд/мин")
    expect(group).to_contain_text("Станет — 175")
    with page.expect_response(APPLY) as captured:
        group.get_by_role("button", name="Подтвердить оценку").click()
    assert captured.value.request.post_data_json == {"token": TOKEN}


@pytest.mark.parametrize("width,theme", [(320, "light"), (390, "dark"), (1280, "light")])
def test_successful_apply_refreshes_and_preserves_manual_draft(web_stack, settings, width, theme):
    page, state, values = settings
    page.set_viewport_size({"width": width, "height": 844})
    page.add_init_script(f"localStorage.setItem('theme', '{theme}')")

    def accept(route):
        values["run"] = _threshold(175)
        state["run"].update(current=values["run"]["tss"], token=None, reason="already_manual")
        route.fulfill(json=values["run"])

    page.route(APPLY, accept)
    group = _open(page, web_stack)
    field = group.get_by_label("LTHR, уд/мин")
    field.fill("185")
    group.get_by_text("Основания и ограничения").click()
    expect(group).to_contain_text("просмотрено тренировок — 4")
    expect(group).to_contain_text("Отобрано наблюдений — 3")
    expect(group).to_contain_text("20.11.2026")
    expect(group).to_contain_text("пульс последних 20 минут")
    expect(group).to_contain_text("101,2 % пороговой скорости бега")
    group.get_by_role("button", name="Применить оценку").click()
    with page.expect_response(READ):
        group.get_by_role("button", name="Подтвердить оценку").click()
    expect(group.get_by_text("Оценка закреплена вручную.")).to_be_visible()
    expect(field).to_have_value("185")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


def test_manual_save_and_reset_refresh_estimates(web_stack, settings):
    page, state, values = settings

    def write(route):
        reset = route.request.url.split("?")[0].endswith("/reset")
        values["run"] = _threshold(None if reset else 180)
        state["run"].update(current=values["run"]["tss"])
        route.fulfill(json=values["run"])

    page.route(WRITE, write)
    group = _open(page, web_stack)
    expect(group.get_by_role("button", name="Применить оценку")).to_be_visible()
    group.get_by_label("LTHR, уд/мин").fill("180")
    with page.expect_response(READ):
        group.get_by_role("button", name="Сохранить LTHR").click()
    expect(group.get_by_role("status").filter(has_text="Порог сохранён")).to_be_visible()
    with page.expect_response(READ):
        group.get_by_role("button", name="Вернуть автоматический выбор").click()
    expect(group.get_by_text("Автоматический выбор восстановлен.")).to_be_visible()


def test_manual_save_closes_previous_estimate_preview(web_stack, settings):
    page, _, _ = settings
    page.route(WRITE, lambda route: route.fulfill(status=503, json={}))
    group = _open(page, web_stack)
    group.get_by_role("button", name="Применить оценку").click()
    group.get_by_label("LTHR, уд/мин").fill("185")
    group.get_by_role("button", name="Сохранить LTHR").click()
    expect(group.get_by_role("alert")).to_be_visible()
    expect(group.get_by_role("button", name="Подтвердить оценку")).to_have_count(0)
    expect(group.get_by_label("LTHR, уд/мин")).to_have_value("185")


def test_preview_focus_does_not_override_later_keyboard_focus(web_stack, settings):
    page, _, _ = settings
    group = _open(page, web_stack)
    apply = group.get_by_role("button", name="Применить оценку")
    expect(apply).to_be_visible()
    page.evaluate("""() => {
      window.__focusFrames = [];
      window.__oldRaf = window.requestAnimationFrame;
      window.requestAnimationFrame = cb => (window.__focusFrames.push(cb), 1);
    }""")
    try:
        apply.click()
        confirm = group.get_by_role("button", name="Подтвердить оценку")
        expect(confirm).to_be_visible()
        confirm.focus()
        page.evaluate("() => { const frames = window.__focusFrames.splice(0); frames.forEach(cb => cb(performance.now())); }")
        expect(confirm).to_be_focused()
        group.get_by_role("button", name="Отмена").click()
        field = group.get_by_label("LTHR, уд/мин")
        field.focus()
        page.evaluate("() => { const frames = window.__focusFrames.splice(0); frames.forEach(cb => cb(performance.now())); }")
        expect(field).to_be_focused()
    finally:
        page.evaluate("() => { window.requestAnimationFrame = window.__oldRaf; }")
