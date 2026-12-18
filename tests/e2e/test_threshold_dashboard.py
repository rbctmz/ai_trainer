"""Карточка эффективного FTP на Обзоре (#887)."""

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
