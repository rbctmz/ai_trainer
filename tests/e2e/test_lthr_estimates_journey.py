"""#953. Browser → API → journal with a fresh, synthetic local athlete."""
from __future__ import annotations

from datetime import timedelta
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

from data.database import Database
from tests.smoke._lthr_estimate_fixtures import EXPECTED, efforts, profile, seed_estimates
from utils.athlete_time import athlete_local_date

pytestmark = pytest.mark.e2e
LABEL = {"bike": "Велосипед", "run": "Бег", "swim": "Плавание"}
ROOT = "/api/settings/thresholds/lthr"


@pytest.fixture
def athlete(web_stack):
    # This module uses the empty non-demo side of the owned E2E stack. No route mocks.
    db = Database(str(web_stack.tmp_dir / "e2e.db"))
    today = athlete_local_date()
    seed_estimates(db, today)
    run = next(r for r in efforts(today) if r["sport"] == "running")
    day = today - timedelta(days=14)
    db.save_activities([{
        **run, "activity_id": "third-run", "date": day.isoformat(),
        "started_at_utc": f"{day}T08:10:00Z", "avg_hr": 164, "max_hr": 175,
    }])
    context = web_stack.page.context.browser.new_context()
    try:
        yield db, context.new_page()
    finally:
        context.close()


def _capture(node, name):
    if os.getenv("AI_TRAINER_LTHR_EVIDENCE") == "1":
        folder = Path(__file__).parents[2] / "docs/design/evidence/issue-953"
        folder.mkdir(parents=True, exist_ok=True)
        node.screenshot(path=folder / f"{name}.png", animations="disabled")


def _group(page, sport):
    return page.get_by_role("group", name=LABEL[sport], exact=True)


@pytest.mark.parametrize(("sport", "width", "theme"), [
    ("run", 1280, "light"), ("swim", 390, "dark"), ("bike", 320, "light"),
])
def test_review_confirm_persist_and_reset_by_sport(web_stack, athlete, sport, width, theme):
    db, page = athlete
    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f"localStorage.setItem('theme', '{theme}')")
    writes, errors = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)
    page.on("request", lambda r: writes.append(r) if ROOT in r.url and r.method != "GET" else None)
    url = web_stack.api_base + ROOT + "/estimates"
    start = page.request.get(url).json()
    demo = page.request.get(url + "?demo=1").json()
    assert start["run"]["quality"] == "consistent"
    before = db.get_manual_threshold_history("lthr", sport)
    page.goto(web_stack.web_base + "/settings#thresholds", wait_until="domcontentloaded")
    group = _group(page, sport)
    for key, bpm in EXPECTED.items():
        expect(_group(page, key)).to_contain_text(f"{bpm} уд/мин", timeout=30000)
    assert page.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark")
    preview = group.get_by_role("button", name="Применить оценку")
    preview.focus()
    page.keyboard.press("Enter")
    group.get_by_role("button", name="Отмена").click()
    assert writes == [] and db.get_manual_threshold_history("lthr", sport) == before
    group.get_by_text("Основания и ограничения", exact=True).click()
    expect(group.locator("details li")).to_have_count(len(start[sport]["evidence"]))
    preview.click()
    confirm = group.get_by_role("button", name="Подтвердить оценку")
    expect(confirm).to_be_enabled()
    assert writes == []
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    card = page.locator('section[aria-labelledby="lthr-heading"]') if width == 1280 else group
    _capture(card, f"preview-{width}-{theme}")
    confirm.focus()
    with page.expect_response(f"**{ROOT}/{sport}/apply-estimate") as result:
        page.keyboard.press("Enter")
    assert result.value.status == 200 and result.value.json()["manual_value"] == EXPECTED[sport]
    assert len(writes) == 1 and writes[0].post_data_json == {"token": start[sport]["token"]}
    assert len(db.get_manual_threshold_history("lthr", sport)) == len(before) + 1
    expect(group).to_contain_text("Ручное значение")
    expect(preview).to_have_count(0)
    page.reload(wait_until="domcontentloaded")
    expect(group).to_contain_text("уже установлено вручную")
    current = page.request.get(url).json()
    assert all(current[key] == start[key] for key in LABEL if key != sport)
    assert current[sport]["token"] is None
    with page.expect_response(f"**{ROOT}/{sport}/reset") as reset:
        group.get_by_role("button", name="Вернуть автоматический выбор").click()
    assert reset.value.status == 200
    expect(preview).to_be_enabled()
    assert len(writes) == 2 and not writes[1].post_data
    restored = page.request.get(url).json()
    assert restored[sport]["current"] == start[sport]["current"]
    assert restored[sport]["token"] != start[sport]["token"]
    assert page.request.get(url + "?demo=1").json() == demo
    assert not errors


def test_changed_profile_while_confirming_requires_fresh_decision(web_stack, athlete):
    db, page = athlete
    before = db.get_manual_threshold_history("lthr", "run")
    page.goto(web_stack.web_base + "/settings#thresholds", wait_until="domcontentloaded")
    group = _group(page, "run")
    group.get_by_role("button", name="Применить оценку").click()
    db.save_athlete_profile(profile(run=177))
    with page.expect_response(f"**{ROOT}/run/apply-estimate") as result:
        group.get_by_role("button", name="Подтвердить оценку").click()
    assert result.value.status == 409
    expect(group).to_contain_text("Данные изменились")
    expect(group).to_contain_text("177 уд/мин")
    expect(group.get_by_role("button", name="Подтвердить оценку")).to_have_count(0)
    assert db.get_manual_threshold_history("lthr", "run") == before


