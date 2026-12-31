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
