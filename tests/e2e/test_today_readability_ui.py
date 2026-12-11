"""User-visible readability and preserved decision boundaries on synthetic evidence."""
from copy import deepcopy
import json
import os
from pathlib import Path

import pytest

from test_today_decision_story_ui import _today_payload, _has_horizontal_overflow

pytestmark = pytest.mark.e2e


def test_readable_today_preserves_action_and_uncertainty(web_stack):
    page = web_stack.page
    payload = _today_payload(web_stack.api_base)
    payload["state"] = "silence"
    payload["briefing"] = {"frequency": "daily", "is_quiet_day": True}
    payload["pending_proposal"] = None
    payload["gate"].update(conflicts=[], data_gap=False, proposal_gap=None)
    payload["readiness"].update(score=68, status="ready", stale=False, freshness=None)
    payload["subjective_wellness"] = {
        "status": "current", "source": "intervals", "date": payload["date"],
        "mapping_version": "intervals_subjective_v1", "age_days": 0,
        "items": [
            {"key": key, "label": label, "state": "present", "value": value, "value_label": value_label}
            for key, label, value, value_label in [
                ("sleepQuality", "Качество сна", 3, "Плохое"),
                ("soreness", "Болезненность", 1, "Низкая"),
                ("fatigue", "Усталость перед тренировкой", 1, "Низкая"),
                ("stress", "Субъективный стресс", 1, "Низкий"),
                ("mood", "Настроение", 2, "Хорошее"),
                ("motivation", "Мотивация", 1, "Высокая"),
                ("injury", "Травма — самооценка", 1, "Нет"),
                ("hydration", "Гидратация — самооценка", 1, "Нормальная"),
            ]
        ],
    }
    page.add_init_script("localStorage.setItem('theme', 'dark')")
    payload["session"] = {
        "session_id": None, "date": payload["date"], "name": "Recovery Run",
        "role": "easy", "role_label": "лёгкая", "sport_label": "бег",
        "is_key": False, "tss": 23, "duration_minutes": 30,
        "stimulus": "low-cost running frequency", "fatigue_cost": [1, 1, 0],
        "expected_recovery_hours": 12, "sessions": [],
        "steps": [
            {"name": name, "duration_seconds": seconds, "segment_kind": kind,
             "intensity": "easy", "target": {"type": "pace", "unit": "seconds_per_km", "fast": 360, "slow": 390}}
            for name, seconds, kind in [("Warm-up", 300, "warmup"), ("Recovery", 1200, "stage"), ("Cool-down", 300, "cooldown")]
        ],
    }
    reason = "Готовность ready (68.0/100) не противоречит сессиям ближайших 3 дн. — вмешательство не требуется."
    story = payload["decision_story"]
    story["next_action"].update(kind="follow_plan", summary=reason, enabled=True)
    story["next_action"].pop("caveat", None)
    story["interpretation"].update(status="consistent", summary=reason, caveat=None)
    story["recommendation"].update(kind="follow_plan", summary=reason)
    story["fact"]["completion_status"] = "not_observed"
    story["evidence"] = [
        {"kind": "session", "source": "session_projection", "status": "unmatched", "ref": "session_123", "freshness": "current", "observation_date": payload["date"]},
        {"kind": "readiness", "source": "canonical_snapshot", "status": "ready", "ref": "snapshot_123", "freshness": "current", "observation_date": payload["date"]},
        {"kind": "subjective_wellness", "source": "intervals", "value_label": "Нет", "ref": "intervals_subjective_v1", "freshness": "current", "observation_date": payload["date"]},
    ]
    current = {"value": payload}

    def serve(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(current["value"], ensure_ascii=False))

    page.route("**/api/today?demo=1", serve)
    artifacts = Path(os.environ["TODAY_UI_SCREENSHOTS"]) if os.environ.get("TODAY_UI_SCREENSHOTS") else None
    if artifacts:
        artifacts.mkdir(parents=True, exist_ok=True)
    try:
        for width in (390, 1280):
            page.set_viewport_size({"width": width, "height": 1000})
            current["value"] = payload
            page.goto(f"{web_stack.web_base}/today", wait_until="networkidle")
            page.get_by_role("region", name="Сводка на сегодня").wait_for()
            region = page.get_by_role("region", name="Сводка на сегодня")
            assert region.get_by_text("Оценка восстановления: нормальная", exact=False).count() == 1
            assert page.get_by_text("Восстановительный бег", exact=True).is_visible()
            assert page.get_by_text("6:00–6:30 /км", exact=False).count() == 3
            body = page.locator("main").inner_text()
            for raw in ("ready", "Fatigue", "low-cost", "Recovery Run", "Warm-up", "Cool-down", "session_projection", "canonical_snapshot", "today_decision_story_v1"):
                assert raw not in body, raw
            assert not _has_horizontal_overflow(page)
            if artifacts:
                page.screenshot(path=str(artifacts / f"today-{width}.png"), full_page=True)
                region.screenshot(path=str(artifacts / f"summary-{width}.png"))
            region.get_by_text("Объяснение решения").click()
            assert region.get_by_text("Intervals.icu", exact=False).is_visible()
            assert region.get_by_text("Контролируемая готовность", exact=True).is_visible()
            assert "snapshot_123" not in region.inner_text()
            if artifacts:
                region.screenshot(path=str(artifacts / f"details-{width}.png"))
            assert not _has_horizontal_overflow(page)

            stale = deepcopy(payload)
            stale["decision_story"]["next_action"]["summary"] += " Свежего ответа о травме нет; это не подтверждение отсутствия симптомов."
            stale["decision_story"]["evidence"][1]["freshness"] = "stale"
            current["value"] = stale
            page.reload(wait_until="networkidle")
            assert region.get_by_text("Свежего ответа о травме нет", exact=False).is_visible()
            region.get_by_text("Объяснение решения").click()
            assert region.get_by_text("Данные устарели", exact=False).is_visible()

            conflict = deepcopy(payload)
            conflict["subjective_wellness"]["items"][6].update(value=2, value_label="Дискомфорт")
            conflict["decision_story"]["evidence"][2]["value_label"] = "Дискомфорт"
            conflict["decision_story"]["next_action"].update(kind="inspect_evidence", summary="Проверьте отмеченное самочувствие перед решением по сессии.")
            conflict["decision_story"]["interpretation"].update(status="conflicting_evidence", summary="Свежая самооценка травмы требует внимания.")
            conflict["decision_story"]["recommendation"].update(kind="non_prescriptive_review", summary="Свежая самооценка травмы требует внимания.")
            current["value"] = conflict
            page.reload(wait_until="networkidle")
            assert page.get_by_role("heading", name="Нужно уточнить данные").is_visible()
            assert page.get_by_role("heading", name="План остаётся без изменений").count() == 0
            assert region.get_by_text("Свежая самооценка травмы требует внимания.", exact=True).count() == 1
            assert not _has_horizontal_overflow(page)
            if artifacts:
                page.screenshot(path=str(artifacts / f"conflict-{width}.png"), full_page=True)

            ambiguous = deepcopy(conflict)
            ambiguous["decision_story"]["next_action"].update(kind="confirm_match", summary="Подтвердите сопоставление активности с планом.")
            ambiguous["decision_story"]["interpretation"].update(status="needs_confirmation", summary="Факт активности неоднозначен и требует подтверждения.")
            ambiguous["decision_story"]["recommendation"].update(kind="confirm_match", summary="Подтвердите, какая активность относится к плановой сессии.")
            ambiguous["decision_story"]["fact"].update(session_id="session one", completion_status="needs_confirmation")
            current["value"] = ambiguous
            page.reload(wait_until="networkidle")
            assert region.get_by_role("link", name="Уточнить выполненную тренировку").get_attribute("href") == "/planning?session_id=session%20one"
        assert not web_stack.js_errors
    finally:
        page.unroute("**/api/today?demo=1", serve)


