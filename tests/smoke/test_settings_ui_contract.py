"""Статические гейты #874: гидратация ConnectionsSection и мобильная навигация.

Регрессии ревью PR #877:
- `ConnectionsSection` читал localStorage во время рендера → hydration mismatch
  в демо-режиме (сервер и клиент рисовали разные ветки).
- Шестерёнка в Nav при неизменной однорядной вёрстке переполняла бар на узких
  экранах; прототип #873 решает это двухрядной навигацией ниже 720 px.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytestmark = pytest.mark.smoke

ROOT = Path(__file__).resolve().parents[2]
NAV = ROOT / "web" / "components" / "Nav.tsx"
CONNECTIONS = ROOT / "web" / "components" / "settings" / "ConnectionsSection.tsx"


def test_connections_section_reads_demo_after_mount_only() -> None:
    source = CONNECTIONS.read_text(encoding="utf-8")

    # Tri-state: неизвестно до монтирования, сервер и первый клиентский рендер
    # совпадают (ветка загрузки), localStorage читается только в эффекте.
    assert "useState<boolean | null>(null)" in source
    assert "setDemo(isDemo())" in source
    assert "const demo = isDemo()" not in source
    # Запрос провайдеров не выполняется, пока демо-статус неизвестен или истинен.
    assert 'demo === false ? "/api/sync/providers" : null' in source


def test_nav_wraps_below_720px_instead_of_scrolling() -> None:
    source = NAV.read_text(encoding="utf-8")

    assert 'href="/settings"' in source
    assert "max-[720px]:order-3" in source
    assert "max-[720px]:basis-full" in source
    assert "overflow-x-auto" not in source


BANNER = ROOT / "web" / "components" / "BackupStatusBanner.tsx"
SETTINGS_PAGE = ROOT / "web" / "app" / "settings" / "page.tsx"


def test_backup_strip_is_hidden_inside_settings_itself() -> None:
    """#873-3: полные карточки не дублируются строкой-предупреждением на той же странице."""
    banner = BANNER.read_text(encoding="utf-8")

    assert 'startsWith("/settings")' in banner


def test_settings_page_places_backups_before_coverage() -> None:
    """#873-1: асинхронная загрузка покрытия не должна сдвигать уже
    сфокусированный заголовок копий за экран при переходе по якорю."""
    page = SETTINGS_PAGE.read_text(encoding="utf-8")

    assert page.index("<BackupsSection />") < page.index("<CoverageSection />")


CONNECTIONS = ROOT / "web" / "components" / "settings" / "ConnectionsSection.tsx"


def test_connections_section_guards_incomplete_payloads() -> None:
    """#873-P2: неполный ответ провайдеров не роняет страницу и не выдаёт
    неизвестное состояние за отрицательное."""
    source = CONNECTIONS.read_text(encoding="utf-8")

    assert "Array.isArray(data?.providers)" in source
    assert "provider.configured === false" in source
    assert "Состояние неизвестно" in source
