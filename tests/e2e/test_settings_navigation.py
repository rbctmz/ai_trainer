"""Настройки #874: вход шестерёнкой и секция подключений (N1/P1/P2/D1 из брифа #873).

Гарнесс поднимает демо-режим (localStorage demo=1): секция подключений в демо
не запрашивает провайдеров и поясняет ограничение. Снятие демо-флага открывает
реальный `/api/sync/providers` — в гарнессе источники не настроены.
"""

from __future__ import annotations

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def _open_settings(page, web_stack) -> None:
    page.goto(f"{web_stack.web_base}/today", wait_until="domcontentloaded")
    page.get_by_role("link", name="Настройки").click()
    expect(page.get_by_role("heading", name="Настройки", exact=True)).to_be_visible()


def test_settings_entry_demo_explanation_and_navigation(web_stack) -> None:
    page = web_stack.page

    # N1/D1: вход с «Сегодня», демо-объяснение вместо запроса провайдеров.
    _open_settings(page, web_stack)
    expect(page.get_by_text("Подключения и синхронизация", exact=True)).to_be_visible()
    expect(page.get_by_text("демо-режиме запрос не выполняется", exact=False)).to_be_visible()
    expect(page.get_by_text("Настроен", exact=True)).to_have_count(0)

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
    # Гарнесс ставит demo=1 init-скриптом контекста при каждой навигации.
    # Page-level init-скрипт, зарегистрированный позже, снимает флаг после
    # него на каждой загрузке — так секция читает реальный /api/sync/providers.
    page.add_init_script("localStorage.removeItem('demo')")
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
