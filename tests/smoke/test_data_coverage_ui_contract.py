"""Static web contract for the source coverage placement (#876, was #427).

Coverage moved from «Обзор» to the settings section `/settings#coverage`:
the dashboard only links there (no summary, no coverage request), and the
single full card lives in `CoverageSection`.
"""
from pathlib import Path

import pytest


pytestmark = pytest.mark.smoke

ROOT = Path(__file__).resolve().parents[2]
DASHBOARD = ROOT / "web" / "app" / "dashboard" / "page.tsx"
SETTINGS_PAGE = ROOT / "web" / "app" / "settings" / "page.tsx"
SECTION = ROOT / "web" / "components" / "settings" / "CoverageSection.tsx"
OLD_CARD = ROOT / "web" / "components" / "sync" / "DataCoverageCard.tsx"
TYPES = ROOT / "web" / "lib" / "types.ts"


def test_dashboard_links_to_coverage_without_rendering_or_fetching_it() -> None:
    dashboard = DASHBOARD.read_text(encoding="utf-8")

    assert 'href="/settings#coverage"' in dashboard
    assert "Покрытие данных" in dashboard
    # Вариант А (#873): на «Обзоре» нет карточки, сводки и запроса покрытия.
    assert "DataCoverageCard" not in dashboard
    assert "CoverageSection" not in dashboard
    assert "/api/sync/coverage" not in dashboard


def test_settings_renders_single_coverage_section_with_anchor_heading() -> None:
    settings = SETTINGS_PAGE.read_text(encoding="utf-8")
    section = SECTION.read_text(encoding="utf-8")

    assert 'from "@/components/settings/CoverageSection"' in settings
    assert "<CoverageSection />" in settings
    # Якорь ведёт на секцию; заголовок принимает фокус перехода.
    assert 'id="coverage"' in section
    assert "tabIndex={-1}" in section
    assert "Покрытие данных" in section
    # Карточка переехала целиком: единственное место с запросом покрытия — секция.
    assert not OLD_CARD.exists()


def test_coverage_section_supports_30_and_90_days_and_explains_activity_overlap() -> None:
    source = SECTION.read_text(encoding="utf-8")

    assert 'useSWR<DataCoverageResponse>(`/api/sync/coverage?days=${days}`' in source
    assert "([30, 90] as const)" in source
    assert "Источники могут пересекаться" in source
    assert "Покрытие ежедневных сигналов" in source


def test_coverage_types_separate_activity_events_from_daily_signal_days() -> None:
    source = TYPES.read_text(encoding="utf-8")

    assert "export interface ActivityCoverage" in source
    assert "canonical_count: number;" in source
    assert "provider_link_counts: Record<SyncSource, number>;" in source
    assert "export interface DailyMetricCoverage" in source
    assert "coverage_pct: number;" in source
    assert "source_days: Record<string, number>;" in source
