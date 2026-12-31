"""End-to-end FTP changes against the disposable demo database (#887)."""
from __future__ import annotations

import pytest
from playwright.sync_api import expect

from data.database import Database

pytestmark = pytest.mark.e2e


def test_manual_ftp_survives_import_then_resets_from_dashboard(web_stack):
    page = web_stack.page
    base = web_stack.web_base
    profile_url = f"{web_stack.api_base}/api/athlete-profile"
    db = Database(str(web_stack.tmp_dir / "demo.db"))
    db.save_athlete_profile({"ftp": 245, "source": "intervals_icu"})
    other = page.request.get(profile_url).json()["effective_thresholds"]["ftp"]
    writes = []

    def track(request):
        if "/api/settings/thresholds/" in request.url and request.method != "GET":
            writes.append((request.method, request.url, request.post_data))

    page.on("request", track)
    page.set_viewport_size({"width": 390, "height": 844})
    page.goto(f"{base}/settings#thresholds", wait_until="domcontentloaded")
    section = page.locator("#thresholds")
    field = section.get_by_label("FTP, Вт")
    expect(field).to_be_visible(timeout=30000)
    field.fill("300")
    assert not writes
    save = section.get_by_role("button", name="Сохранить FTP")
    save.focus()
    with page.expect_response(lambda r: r.request.method == "PUT" and "/thresholds/ftp" in r.url) as reply:
        page.keyboard.press("Enter")
    assert reply.value.status == 200
    reset = section.get_by_role("button", name="Вернуть автоматический выбор")
    expect(reset).to_be_visible()

    # Simulate the next import while the manual threshold is active.
    db.save_athlete_profile({"ftp": 255, "source": "intervals_icu"})
    page.goto(f"{base}/dashboard", wait_until="domcontentloaded")
    link = page.locator('a[href="/settings#thresholds"]')
    expect(link).to_be_visible(timeout=30000)
    expect(page.get_by_text("300 Вт", exact=True)).to_be_visible()
    link.click()
    expect(section.get_by_role("heading", name="Тренировки и пороги")).to_be_focused()
    expect(section).to_contain_text("255")
    reset.focus()
    with page.expect_response(lambda r: r.request.method == "POST" and "/thresholds/ftp/reset" in r.url) as reply:
        page.keyboard.press("Enter")
    assert reply.value.status == 200
    ftp = page.request.get(profile_url + "?demo=1").json()["effective_thresholds"]["ftp"]
    assert ftp["tss"] == ftp["planning"] == {"value": 255, "source": "profile"}
    assert page.request.get(profile_url).json()["effective_thresholds"]["ftp"] == other
    assert [w[0] for w in writes] == ["PUT", "POST"]
    assert all("demo=1" in w[1] for w in writes)
    assert not writes[1][2]
    assert not web_stack.js_errors
    assert not web_stack.http_errors


@pytest.fixture
def anchor_page(web_stack):
    page = web_stack.page.context.new_page()
    page.set_viewport_size({"width": 320, "height": 700})
    try:
        yield page
    finally:
        page.close()


def test_heading_stays_in_view_when_coverage_arrives_late(web_stack, anchor_page):
    page = anchor_page
    pending = []
    page.route("**/api/sync/coverage*", lambda route: pending.append(route))
    page.goto(web_stack.web_base + "/dashboard", wait_until="domcontentloaded")
    with page.expect_request("**/api/sync/coverage*"):
        page.locator('a[href="/settings#thresholds"]').click()
    heading = page.locator("#thresholds-heading")
    expect(heading).to_be_focused()
    expect(page.get_by_label("FTP, Вт")).to_be_visible()
    expect(heading).to_be_in_viewport()
    pending[0].continue_()
    expect(page.get_by_text("Покрытие ежедневных сигналов", exact=True)).to_be_visible(timeout=15000)
    expect(heading).to_be_focused()
    expect(heading).to_be_in_viewport()


def test_coverage_heading_stays_in_view_when_ftp_arrives_late(web_stack, anchor_page):
    page = anchor_page
    pending = []
    page.route("**/api/athlete-profile*", lambda route: pending.append(route))
    with page.expect_request("**/api/athlete-profile*"):
        page.goto(web_stack.web_base + "/settings#coverage", wait_until="domcontentloaded")
    heading = page.locator("#coverage-heading")
    expect(heading).to_be_focused()
    expect(page.get_by_text("Покрытие ежедневных сигналов", exact=True)).to_be_visible(timeout=15000)
    expect(heading).to_be_in_viewport()
    pending[0].continue_()
    expect(page.get_by_label("FTP, Вт")).to_be_visible()
    expect(heading).to_be_focused()
    expect(heading).to_be_in_viewport()