def test_one_visual_readiness_and_dated_explanation(web_stack):
    """One score before disclosure; unknown measurement dates never disappear."""
    page = web_stack.page
    payload = _today_payload(web_stack.api_base)
    payload["state"] = "silence"
    payload["briefing"] = {"frequency": "daily", "is_quiet_day": True}
    reason = "Готовность ready (68.0/100) не противоречит сессиям ближайших 3 дн. — вмешательство не требуется."
    payload["decision_story"]["next_action"].update(kind="follow_plan", summary=reason)
    payload["decision_story"]["interpretation"].update(summary=reason, caveat=None)
    payload["decision_story"]["recommendation"].update(summary=reason)
    payload["readiness"].update(
        score=78.6, status="strong", stale=False, is_provisional=False, source_completeness=1.0,
        freshness={"state": "fresh", "confirmed_today": ["sleep", "hrv", "resting_hr", "tsb"], "outdated": [],
                   "unverified": ["training_readiness"], "invalid": [], "missing": [], "blocked_reason": None},
        drivers=[
            {"key": "resting_hr", "label": "Пульс покоя", "score": 80, "evidence": "Пульс покоя 47 уд/мин против базовых 48.5", "observation_status": "confirmed_today"},
            {"key": "tsb", "label": "Баланс нагрузки", "score": 60, "evidence": "TSB −18.1", "observation_status": "confirmed_today"},
            {"key": "training_readiness", "label": "Оценка Garmin", "score": 81, "evidence": "Garmin readiness 81/100", "observation_status": "unverified"},
        ],
    )
    current = {"value": payload}

    def serve(route):
        route.fulfill(status=200, content_type="application/json", body=json.dumps(current["value"], ensure_ascii=False))

    page.route("**/api/today?demo=1", serve)
    artifacts = Path(os.environ["TODAY_UI_SCREENSHOTS"]) if os.environ.get("TODAY_UI_SCREENSHOTS") else None
    if artifacts:
        artifacts.mkdir(parents=True, exist_ok=True)
    try:
        for theme in ("light", "dark"):
            for width in (390, 978, 1280):
                page.add_init_script(f"window.localStorage.setItem('theme', '{theme}')")
                page.set_viewport_size({"width": width, "height": 1000})
                current["value"] = payload
                page.goto(f"{web_stack.web_base}/today", wait_until="networkidle")
                summary = page.get_by_role("region", name="Сводка на сегодня")
                indicator = page.get_by_role("meter", name="Восстановление")
                assert indicator.bounding_box()["y"] < summary.bounding_box()["y"]
                assert indicator.count() == 1
                assert indicator.get_attribute("aria-valuenow") == "78.6"
                assert "79" in indicator.inner_text() and "/100" in indicator.inner_text()
                state = page.get_by_role("region", name="Состояние сегодня", exact=True)
                assert state.get_by_text("Готов к работе", exact=True).is_visible()
                assert state.get_by_text("Не определено", exact=True).count() == 0
                assert page.get_by_role("meter", name="Восстановление").count() == 1
                assert "Оценка восстановления: нормальная" not in summary.inner_text()
                assert "почему — 3 факторов" not in page.locator("main").inner_text()
                assert page.get_by_role("heading", name="План остаётся без изменений").count() == 0
                state.get_by_text("Подробнее о состоянии").click()
                assert state.get_by_text("дата измерения неизвестна", exact=False).count() == 1
                assert state.get_by_text("Основные измерения: 3 из 3. Актуальность проверяется отдельно.", exact=True).is_visible()
                assert state.get_by_text("Полнота данных", exact=False).count() == 0
                assert state.get_by_text("Баланс нагрузки рассчитан на сегодня", exact=False).is_visible()
                assert state.get_by_text("подтверждено сегодня: Сон, Вариабельность пульса, Пульс покоя", exact=False).is_visible()
                assert state.get_by_text("Пульс покоя 47 уд/мин", exact=False).count() == 1
                assert state.get_by_text("Дополнительная оценка Garmin: 81/100", exact=False).count() == 1
                assert "Garmin readiness" not in summary.inner_text()
                assert not _has_horizontal_overflow(page)
                if artifacts:
                    page.screenshot(path=str(artifacts / f"readiness-{theme}-{width}.png"), full_page=True)

        garmin_missing = deepcopy(payload)
        garmin_missing["readiness"]["freshness"]["unverified"] = []
        garmin_missing["readiness"]["freshness"]["missing"] = ["training_readiness"]
        garmin_missing["readiness"]["drivers"] = [driver for driver in garmin_missing["readiness"]["drivers"] if driver["key"] != "training_readiness"]
        garmin_missing["readiness"]["factors"] = [factor for factor in garmin_missing["readiness"]["factors"] if factor["key"] != "training_readiness"]
        current["value"] = garmin_missing
        page.add_init_script("window.localStorage.setItem('theme', 'light')")
        page.set_viewport_size({"width": 978, "height": 1000})
        page.reload(wait_until="networkidle")
        state = page.get_by_role("region", name="Состояние сегодня", exact=True)
        state.get_by_text("Подробнее о состоянии").click()
        assert state.get_by_text("Готов к работе", exact=True).is_visible()
        assert state.get_by_text("Основные измерения: 3 из 3. Актуальность проверяется отдельно.", exact=True).is_visible()
        assert state.get_by_text("Дополнительная оценка Garmin не поступила.", exact=True).is_visible()
        assert state.get_by_text("нет данных: Оценка Garmin", exact=False).count() == 0
        if artifacts:
            page.screenshot(path=str(artifacts / "readiness-garmin-missing-light-978.png"), full_page=True)

        garmin_beyond_top_three = deepcopy(payload)
        garmin_beyond_top_three["readiness"]["drivers"] = [
            {"key": key, "label": label, "score": score, "evidence": evidence, "observation_status": "confirmed_today"}
            for key, label, score, evidence in (
                ("sleep", "Сон", 90, "Сон 8.0 ч"),
                ("hrv", "Вариабельность пульса", 85, "HRV 62 мс"),
                ("resting_hr", "Пульс покоя", 80, "Пульс покоя 47 уд/мин"),
            )
        ]
        garmin_factor = {
            "key": "training_readiness", "label": "Garmin readiness", "score": 81,
            "raw_value": 81, "source": "training_readiness", "evidence": "Garmin readiness 81/100",
            "observation_status": "unverified",
        }
        garmin_beyond_top_three["readiness"]["factors"] = [
            factor for factor in garmin_beyond_top_three["readiness"]["factors"]
            if factor["key"] != "training_readiness"
        ] + [garmin_factor]
        current["value"] = garmin_beyond_top_three
        page.reload(wait_until="networkidle")
        state = page.get_by_role("region", name="Состояние сегодня", exact=True)
        state.get_by_text("Подробнее о состоянии").click()
        assert len(garmin_beyond_top_three["readiness"]["drivers"]) == 3
        assert all(driver["key"] != "training_readiness" for driver in garmin_beyond_top_three["readiness"]["drivers"])
        assert state.get_by_text("Дополнительная оценка Garmin: 81/100", exact=False).count() == 1
        assert state.get_by_text("Сон 8.0 ч", exact=False).count() == 1

        stale = deepcopy(payload)
        stale["readiness"]["freshness"].update(state="data_gap", confirmed_today=[], unverified=["rhr"], missing=["sleep"], blocked_reason="no_confirmed_today_primary_recovery_measurement")
        stale["readiness"]["is_provisional"] = True
        stale["readiness"]["status"] = "stale"
        stale["readiness"]["source_completeness"] = 1 / 3
        stale["decision_story"]["next_action"].update(kind="inspect_evidence", summary="Сегодняшние данные восстановления не подтверждены.")
        current["value"] = stale
        page.reload(wait_until="networkidle")
        assert page.get_by_text("Предварительно", exact=True).is_visible()
        assert state.get_by_text("Данные требуют обновления", exact=True).is_visible()
        assert summary.get_by_text("Сегодняшние данные восстановления не подтверждены.", exact=True).is_visible()
        state = page.get_by_role("region", name="Состояние сегодня", exact=True)
        state.get_by_text("Подробнее о состоянии").click()
        assert state.get_by_text("нет подтверждённого сегодняшнего первичного измерения", exact=False).is_visible()
        assert state.get_by_text("нет данных: Сон", exact=False).is_visible()
        assert state.get_by_text("Основные измерения: 1 из 3. Актуальность проверяется отдельно.", exact=True).is_visible()

        status_labels = {"strong": "Готов к работе", "ready": "Контролируемая готовность",
                         "limited": "Ограниченная готовность", "low": "Низкая готовность",
                         "unknown": "Недостаточно данных"}
        for status, label in status_labels.items():
            variant = deepcopy(payload)
            variant["readiness"]["status"] = status
            current["value"] = variant
            page.reload(wait_until="networkidle")
            assert state.get_by_text(label, exact=True).is_visible()

        missing = deepcopy(stale)
        missing["readiness"] = None
        current["value"] = missing
        page.reload(wait_until="networkidle")
        assert page.get_by_text("Нет оценки", exact=True).is_visible()
        assert page.get_by_role("meter").count() == 0
        assert not _has_horizontal_overflow(page)
        assert not web_stack.js_errors
    finally:
        page.unroute("**/api/today?demo=1", serve)
