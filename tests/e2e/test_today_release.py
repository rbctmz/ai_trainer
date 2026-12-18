"""One daily view on isolated browser fixtures for #792."""
import json
import os
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


@pytest.fixture
def today(web_stack):
    page = web_stack.page
    payload = json.loads((Path(__file__).parent / "fixtures/today_preview/ordinary.json").read_text())
    page.route("**/api/today?demo=1", lambda route: route.fulfill(json=payload))
    try:
        yield page, payload, web_stack.web_base + "/today"
    finally:
        page.unroute("**/api/today?demo=1")


def capture(page, name):
    if folder := os.getenv("TODAY_UI_SCREENSHOTS"):
        Path(folder).mkdir(parents=True, exist_ok=True)
        page.screenshot(path=Path(folder) / f"{name}.png", full_page=True)


@pytest.mark.parametrize("status,score,label,width,theme", [
    ("strong", 82, "Готов к работе", 390, "dark"),
    ("limited", 50, "Ограниченная готовность", 1280, "light"),
])
def test_readiness_and_independent_sessions(today, status, score, label, width, theme):
    page, payload, url = today
    page.set_viewport_size({"width": width, "height": 900})
    page.add_init_script(f"localStorage.setItem('theme','{theme}')")
    payload["readiness"].update(status=status, score=score)
    story = payload["decision_story"]
    story["evidence"][1].update(status=status, freshness="unknown")
    why = "Недостаточно свежих данных о восстановлении (confidence 0.20 < 0.5) — детектор молчит."
    for field in ("next_action", "interpretation", "recommendation"):
        story[field]["summary"] = why
    story["next_action"]["kind"] = "sync_or_wait"
    payload["session"].update(name="Плавание", sport_label="плавание", duration_minutes=20,
                              tss=35, sessions=[
        dict(kind="single", sport_label="плавание", name="Техника", total_tss=15),
        dict(kind="single", sport_label="бег", name="Пробежка", total_tss=20),
    ])
    page.goto(url)
    summary = page.get_by_role("region", name="Сводка на сегодня")
    expect(page.get_by_role("region", name="Состояние сегодня")).to_contain_text(label)
    summary.get_by_text("Объяснение решения").press("Enter")
    expect(summary.get_by_text(label, exact=True)).to_be_visible(timeout=2000)
    expect(summary).to_contain_text("Тренировки автоплана · 35 TSS")
    assert "20 мин" not in summary.inner_text()
    assert "confidence" not in summary.inner_text() and "детектор" not in summary.inner_text()
    assert "15 TSS" in summary.inner_text() and "20 TSS" in summary.inner_text()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    capture(page, f"today-{width}-{theme}")


def test_backup_warning_line_links_to_settings_copies(today):
    from tests.e2e.test_backup_status_ui import payload as local
    from tests.e2e.test_cloud_backup_status_ui import payload as cloud

    page, _, url = today
    local_data = local("ready")
    cloud_data = cloud("stale")
    page.route("**/api/backup/status*", lambda route: route.fulfill(json=local_data))
    page.route("**/api/backup/cloud/status*", lambda route: route.fulfill(json=cloud_data))
    try:
        # Дождаться обеих карточек до проверки отсутствия строки на «Сегодня».
        page.goto(url.replace("/today", "/settings#backups"))
        expect(page.get_by_test_id("backup-status")).to_contain_text("Резервная копия проверена.")
        expect(page.get_by_test_id("cloud-backup-status")).to_contain_text("Чтение из облака проверено")
        page.get_by_role("link", name="Сегодня", exact=True).click()
        expect(page.get_by_role("region", name="Состояние сегодня")).to_be_visible()
        strip = page.get_by_test_id("backup-status-strip")
        expect(strip).to_have_count(0)
        expect(page.get_by_test_id("backup-status")).to_have_count(0)
        expect(page.get_by_test_id("cloud-backup-status")).to_have_count(0)
        capture(page, "today-cloud-stale")

        local_data.update(reason_code="backup_retention_failed")
        cloud_data.update(cloud("ready"))
        page.evaluate("window.dispatchEvent(new Event('backup-status-changed'))")
        page.get_by_role("link", name="Настройки", exact=True).click()
        expect(page.get_by_test_id("backup-status")).to_contain_text("автоматически")
        expect(page.get_by_test_id("cloud-backup-status")).to_contain_text("Облачная копия проверена.")
        page.get_by_role("link", name="Сегодня", exact=True).click()
        expect(page.get_by_role("region", name="Состояние сегодня")).to_be_visible()
        expect(strip).to_have_count(0)

        local_data.update(reason_code="backup_reset_pins_unknown")
        cloud_data.update(drill_warning="cloud_drill_failed")
        page.evaluate("window.dispatchEvent(new Event('backup-status-changed'))")
        # Обе причины видны одной компактной строкой; повтора на рабочем экране нет.
        strip = page.get_by_test_id("backup-status-strip")
        expect(strip).to_contain_text("Очистка копий приостановлена")
        expect(strip).to_contain_text("Проверка восстановления не завершена")
        expect(page.get_by_role("button", name="Повторить проверку резервной копии")).to_have_count(0)
        strip.click()
        expect(page.get_by_test_id("backup-status")).to_be_visible()
        expect(page.get_by_role("button", name="Повторить проверку резервной копии")).to_be_visible()
        page.get_by_role("link", name="Сегодня", exact=True).click()
        expect(strip).to_be_visible()
        local_data.update(local("ready"))
        cloud_data.update(cloud("ready"))
        page.evaluate("window.dispatchEvent(new Event('backup-status-changed'))")
        expect(strip).to_have_count(0)
    finally:
        page.unroute("**/api/backup/status*")
        page.unroute("**/api/backup/cloud/status*")


