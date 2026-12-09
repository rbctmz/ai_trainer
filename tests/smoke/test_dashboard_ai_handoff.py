"""Smoke coverage for the execution-feedback transition summary."""
from models.planning_checkpoints import summarize_execution_feedback_transition


def test_execution_feedback_result_compares_checkpoint_deltas():
    result = summarize_execution_feedback_transition(
        {
            "goal_type": "Триатлон",
            "distance": "Олимпийка",
            "peak_tss": 400,
            "total_tss": 1200,
            "plan_adjustment_label": "Нет",
        },
        {
            "goal_type": "Триатлон",
            "distance": "Олимпийка",
            "peak_tss": 380,
            "total_tss": 1140,
            "plan_adjustment_label": "Пропущены сессии",
            "goal_plan_snapshot": {
                "constraint_summary": {
                    "plan_adjustment": {
                        "execution_reconciliation": {
                            "status": "reduced",
                            "planned_total_tss": 180,
                            "actual_total_tss": 140,
                            "delta_tss": -40,
                            "changed_day_count": 2,
                            "missed_day_count": 1,
                            "reduced_day_count": 1,
                            "unavailable_day_count": 0,
                            "completion_share": 0.78,
                        },
                        "execution_weekly_review": {
                            "headline": "Пропущена ключевая сессия",
                            "review_badge": "Потеря качества",
                            "deviations": [
                                {
                                    "code": "missed_key_session",
                                    "label": "Пропущена ключевая сессия",
                                    "detail": "Ключевая работа недели",
                                }
                            ],
                            "recommended_response_strategy": "protect_recovery",
                            "recommended_response_label": "Беречь восстановление",
                            "recommended_response_reason": "Сначала лучше вернуть структуру недели.",
                            "selected_response_strategy": "protect_recovery",
                            "selected_response_label": "Беречь восстановление",
                        },
                        "execution_corrective_microcycle": {
                            "headline": "Ближайшие 2-3 дня: вернуть структуру без второй quality-сессии",
                            "today_action": "Thu 18.06: Сделать контролируемо — Триатлон Олимпийка — Качество • бег (35 TSS).",
                            "next_window": "Fri 19.06: Оставить лёгкой (Триатлон Олимпийка — Легкая • бег)",
                            "guardrail": "Не добавляйте вторую интенсивную работу рядом с текущей ключевой сессией.",
                            "sessions": [
                                {
                                    "action_label": "Сделать контролируемо",
                                    "session_name": "Триатлон Олимпийка — Качество • бег",
                                }
                            ],
                        },
                    }
                }
            },
            "checkpoint_source": "execution_feedback",
            "created_at": "2026-06-14 12:00:00",
        },
    )

    assert result["plan_adjustment_label"] == "Пропущены сессии"
    assert result["peak_delta"] == -20
    assert result["total_delta"] == -60
    assert result["execution_reconciliation"]["planned_total_tss"] == 180
    assert result["execution_reconciliation"]["changed_day_count"] == 2
    assert result["execution_weekly_review"]["headline"] == "Пропущена ключевая сессия"
    assert result["execution_corrective_microcycle"]["headline"].startswith("Ближайшие 2-3 дня")
