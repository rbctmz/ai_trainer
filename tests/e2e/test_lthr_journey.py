"""M7. Real HTTP, a synthetic profile and a disposable demo database."""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import expect

from data.database import Database
from services.intervals_icu import normalize_athlete_profile

pytestmark = pytest.mark.e2e


def _import(db: Database, run: int) -> None:
    raw = {"sportSettings": [
        {"types": ["Ride"], "eFTPSupported": True, "ftp": 235, "lthr": 155},
        {"types": ["Run"], "lthr": run},
        {"types": ["Swim"], "lthr": 145},
    ]}
    db.save_athlete_profile({**normalize_athlete_profile(raw), "source": "intervals_icu"})


def _assert_fits(page):
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("theme", ["light", "dark"])
@pytest.mark.parametrize("width", [320, 390, 1280])
def test_manual_run_survives_import_and_resets_to_latest(web_stack, width, theme):
    db = Database(str(web_stack.tmp_dir / "demo.db"))
    _import(db, 175)
    page = web_stack.page.context.new_page()
    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f"localStorage.setItem('theme', '{theme}');")
    writes, errors = [], []
    page.on("pageerror", lambda exc: errors.append(str(exc)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
    page.on("response", lambda r: errors.append(r.status) if r.status >= 400 else None)

    def record(req):
        if "/settings/thresholds/" in req.url and req.method != "GET":
            writes.append((req.method, req.url, req.post_data))

    page.on("request", record)
    base = web_stack.web_base
    profile_url = f"{web_stack.api_base}/api/athlete-profile"
    other = page.request.get(profile_url).json()["effective_thresholds"]
    try:
        page.goto(f"{base}/settings#thresholds", wait_until="domcontentloaded")
        group = page.get_by_role("group", name="Бег", exact=True)
        expect(group).to_contain_text("175 уд/мин", timeout=30000)
        assert page.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark")
        bike = page.get_by_role("group", name="Велосипед", exact=True)
        bike.get_by_label("LTHR, уд/мин").fill("157")
        field = group.get_by_label("LTHR, уд/мин")
        field.fill("185")
        expect(group).to_contain_text("185 уд/мин")
        _assert_fits(page)
        assert not writes
        page.keyboard.press("Tab")
        expect(group.get_by_role("button", name="Сохранить LTHR")).to_be_focused()
        with page.expect_response("**/thresholds/lthr/run?demo=1") as save:
            page.keyboard.press("Enter")
        assert save.value.status == 200 and save.value.json()["manual_value"] == 185
        expect(group.get_by_text("Порог сохранён.")).to_be_visible()
        expect(bike.get_by_label("LTHR, уд/мин")).to_have_value("157")
        expect(group).to_contain_text("После сброса")
        _assert_fits(page)

        _import(db, 180)
        page.goto(f"{base}/dashboard", wait_until="domcontentloaded")
        card = page.get_by_text("Порог ЧСС для нагрузки (LTHR)", exact=True).locator("..")
        for value in ("155 уд/мин", "185 уд/мин", "145 уд/мин", "Ручное значение"):
            expect(card).to_contain_text(value, timeout=30000)
        _assert_fits(page)
        page.get_by_role("link", name="Настроить пороги").click()
        expect(page.locator("#thresholds-heading")).to_be_focused()
        expect(group).to_contain_text("180 уд/мин")
        expect(group).to_contain_text("185 уд/мин")
        expect(group).not_to_contain_text("175 уд/мин")
        _assert_fits(page)
        reset = group.get_by_role("button", name="Вернуть автоматический выбор")
        reset.focus()
        with page.expect_response("**/thresholds/lthr/run/reset?demo=1") as reply:
            page.keyboard.press("Enter")
        assert reply.value.status == 200
        expect(group).to_contain_text("Автоматический выбор восстановлен.")
        expect(group).not_to_contain_text("185 уд/мин")
        assert [w[0] for w in writes] == ["PUT", "POST"]
        assert json.loads(writes[0][2]) == {"value": 185} and not writes[1][2]
        final = page.request.get(profile_url + "?demo=1").json()["effective_thresholds"]
        for sport, bpm in (("bike", 155), ("run", 180), ("swim", 145)):
            slot = final["lthr_by_sport"][sport]
            assert slot["tss"] == slot["planning"] == {"value": bpm, "source": "profile"}
        assert final["ftp"]["tss"] == {"value": 235, "source": "profile"}
        assert page.request.get(profile_url).json()["effective_thresholds"] == other
        assert not errors
    finally:
        page.close()
