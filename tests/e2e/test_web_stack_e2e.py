"""Сквозной smoke-сценарий основного web-стека (этап 1 E2E).

Один пользовательский маршрут подтверждает, что приложение запускается, работает
на изолированных демонстрационных данных и основные страницы открываются без
ошибок: «Обзор» → «Сегодня» → «План» через основное меню. Зависание в загрузке и
необработанные console/pageerror — падение теста.

Харнесс (запуск FastAPI/Next.js на временных данных, артефакты падений) —
в ``tests/e2e/conftest.py``.

Запуск (одна команда)::

    python -m pytest -m e2e tests/e2e -q

Локальные требования: установлены зависимости ``web/node_modules`` и
``playwright install chromium``.
"""

from __future__ import annotations

import re

import pytest

pytestmark = pytest.mark.e2e

def test_main_user_journey(web_stack) -> None:
    page = web_stack.page

    try:
        # --- «Обзор»: заголовок, данные загружены, не зависли в skeleton/error ---
        page.goto(f"{web_stack.web_base}/dashboard", wait_until="domcontentloaded")
        page.locator("h1", has_text="Обзор").wait_for(state="visible", timeout=60_000)
        date_chip = page.locator("header span").first
        date_chip.wait_for(state="visible", timeout=60_000)
        assert date_chip.inner_text().strip(), "данные дашборда не загрузились (нет summary.today.date)"
        assert page.get_by_text("Не удалось загрузить данные").count() == 0, (
            "дашборд показывает ошибку загрузки данных"
        )

        # --- Навигация по основному меню: «Сегодня» ---
        page.locator("nav").get_by_role("link", name="Сегодня").click()
        page.wait_for_url("**/today", timeout=60_000)
        today_h1 = page.locator("h1").first
        today_h1.wait_for(state="visible", timeout=60_000)
        assert today_h1.inner_text().strip() == "Сегодня", (
            f"«Сегодня» в неожиданном состоянии: {today_h1.inner_text()!r}"
        )

        # --- Навигация по основному меню: «План» ---
        # Скоуп nav: на дашборде может быть вторая ссылка-подстрока «Открыть план»,
        # строгий локатор по имени упал бы на двух совпадениях.
        page.locator("nav").get_by_role("link", name="План").click()
        page.wait_for_url("**/planning", timeout=60_000)
        page.locator("h1", has_text="Планирование").wait_for(state="visible", timeout=60_000)
        # «Планирование» рендерится и в loading-ветке; маркер загрузки — блок
        # «Текущий статус нагрузки», существующий только после /api/planning/status.
        page.get_by_text("Текущий статус нагрузки").wait_for(state="visible", timeout=60_000)

        # --- Необработанные ошибки страницы/консоли — падение ---
        assert not web_stack.js_errors, "Ошибки браузера во время сценария:\n" + "\n".join(
            web_stack.js_errors
        )
    except Exception:
        web_stack.capture_failure()
        raise


def test_dashboard_submits_incremental_and_explicit_reload(web_stack) -> None:
    page = web_stack.page
    provider_route = re.compile(r"/api/sync/providers(?:\?.*)?$")
    sync_route = re.compile(r"/api/sync(?:\?.*)?$")
    requests = []

    def configured_provider(route):
        route.fulfill(json={
            "recommended_source": "intervals",
            "providers": [{
                "source": "intervals",
                "label": "Intervals.icu",
                "configured": True,
                "description": "Synthetic provider",
            }],
        })

    def sync_success(route):
        if route.request.method != "POST":
            route.fallback()
            return
        requests.append(route.request.post_data_json)
        route.fulfill(json={"sync_state": "succeeded", "source": "intervals"})

    def is_sync_submission(response):
        return response.request.method == "POST" and sync_route.search(response.url) is not None

    page.route(provider_route, configured_provider)
    page.route(sync_route, sync_success)
    try:
        page.goto(f"{web_stack.web_base}/dashboard")
        page.get_by_text("Синхронизация: подробнее и полная перезагрузка").click()
        details = page.locator("details").filter(has_text="Синхронизация: подробнее")
        period = details.get_by_role("combobox", name="Период синхронизации")
        assert period.input_value() == ""

        with page.expect_response(is_sync_submission) as incremental:
            details.get_by_role("button", name="Синхронизировать Intervals.icu").click()
        assert incremental.value.ok
        details.get_by_text("Синхронизация Intervals.icu завершена").wait_for()

        period.select_option("30")
        with page.expect_response(is_sync_submission) as full_reload:
            details.get_by_role("button", name="Перезагрузить 30 дн.").click()
        assert full_reload.value.ok
        assert requests == [{"source": "intervals"}, {"source": "intervals", "days": 30}]
    finally:
        page.unroute(provider_route, configured_provider)
        page.unroute(sync_route, sync_success)
