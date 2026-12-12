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