def test_stale_disagreeing_and_missing_evidence_each_explain_their_refusal(web_stack, athlete):
    db, page = athlete
    today = athlete_local_date()
    rows = efforts(today)
    for index, row in enumerate(rows):
        if row["sport"] == "cycling":
            day = today - timedelta(days=40 + index)
            row.update(date=day.isoformat(), started_at_utc=f"{day}T08:10:00Z")
        elif row["sport"] == "running":
            row.update(avg_hr=180, max_hr=187)
        else:
            row.update(avg_hr=None, max_hr=None)
    db.save_activities(rows)
    before = {key: db.get_manual_threshold_history("lthr", key) for key in LABEL}
    page.set_viewport_size({"width": 1280, "height": 900})
    page.add_init_script("localStorage.setItem('theme', 'dark')")
    with page.expect_response(f"**{ROOT}/estimates") as response:
        page.goto(web_stack.web_base + "/settings#thresholds", wait_until="domcontentloaded")
    slots = response.value.json()
    reasons = {"bike": "too_old", "run": "disagreement", "swim": "no_heart_rate"}
    for key, reason in reasons.items():
        group = _group(page, key)
        assert slots[key]["reason"] == reason
        assert slots[key]["token"] is slots[key]["value"] is None
        expect(group.get_by_text("Основания и ограничения", exact=True)).to_be_visible()
        expect(group.get_by_role("button", name="Применить оценку")).to_have_count(0)
        expect(group.get_by_label("LTHR, уд/мин")).to_be_enabled()
    expect(_group(page, "bike")).to_contain_text("4 уд/мин")
    expect(_group(page, "run")).to_contain_text("16 уд/мин")
    expect(_group(page, "swim")).to_contain_text("пульс")
    _capture(page.locator('section[aria-labelledby="lthr-heading"]'), "refusal-1280-dark")
    assert before == {key: db.get_manual_threshold_history("lthr", key) for key in LABEL}


def test_read_failure_allows_manual_draft_and_retry_of_real_estimates(web_stack, athlete):
    _, page = athlete
    path = f"**{ROOT}/estimates"
    page.route(path, lambda route: route.fulfill(status=503, json={"detail": "unavailable"}), times=1)
    page.goto(web_stack.web_base + "/settings#thresholds", wait_until="domcontentloaded")
    alert = page.get_by_role("alert").filter(has_text="Не удалось загрузить оценки")
    expect(alert).to_be_visible()
    group = _group(page, "swim")
    field = group.get_by_label("LTHR, уд/мин")
    field.fill("151")
    expect(group.get_by_role("button", name="Сохранить LTHR")).to_be_enabled()
    with page.expect_response(path) as reply:
        alert.get_by_role("button", name="Повторить").click()
    assert reply.value.status == 200
    expect(group.get_by_role("button", name="Применить оценку")).to_be_enabled()
    expect(field).to_have_value("151")
    expect(alert).to_have_count(0)


def test_late_estimates_keep_coverage_visible(web_stack, athlete):
    _, page = athlete
    page.set_viewport_size({"width": 320, "height": 700})
    pending = []
    path = f"**{ROOT}/estimates"
    page.route(path, lambda route: pending.append(route))
    with page.expect_request(path):
        page.goto(web_stack.web_base + "/settings#coverage", wait_until="domcontentloaded")
    heading = page.locator("#coverage-heading")
    expect(heading).to_be_focused()
    expect(heading).to_be_in_viewport()
    pending[0].continue_()
    expect(_group(page, "swim")).to_contain_text("141 уд/мин")
    expect(heading).to_be_focused()
    expect(heading).to_be_in_viewport()


def test_changing_ftp_recalculates_bike_without_touching_other_disciplines(web_stack, athlete):
    db, page = athlete
    page.goto(web_stack.web_base + "/settings#thresholds", wait_until="domcontentloaded")
    section = page.locator("#thresholds")
    bike = _group(page, "bike")
    button = bike.get_by_role("button", name="Применить оценку")
    expect(button).to_be_enabled()
    history = db.get_manual_threshold_history("lthr", "bike")
    section.get_by_label("FTP, Вт").fill("300")
    with page.expect_response(f"**{ROOT}/estimates") as refresh:
        section.get_by_role("button", name="Сохранить FTP").click()
    slots = refresh.value.json()
    assert slots["bike"]["reason"] == "no_intensity"
    expect(button).to_have_count(0)
    for sport in ("run", "swim"):
        assert slots[sport]["value"] == EXPECTED[sport]
        expect(_group(page, sport).get_by_role("button", name="Применить оценку")).to_be_enabled()
    with page.expect_response(f"**{ROOT}/estimates") as restored:
        section.get_by_role("button", name="Вернуть автоматический выбор").click()
    assert restored.value.json()["bike"]["value"] == 153
    expect(button).to_be_enabled()
    assert db.get_manual_threshold_history("lthr", "bike") == history