def test_today_confirms_only_selected_activity(web_stack):
    from datetime import date

    from data.database import Database
    from models.planning_checkpoints import build_planning_checkpoint
    from tests.planning_fixtures import seed_checkpoint
    from tests.smoke._planning_cycle_regressions import plan

    page = web_stack.page
    page = page.context.new_page()
    page.set_viewport_size({"width": 390, "height": 900})
    db = Database(str(web_stack.tmp_dir / "demo.db"))
    db.clear_all_data()
    day = page.request.get(web_stack.api_base + "/api/planning/cycles/current?demo=1").json()["athlete_day"]
    seed_checkpoint(db, build_planning_checkpoint(plan(date.fromisoformat(day))))
    db.save_activities([{
        "date": day, "activity_id": key, "sport": "running", "activity_name": name,
        "duration_minutes": duration, "tss": duration,
    } for key, name, duration in (("one", "Утренний бег", 25), ("two", "Вечерний бег", 40))])
    page.goto(web_stack.web_base)
    page.evaluate("localStorage.setItem('theme','dark')")
    page.goto(web_stack.web_base + "/today")
    confirm = page.get_by_role("button", name="Подтвердить связь", exact=True)
    expect(confirm).to_be_disabled(timeout=3500)
    page.get_by_role("checkbox", name="Вечерний бег").check()
    expect(confirm).to_be_enabled()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    capture(page, "choose-390-dark")
    db.save_activities([{"date": day, "activity_id": "extra", "sport": "running",
                         "activity_name": "Утренний бег", "duration_minutes": 25, "tss": 25}])
    with page.expect_response("**/reconciliation/matches?demo=1") as stale:
        confirm.press("Enter")
    assert stale.value.status == 409
    expect(page.get_by_text("План или записи изменились.", exact=False)).to_be_visible()
    expect(page.get_by_role("checkbox", name="Запись extra")).to_be_visible()
    expect(page.get_by_role("checkbox", name="Запись one")).to_be_visible()
    expect(confirm).to_be_disabled()
    assert not db.get_latest_plan_actual_matches(start_date=day, end_date=day)

    page.set_viewport_size({"width": 1280, "height": 900})
    page.evaluate("localStorage.setItem('theme','light')")
    page.reload()
    expect(confirm).to_be_disabled()
    page.get_by_role("checkbox", name="Вечерний бег").check()
    capture(page, "choose-1280-light")
    with page.expect_response("**/reconciliation/matches?demo=1") as saved:
        confirm.press("Enter")
    assert saved.value.ok, saved.value.text()
    assert saved.value.request.post_data_json["activity_ids"] == ["two"]
    expect(page.get_by_text("Связь с тренировкой подтверждена.", exact=True)).to_be_visible()
    expect(confirm).to_have_count(0)
    expect(page.get_by_text("✓ Выполнено", exact=True)).to_be_visible()
    assert page.url.endswith("/today")
    (stored,) = db.get_latest_plan_actual_matches(start_date=day, end_date=day)
    assert stored["actual_activity_ids"] == ["two"] and stored["revision"] == 1
    page.close()
