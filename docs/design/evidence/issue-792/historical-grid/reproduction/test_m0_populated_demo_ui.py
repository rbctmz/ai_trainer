"""M0 audit capture. Use only the seeded, isolated web_stack demo."""
import os
from pathlib import Path

from playwright.sync_api import expect
import pytest

pytestmark = pytest.mark.e2e


@pytest.mark.parametrize("width", [390, 1280])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_dashboard_sleep_and_hrv(web_stack, width, theme):
    target = Path(os.environ["AI_TRAINER_M0_FILLED_EVIDENCE"])
    target.mkdir(parents=True, exist_ok=True)
    page = web_stack.page
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(f"{web_stack.web_base}/dashboard", wait_until="domcontentloaded")
    page.evaluate("(theme) => localStorage.setItem('theme', theme)", theme)
    page.reload(wait_until="domcontentloaded")

    def capture(screen):
        expect(page.locator("html")).to_have_class(
            "dark" if theme == "dark" else "", timeout=10000
        )
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
        page.screenshot(path=target / f"{screen}--demo--{width}--{theme}.png",
                        full_page=True, animations="disabled")

    sleep = page.locator("main").locator("a[href='/sleep']")
    hrv = page.locator("main").locator("a[href='/hrv']")
    expect(sleep).to_contain_text("Последние", timeout=30000)
    expect(hrv).to_contain_text("HRV", timeout=30000)
    capture("dashboard")
    sleep.click()
    page.wait_for_url("**/sleep")
    expect(page.get_by_text("Фазы последней ночи")).to_be_visible(timeout=30000)
    expect(page.get_by_text("Длительность сна", exact=False).first).to_be_visible()
    capture("sleep")
    page.get_by_role("link", name="Обзор").last.click()
    page.wait_for_url("**/dashboard")
    hrv.click()
    page.wait_for_url("**/hrv")
    expect(page.get_by_text("RMSSD сегодня", exact=True)).to_be_visible(timeout=30000)
    expect(page.locator("main svg").filter(has=page.locator("circle")).first).to_be_visible()
    capture("hrv")
    assert not web_stack.js_errors
