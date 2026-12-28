"""Эффективный FTP и пороги ЧСС по дисциплинам на Обзоре (#887, #735)."""

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("width", [320, 390, 1280])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_manual_ftp_without_import_is_visible(web_stack, width, theme):
    page = web_stack.page.context.new_page()
    page.set_viewport_size({"width": width, "height": 844})
    page.add_init_script(f"localStorage.setItem('theme', '{theme}');")
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json={
        "has_data": False, "profile": None,
        "warnings": [{"kind": "ftp", "message": "Проверьте порог", "source_value": 255,
                      "used_value": 220, "pct": 15}],
        "effective_thresholds": {
            "ftp": {"manual_value": 255, "manual_at": None, "profile_value": None,
                    "profile_synced_at": None, "tss": {"value": 255, "source": "manual"},
                    "planning": {"value": 255, "source": "manual"},
                    "after_reset": {"tss": {"value": 220, "source": "env"},
                                    "planning": {"value": None, "source": None}}},
            "lthr": {"tss": {"value": 170, "source": "builtin_default"},
                     "planning": {"value": None, "source": None}},
        },
    }))
    if theme == "dark":
        page.route("**/api/dashboard/summary*", lambda route: route.fulfill(json={"has_data": False, "summary": None}))
    try:
        page.goto(f"{web_stack.web_base}/dashboard", wait_until="domcontentloaded")
        expect(page.get_by_text("255 Вт", exact=True)).to_be_visible(timeout=15000)
        expect(page.get_by_text("Ручное значение", exact=True)).to_be_visible()
        expect(page.get_by_text("Проверьте порог", exact=True)).to_be_visible()
        link = page.get_by_role("link", name="Настроить пороги")
        expect(link).to_have_attribute("href", "/settings#thresholds")
        assert page.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()


@pytest.mark.parametrize(
    "width,legacy,missing", [(320, False, False), (390, False, True), (1280, True, False)]
)
def test_sport_lthr_and_legacy_profile(web_stack, width, legacy, missing):
    page = web_stack.page.context.new_page()
    page.set_viewport_size({"width": width, "height": 844})
    sports = (
        None
        if legacy
        else {
            "bike": {
                "status": "valid",
                "bpm": 155.5,
                "source": "intervals_icu",
                "observed_at": "2026-12-26 09:00:00",
            },
            "run": {"status": "invalid", "bpm": None, "source": None, "observed_at": None},
            "swim": {"status": "ambiguous", "bpm": None, "source": None, "observed_at": None},
        }
    )
    if missing:
        sports["swim"] = {"status": "missing", "bpm": None, "source": None, "observed_at": None}
    profile = {
        "lthr": 155.5,
        "lthr_by_sport": sports,
        "weight_kg": None,
        "ftp": None,
        "threshold_pace_seconds_per_km": None,
        "swim_threshold_pace_seconds_per_100m": None,
        "source": "intervals_icu",
        "synced_at": None,
    }
    page.route(
        "**/api/athlete-profile*",
        lambda route: route.fulfill(
            json={
                "has_data": True,
                "profile": profile,
                "warnings": [],
                "effective_thresholds": {"ftp": {"tss": {"value": 250, "source": "profile"}}},
            }
        ),
    )
    try:
        page.goto(f"{web_stack.web_base}/dashboard", wait_until="domcontentloaded")
        expect(page.get_by_text("155.5 уд/мин", exact=True)).to_be_visible(timeout=15000)
        if legacy:
            expect(page.get_by_text("Дисциплина не указана", exact=True)).to_be_visible()
        else:
            expect(page.get_by_text("Велосипед", exact=True)).to_be_visible()
            expect(page.get_by_text("Некорректное значение", exact=True)).to_be_visible()
            expect(
                page.get_by_text("Нет данных" if missing else "Неоднозначное значение", exact=True)
            ).to_be_visible()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()


def test_full_sport_lthr_values_match_labels(web_stack):
    page = web_stack.page.context.new_page()
    page.set_viewport_size({"width": 320, "height": 844})

    def entry(bpm):
        return {
            "status": "valid",
            "bpm": bpm,
            "source": "intervals_icu",
            "observed_at": "2026-12-26 09:00:00",
        }

    profile = {
        "lthr": 155,
        "lthr_by_sport": {"bike": entry(155), "run": entry(175), "swim": entry(145.5)},
        "source": "intervals_icu",
    }
    page.route(
        "**/api/athlete-profile*",
        lambda route: route.fulfill(
            json={
                "has_data": True,
                "profile": profile,
                "warnings": [],
                "effective_thresholds": {"ftp": {"tss": {"value": 250, "source": "profile"}}},
            }
        ),
    )
    try:
        page.goto(f"{web_stack.web_base}/dashboard", wait_until="domcontentloaded")
        for sport, value in (
            ("Велосипед", "155 уд/мин"),
            ("Бег", "175 уд/мин"),
            ("Плавание", "145.5 уд/мин"),
        ):
            row = page.locator("dl > div").filter(has=page.get_by_text(sport, exact=True))
            expect(row.get_by_text(value, exact=True)).to_be_visible(timeout=15000)
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.close()
