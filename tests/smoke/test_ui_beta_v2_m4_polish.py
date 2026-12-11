"""BDD gates for UI beta v2 M4 (#268): dev-tools discoverability + trust/accessibility.

Covers: dev-only badge/menu gated by the build-time flag (with README docs),
adherence not calling today's unmatched planned session «Пропущено», keyboard-
accessible InfoTip, and user-facing microcopy without stray English labels.
"""
from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path

import pytest

from models.adherence_ribbon import build_adherence_ribbon


pytestmark = pytest.mark.smoke
REPO_ROOT = Path(__file__).resolve().parents[2]
NAV = REPO_ROOT / "web/components/Nav.tsx"
TOOLTIP = REPO_ROOT / "web/components/ui/Tooltip.tsx"
BUILDER = REPO_ROOT / "web/components/planning/PlanBuilder.tsx"
ENTRYLOAD = REPO_ROOT / "web/components/planning/EntryLoad.tsx"
ADHERENCE_LIB = REPO_ROOT / "web/lib/adherence.ts"
TYPES = REPO_ROOT / "web/lib/types.ts"
README = REPO_ROOT / "README.md"


def _row(day: str):
    return {
        "index": 0,
        "session_id": f"s_{day}",
        "date": day,
        "sport": "run",
        "role": "quality",
        "tss": 60.0,
        "match_status": "unmatched",
        "adherence": None,
        "actual_total_tss": 0.0,
    }


def _snapshot(rows, as_of: date):
    return {
        "has_plan": True,
        "as_of": as_of.isoformat(),
        "window": {
            "start": (as_of - timedelta(days=6)).isoformat(),
            "end": as_of.isoformat(),
            "weeks": 1,
        },
        "rows": rows,
        "unplanned_activities": [],
        "data_quality": {"status": "ok", "reasons": []},
        "rule_version": "plan_actual_match_v1",
    }


def test_today_unmatched_planned_session_is_pending_not_missed():
    as_of = date(2026, 8, 9)
    ribbon = build_adherence_ribbon(
        _snapshot([_row("2026-08-09")], as_of),
        as_of=as_of,
        weeks=1,
    )

    day = next(item for item in ribbon["days"] if item["date"] == "2026-08-09")
    assert day["status"] == "pending"
    assert ribbon["weeks"][0]["adherence"]["missed"] == 0


def test_same_row_is_missed_after_day_boundary():
    as_of = date(2026, 8, 16)  # воскресенье; неделя понедельник-привязана
    ribbon = build_adherence_ribbon(
        _snapshot([_row("2026-08-15")], as_of),
        as_of=as_of,
        weeks=1,
    )

    day = next(item for item in ribbon["days"] if item["date"] == "2026-08-15")
    assert day["status"] == "missed"
    assert ribbon["weeks"][0]["adherence"]["missed"] == 1


def test_dev_tools_badge_is_gated_and_documented():
    nav = NAV.read_text(encoding="utf-8")
    readme = README.read_text(encoding="utf-8")

    assert "showDevTools" in nav
    assert 'href="/decisions"' in nav
    assert 'href="/recovery"' in nav
    assert "NEXT_PUBLIC_SHOW_DEV_TOOLS=true" in readme


def test_tooltip_is_keyboard_accessible():
    source = TOOLTIP.read_text(encoding="utf-8")

    assert 'type="button"' in source
    assert "aria-expanded" in source
    assert "aria-label" in source
    assert "Escape" in source
    assert "focus-visible:ring" in source


def test_microcopy_has_no_stray_english_labels():
    builder = BUILDER.read_text(encoding="utf-8")
    types = TYPES.read_text(encoding="utf-8")
    adherence = ADHERENCE_LIB.read_text(encoding="utf-8")

    assert "Weekly Target" not in builder
    assert "Ориентир недельной нагрузки" in builder
    assert '"pending"' in types
    assert "pending" in adherence


def test_entry_load_refusal_heading_is_announced_as_alert():
    """#712: a newly received typed refusal is announced once via aria-live.

    The heading stays a heading (its implicit role is preserved for outline
    navigation and role-based locators) and gains an assertive live region
    only for non-supported assessments, so an asynchronous missing/infeasible
    refusal is heard without navigating to it. Focus is never stolen.
    """
    source = ENTRYLOAD.read_text(encoding="utf-8")

    assert '<h3 aria-live={supported ? undefined : "assertive"}' in source
    # No focus stealing: announcement only, keyboard access to inputs preserved.
    assert "autoFocus" not in source
    assert ".focus()" not in source


def test_entry_load_supported_preview_has_no_live_region():
    """#712: successful previews must not become repeatedly announced alerts."""
    source = ENTRYLOAD.read_text(encoding="utf-8")

    # The only live-region surface is the conditional heading above; there is
    # no unconditional announcement that a supported preview could trigger,
    # and the heading's implicit role is not overridden.
    assert source.count('"assertive"') == 1
    assert 'role="alert"' not in source
    # The client-side validation hint keeps its polite status pattern.
    assert 'role="status"' in source
