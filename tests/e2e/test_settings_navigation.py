"""Настройки #874: вход шестерёнкой и секция подключений (N1/P1/P2/D1 из брифа #873).

Гарнесс поднимает демо-режим (localStorage demo=1): секция подключений в демо
не запрашивает провайдеров и поясняет ограничение. Снятие демо-флага открывает
реальный `/api/sync/providers` — в гарнессе источники не настроены.
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _disable_demo(page) -> None:
    """Гарнесс ставит demo=1 init-скриптом контекста при каждой навигации;
    page-level скрипт, зарегистрированный позже, снимает флаг после него."""
    page.add_init_script("localStorage.removeItem('demo')")


def _open_settings(page, web_stack) -> None:
    page.goto(f"{web_stack.web_base}/today", wait_until="domcontentloaded")
    page.get_by_role("link", name="Настройки", exact=True).click()
    expect(page.get_by_role("heading", name="Настройки", exact=True)).to_be_visible()


def test_settings_entry_demo_explanation_and_navigation(web_stack) -> None:
    page = web_stack.page
    errors_before = len(web_stack.js_errors)

    # N1/D1: вход с «Сегодня», демо-объяснение вместо запроса провайдеров.
    _open_settings(page, web_stack)
    expect(page.get_by_text("Подключения и синхронизация", exact=True)).to_be_visible()
    expect(page.get_by_text("демо-режиме запрос не выполняется", exact=False)).to_be_visible()
    expect(page.get_by_text("Настроен", exact=True)).to_have_count(0)
    # Регрессия #877: чтение localStorage во время рендера давало hydration mismatch.
    new_errors = web_stack.js_errors[errors_before:]
    assert not [e for e in new_errors if "hydrat" in e.lower()], new_errors
    # Регрессия #875-3: глобальная строка не дублируется на самой странице Настроек.
    expect(page.get_by_test_id("backup-status-strip")).to_have_count(0)

    # Прямой URL + обновление страницы.
    page.goto(f"{web_stack.web_base}/settings", wait_until="domcontentloaded")
    expect(page.get_by_role("heading", name="Настройки", exact=True)).to_be_visible()
    page.reload(wait_until="domcontentloaded")
    expect(page.get_by_role("heading", name="Настройки", exact=True)).to_be_visible()

    # Возврат в главные разделы.
    page.get_by_role("link", name="Обзор", exact=True).click()
    expect(page.get_by_role("heading", name="Обзор", exact=True)).to_be_visible()


def test_settings_connections_without_demo(web_stack) -> None:
    page = web_stack.page
    page.goto(f"{web_stack.web_base}/settings", wait_until="domcontentloaded")
    _disable_demo(page)
    page.reload(wait_until="domcontentloaded")

    # P1: в гарнессе ни один источник не настроен; рекомендация не маскирует это.
    expect(page.get_by_text("Intervals.icu", exact=True)).to_be_visible(timeout=60_000)
    expect(page.get_by_text("Garmin Connect", exact=True)).to_be_visible()
    expect(page.get_by_text("Не настроен", exact=True)).to_have_count(2)
    expect(page.get_by_text("Настроен", exact=True)).to_have_count(0)
    expect(page.get_by_text("Рекомендуемый источник", exact=True)).to_have_count(1)

    # N1 при узкой ширине: нет горизонтального переполнения.
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1280, "height": 900})


@pytest.mark.parametrize('width', [320, 390, 1280])
def test_settings_gear_and_primary_links_fit_viewport(web_stack, width) -> None:
    """Регрессия #877: шестерёнка не должна уезжать за край на узких экранах,
    а навигация ниже 720 px — двухрядная (прототип #873), без overflow-x."""
    page = web_stack.page
    page.set_viewport_size({"width": width, "height": 844})
    try:
        page.goto(f"{web_stack.web_base}/today", wait_until="domcontentloaded")
        gear = page.get_by_role("link", name="Настройки")
        expect(gear).to_be_visible()
        box = gear.bounding_box()
        assert box is not None
        assert box["x"] >= 0 and box["x"] + box["width"] <= width + 1, box
        coach = page.get_by_role("link", name="Коуч", exact=True)
        coach_box = coach.bounding_box()
        assert coach_box is not None
        assert coach_box["x"] >= 0 and coach_box["x"] + coach_box["width"] <= width + 1, coach_box
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    finally:
        page.set_viewport_size({"width": 1280, "height": 900})


def _providers_route(page, payload, *, status=200):
    def handler(route):
        route.fulfill(
            status=status,
            content_type="application/json",
            body=json.dumps(payload),
        )

    page.route("**/api/sync/providers*", handler)
    return handler


def _assert_other_sections_available(page) -> None:
    expect(page.get_by_role("heading", name="Резервные копии", exact=True)).to_be_visible()
    expect(page.get_by_role("heading", name="Покрытие данных", exact=True)).to_be_visible()


def test_settings_connections_missing_providers_list_is_isolated(web_stack) -> None:
    """Регрессия #873-P2: ответ без массива providers не должен ронять страницу;
    ошибка ограничивается секцией подключений, остальные разделы доступны."""
    page = web_stack.page
    errors_before = len(web_stack.js_errors)
    handler = _providers_route(page, {"recommended_source": "intervals"})
    try:
        page.goto(f"{web_stack.web_base}/settings", wait_until="domcontentloaded")
        _disable_demo(page)
        page.reload(wait_until="domcontentloaded")

        expect(page.get_by_text("Не удалось проверить настройки источников", exact=False)).to_be_visible()
        expect(page.get_by_text("Не настроен", exact=True)).to_have_count(0)
        _assert_other_sections_available(page)
        evidence = Path(__file__).resolve().parents[2] / "docs/design/evidence/issue-873"
        evidence.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(evidence / "providers-no-list.png"), full_page=True)
        new_errors = web_stack.js_errors[errors_before:]
        assert not [e for e in new_errors if "TypeError" in e], new_errors
    finally:
        page.unroute("**/api/sync/providers*", handler)


