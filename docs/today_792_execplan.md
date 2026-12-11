# Согласовать тренировку, факт и действие в «Сегодня»

Живой план по .agent/PLANS.md. Критерии и границы в [спецификации](today_792_slice_spec.md).

## Purpose / Big Picture

Увидеть все занятия, проверить назначение тренера и связать неоднозначную запись с нужной тренировкой без смены экрана. Пользователь отличает итог автоматического плана от нагрузки отдельной тренировки.

## Progress

- [x] 2026-12-12 МСК. Проверены исходное состояние и сценарии #792.
- [ ] Исправить объяснение и сводку.
- [ ] Связать назначение с результатом.
- [ ] Упростить подтверждение и статусы. Проверить выпуск.

## Surprises & Discoveries

Observed — при двух сессиях 15 и 20 TSS заголовок показывает 35 TSS с минутами первого занятия. В объяснении strong и limited теряются. Inferred — в заголовке смешаны поля первой сессии и дня, а словари статусов расходятся. Verified by — перестановка сессий в _day_session меняет 20 минут на 30 при 35 TSS, контроль с одной даёт 15 TSS. Отрисовка React на f857be3 показала неизвестную оценку при strong и limited, контроль ready распознан.

## Decision Log

12 декабря 2026, Codex. Спецификация передаёт серверу владение фактом в api/today_snapshot.py. Интерфейс потребляет только подтверждённые данные. Три этапа проверяются отдельно и поставляются вместе, чтобы dev-сервер владельца не получил промежуточный код.

## Context and Orientation

api/today_snapshot.py объединяет календарь назначений и сверку плана с активностями. assignment_id идентифицирует назначение, session_id — занятие автоплана. web/app/today/page.tsx показывает оба вида. В web/app/planning/page.tsx уже есть пользовательское подтверждение связи.

## Plan of Work

Сначала проверить статусы и заголовки в web/components/today и странице. Затем перенести подтверждённый результат из существующей сверки, повторно использовать отображение тренировки из web/components/planning. Последним этапом переиспользовать выбор кандидатов и свернуть штатные сведения в web/components/BackupStatusBanner.tsx.

## Concrete Steps

В отдельном checkout из корня с активированным окружением Python 3.11 и Node 20 выполнить

    python scripts/run_isolated_tests.py -q tests/smoke/test_swim_workout_fact.py tests/smoke/test_api_today.py tests/smoke/test_daily_story_consistency.py tests/smoke/test_post_workout_feedback.py
    python scripts/run_isolated_tests.py -m e2e -q tests/e2e/test_today_release.py tests/e2e/test_today_readability_ui.py tests/e2e/test_swim_calendar_ui.py tests/e2e/test_backup_status_ui.py tests/e2e/test_cloud_backup_status_ui.py
    python -m ruff check .
    npm --prefix web run contract:extract -- --check
    npm --prefix web run lint && npm --prefix web run build

## Validation and Acceptance

Новые сценарии должны воспроизвести расхождения до правок и пройти после. Проверить отдельно отсутствие чужого факта и повторной записи. Критерии каждого этапа в спецификации.

## Idempotence and Recovery

Тесты работают на временных базах. При обрыве запроса сначала прочитать актуальную версию. При регрессии вернуть предыдущую версию приложения без отката данных.

## Artifacts and Notes

Снимки из тестов содержат только синтетические данные. Проверки рабочего экземпляра ограничены чтением.

## Interfaces and Dependencies

Переиспользовать существующие SWR, React, Playwright и API. Новых пакетов нет.

## Outcomes & Retrospective

Результаты проверок будут внесены после реализации.

12 декабря. Начальная запись после сверки с текущим main.
