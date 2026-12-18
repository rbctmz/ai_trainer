"""Synthetic FTP settings interaction."""
import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.fixture
def editor(web_stack):
    page = web_stack.page.context.new_page()
    imported = {"value": 240, "source": "profile"}
    ftp = {
        "manual_value": None, "manual_at": None, "profile_value": 240,
        "profile_synced_at": None, "tss": imported, "planning": imported,
        "after_reset": {"tss": imported, "planning": imported},
    }
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(json={
        "has_data": ftp["profile_value"] is not None, "warnings": [],
        "effective_thresholds": {"ftp": ftp},
    }))
    try:
        yield page, ftp, web_stack.web_base + "/settings#thresholds"
    finally:
        page.close()


@pytest.mark.parametrize("width", [320, 390, 1280])
@pytest.mark.parametrize("theme", ["light", "dark"])
def test_threshold_settings_preview_and_save(editor, width, theme):
    page, ftp, url = editor
    page.add_init_script(f"localStorage.setItem('theme', '{theme}');")
    pending = []
    page.route("**/api/settings/thresholds/ftp*", lambda route: pending.append(route))
    page.set_viewport_size({"width": width, "height": 900})
    page.goto(url, wait_until="domcontentloaded")
    section = page.locator("#thresholds")
    field = section.get_by_label("FTP, Вт")
    expect(field).to_be_visible(timeout=20000)
    assert page.evaluate("document.documentElement.classList.contains('dark')") == (theme == "dark")
    # Pinning the imported value is a real change of source.
    field.fill("240")
    save = section.get_by_role("button", name="Сохранить FTP")
    expect(save).to_be_enabled()
    field.fill("255")
    expect(section).to_contain_text("Было 240 Вт")
    expect(section).to_contain_text("Станет 255 Вт")
    assert not pending
    with page.expect_request("**/api/settings/thresholds/ftp*"):
        save.click()
    expect(field).to_be_disabled()
    expect(section.get_by_role("button", name="Сохраняем…")).to_be_disabled()
    assert len(pending) == 1
    assert pending[0].request.post_data_json == {"value": 255}
    manual = {"value": 255, "source": "manual"}
    ftp.update(manual_value=255, tss=manual, planning=manual)
    pending[0].fulfill(json=ftp)
    expect(section.get_by_text("FTP сохранён.")).to_be_visible()
    expect(section.get_by_text("Ручное значение")).to_have_count(2)
    expect(section).to_contain_text("Нагрузка и новые планы — 240 Вт")
    field.fill("255")
    expect(save).to_be_disabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")


@pytest.mark.parametrize("status", [422, 503])
def test_invalid_and_failed_save_preserves_draft(editor, status):
    page, _, url = editor
    page.route("**/api/settings/thresholds/ftp*", lambda route: route.fulfill(status=status, json={"detail": "error"}))
    page.goto(url)
    field = page.get_by_label("FTP, Вт")
    button = page.get_by_role("button", name="Сохранить FTP")
    for value in ("", "0", "1001", "1.5", "1e2", "255.0", "бег"):
        field.fill(value)
        expect(button).to_be_disabled()
    field.fill("255")
    button.click()
    expect(page.get_by_text("Не удалось сохранить изменение. Попробуйте ещё раз.")).to_be_visible()
    expect(field).to_have_value("255")
    expect(button).to_be_enabled()


@pytest.mark.parametrize(("value", "source", "label"), [
    (220, "env", "Настройка .env"), (250, "builtin_default", "По умолчанию"),
])
def test_reset_preview_without_profile(editor, value, source, label):
    page, ftp, url = editor
    manual = {"value": 255, "source": "manual"}
    ftp.update(manual_value=255, profile_value=None, tss=manual, planning=manual, after_reset={
        "tss": {"value": value, "source": source}, "planning": {"value": None, "source": None},
    })
    page.goto(url)
    section = page.locator("#thresholds")
    expect(section).to_contain_text(f"Нагрузка — {value} Вт · {label}")
    expect(section).to_contain_text("Новые планы — без цели по FTP")
    expect(section.get_by_text("Нет данных")).to_be_visible()


def test_retry_loading_profile(editor):
    page, _, url = editor
    page.route("**/api/athlete-profile*", lambda route: route.fulfill(status=503, json={}), times=1)
    page.goto(url)
    section = page.locator("#thresholds")
    expect(section).to_contain_text("Не удалось загрузить пороги")
    section.get_by_role("button", name="Повторить").click()
    expect(section.get_by_label("FTP, Вт")).to_be_enabled()