def test_settings_connections_missing_configured_flag_is_unknown(web_stack) -> None:
    """Регрессия #873-P2: отсутствие поля configured — неизвестное состояние,
    а не ложное «Не настроен»; явный false остаётся честным отрицанием."""
    page = web_stack.page
    payload = {
        "recommended_source": "intervals",
        "providers": [
            {"source": "intervals", "label": "Intervals.icu", "description": "", "connection": None},
            {"source": "garmin", "label": "Garmin Connect", "description": "", "configured": False, "connection": None},
        ],
    }
    handler = _providers_route(page, payload)
    try:
        page.goto(f"{web_stack.web_base}/settings", wait_until="domcontentloaded")
        _disable_demo(page)
        page.reload(wait_until="domcontentloaded")

        expect(page.get_by_text("Intervals.icu", exact=True)).to_be_visible(timeout=60_000)
        expect(page.get_by_text("Состояние неизвестно", exact=True)).to_have_count(1)
        expect(page.get_by_text("Не настроен", exact=True)).to_have_count(1)
        expect(page.get_by_text("Настроен", exact=True)).to_have_count(0)
        _assert_other_sections_available(page)
        evidence = Path(__file__).resolve().parents[2] / "docs/design/evidence/issue-873"
        evidence.mkdir(parents=True, exist_ok=True)
        page.screenshot(path=str(evidence / "providers-no-flag.png"), full_page=True)
    finally:
        page.unroute("**/api/sync/providers*", handler)


def test_settings_connections_http_error_is_isolated(web_stack) -> None:
    """Контроль #873-P2: HTTP 503 от провайдеров — предупреждение в секции,
    остальные разделы доступны, ложных отрицательных статусов нет."""
    page = web_stack.page
    handler = _providers_route(page, {}, status=503)
    try:
        page.goto(f"{web_stack.web_base}/settings", wait_until="domcontentloaded")
        _disable_demo(page)
        page.reload(wait_until="domcontentloaded")

        expect(page.get_by_text("Не удалось проверить настройки источников", exact=False)).to_be_visible()
        expect(page.get_by_text("Не настроен", exact=True)).to_have_count(0)
        _assert_other_sections_available(page)
    finally:
        page.unroute("**/api/sync/providers*", handler)
