# Сократить число вопросов при разборе заданий по плаванию

## Purpose / Big Picture

Вместо повторного объяснения решений спортсмен сможет перейти к проверке структуры. Простое чередование будет разобрано без вопроса об арифметике. Критерии [#934](https://github.com/rbctmz/ai_trainer/issues/934) описаны в [спецификации](swim_question_reduction_slice_spec.md). Обновлять этот план по .agent/PLANS.md.

## Progress

- [x] 2026-12-22 10:26Z. Сверена база 08c2bd8, воспроизведены границы поведения, зафиксированы критерии.
- [ ] Воспроизвести на HTTP и в изолированном браузере.
- [ ] Реализовать и проверить сокращение диалога в обоих режимах.

## Surprises & Discoveries

Observed — после полного ответа на составной вопрос вернулся такой же блок. Inferred — стоит независимо менять число вопросов и наличие слова «или». Verified by — на 08c2bd8 при трёх вопросах SwimClarifications.answered вернул False с обоими ответами. Для одного вопроса без «или» вернулся True. Отдельная реплика о заминке сохранилась, рядом с другими дистанциями выбор отсутствовал.

## Decision Log

22 декабря, интегратор. Давать модели только арифметические факты для ясных записей, оставлять человеку существенные решения. Сохранить защиту от ложных закрытий. Проверять результат на выходе обоих путей с контролируемым ответом модели.

## Outcomes & Retrospective

Исходный разбор может повторять решённые вопросы. Результаты приёмки появятся после интеграции.

## Context and Orientation

В api/swim_coach_service.py функция _run_tools обслуживает оба вида разбора. models/swim_clarifications.py хранит вопросы с ответами, models/swim_round_clarifications.py выбирает область кругов. models/swim_import_series.py сверяет узлы с заданием. Модель передаёт вопросы инструментом ask_swim_import_question, структуру через parse_swim_import. Квитанция в data/swim_import_reparse.py хранит результат сравнения до решения пользователя.

## Plan of Work

На первом этапе дополнить tests/smoke и tests/e2e проверками арифметики, полного и неполного ответа, длинной реплики. В tests/e2e/swim_acceptance_app.py подключить синтетический сценарий. Сначала получить воспроизводимый отказ на исходной версии.

На втором этапе дополнить общий запрос в Python, связать принятый ответ с соответствующим вопросом, исключить перенос решения на соседнее задание. Сравнить поведение до и после правки, убедиться в неизменности черновика после отмены.

## Concrete Steps

В отдельной рабочей копии с Python 3.11, зависимостями requirements.txt, requirements-dev.txt и requirements-web.txt, Node 24, зависимостями web и Chromium для Playwright выполнить из корня проекта. Тестовый набор создаёт временные серверы и SQLite.

    python scripts/run_isolated_tests.py -q -m e2e tests/e2e/test_swim_question_reduction_journey.py
    python scripts/run_isolated_tests.py -q -m "not live and not debug and not e2e" tests/smoke/test_*swim*.py tests/smoke/test_{deepseek_provider,deepseek_responses_provider,coach_native_tools,ai_coach_runtime,coach_token_budget,ai_provider_probes,issue_555_review_regressions,coach_activity_structure_tool,contract_extractor,api_call_inventory,web_contract_drift,chat_manager_config}.py
    python scripts/run_isolated_tests.py -q -m e2e tests/e2e/test_swim_{coach_journey,reparse_journey,import_ui,exercise_ui,exercise_context_journey,question_reduction_journey}.py
    python -m ruff check .
    npm --prefix web run contract:extract -- --check
    git diff --check origin/main

## Validation and Acceptance

Сценарий должен получить верную подсказку о количестве циклов и перейти к существенному вопросу. Ответить на каждый пункт, отдельно проверить неполный ответ. Дать решение о заминке вместе с уточнением другого ДЗ. Повторить закрытый блок со стороны модели. Проверить, что он не возвращается пользователю, сохранены повторы, метраж и паузы, отмена оставляет текущую версию. Все команды должны завершиться с нулевым кодом.

## Idempotence and Recovery

Повторное выполнение проверок использует независимое временное хранилище. При регрессии вернуть прежний код. Схема данных остаётся прежней.

## Artifacts and Notes

Записать в план результаты с ограничениями. GitHub PR должен связывать проверенную версию с #934. Тесты не используют живого провайдера.

## Interfaces and Dependencies

Публичные схемы и лимит попыток прежние. Использовать существующие классы SwimClarifications и RoundClarifications. Дополнительные зависимости не требуются.
