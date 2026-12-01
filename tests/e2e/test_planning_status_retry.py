"""UX-50: recover from an initial failure to load the planning status."""

import os

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_planning_status_can_be_retried_after_503(web_stack):
    page = web_stack.page
    allow_status = False

    def intercept_status(route):
        if allow_status:
            route.continue_()
        else:
            route.fulfill(status=503, json={"detail": "Unavailable"})

    page.route("**/api/planning/status?demo=1", intercept_status)
    page.goto(f"{web_stack.web_base}/planning", wait_until="domcontentloaded")

    alert = page.get_by_role("alert").filter(has_text="Не удалось загрузить план")
    expect(alert).to_be_visible(timeout=15000)
    if screenshot := os.environ.get("PLANNING_STATUS_ERROR_SCREENSHOT"):
        page.screenshot(path=screenshot, full_page=True)

    allow_status = True
    with page.expect_response("**/api/planning/status?demo=1") as retry:
        page.get_by_role("button", name="Повторить").click()
    assert retry.value.status == 200
    expect(alert).to_have_count(0)
    expect(page.get_by_text("Текущий статус нагрузки", exact=True)).to_be_visible()
