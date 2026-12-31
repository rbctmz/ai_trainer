"""Настройки #876: покрытие данных в /settings#coverage (C1/P1 из брифа #873).

Гарнесс поднимает демо-режим (localStorage demo=1): покрытие читается из
демо-базы тем же fetcher'ом, что и раньше на «Обзоре». Решение владельца —
вариант А: с «Обзора» только ссылка «Покрытие данных», без сводки и без
запроса покрытия на самом «Обзоре».
"""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import expect

pytestmark = pytest.mark.e2e


def test_dashboard_link_opens_single_coverage_card_and_period_toggle(web_stack) -> None:
    page = web_stack.page
    errors_before = len(web_stack.js_errors)
    coverage_requests: list[str] = []
    page.on(
        "request",
        lambda request: coverage_requests.append(request.url)
        if "/api/sync/coverage" in request.url
        else None,
    )

    # «Обзор»: ссылка есть, карточки и запроса покрытия — нет.
    page.goto(f"{web_stack.web_base}/dashboard", wait_until="domcontentloaded")
    expect(page.get_by_role("heading", name="Обзор", exact=True)).to_be_visible()
    link = page.get_by_role("link", name="Покрытие данных")
    expect(link).to_be_visible()
    expect(page.get_by_role("heading", name="Покрытие данных", exact=True)).to_have_count(0)
    page.wait_for_timeout(500)
    assert not [u for u in coverage_requests if "/api/sync/coverage" in u], coverage_requests

    # C1: переход по ссылке — одна полная карточка под якорем #coverage.
    link.click()
    expect(page).to_have_url(re.compile(r"/settings#coverage$"))
    heading = page.get_by_role("heading", name="Покрытие данных", exact=True)
    expect(heading).to_have_count(1)
    expect(heading).to_be_visible()
    expect(heading).to_be_focused()
    # Other settings can also describe their own 30-day observation window.
    coverage = page.get_by_role("region", name="Покрытие данных", exact=True)
    expect(coverage.get_by_text("Покрытие ежедневных сигналов", exact=True)).to_be_visible()
    expect(coverage.get_by_text(re.compile(r"за 30 дней"))).to_be_visible()
    # P1/D1: демо-режим читает покрытие из демо-базы (?demo=1).
    expect(coverage.get_by_text(re.compile(r"за 90 дней"))).to_have_count(0)

    # Переключение периода 30↔90 обращается к тому же эндпоинту с новым окном.
    coverage.get_by_role("button", name="90 дней").click()
    expect(coverage.get_by_text(re.compile(r"за 90 дней"))).to_be_visible()
    coverage.get_by_role("button", name="30 дней").click()
    expect(coverage.get_by_text(re.compile(r"за 30 дней"))).to_be_visible()
    assert any("days=90" in u and "demo=1" in u for u in coverage_requests), coverage_requests
    assert any("days=30" in u and "demo=1" in u for u in coverage_requests), coverage_requests

    # Узкая ширина: нет горизонтального переполнения.
    page.set_viewport_size({"width": 390, "height": 844})
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth")
    page.set_viewport_size({"width": 1280, "height": 900})

    new_errors = web_stack.js_errors[errors_before:]
    assert not [e for e in new_errors if "hydrat" in e.lower()], new_errors
