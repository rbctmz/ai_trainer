# Исправить форму плавательной серии без дополнительной реплики спортсмена

## Purpose / Big Picture

Убрать технические вопросы об устройстве повторов из обычного диалога. В [#936](https://github.com/rbctmz/ai_trainer/issues/936) и [спецификации](swim_series_repair_slice_spec.md) описан результат. План обновляется по .agent/PLANS.md.

## Progress

- [x] 2026-12-23 10:27Z. Сверена база d286a54 и отделены ошибки формы от вопросов о смысле.
- [ ] Воспроизвести на синтетическом провайдере.
- [ ] Реализовать и проверить оба режима.

## Surprises & Discoveries

Observed — при повторном разборе возникало одно и то же сообщение после уточнения серий. Inferred — стоит проверить переход от отказа валидатора к следующему вызову. Verified by — на базе отказ swim_import_series_mismatch попадает в PARSE_CLARIFICATIONS. Восстановление после оборванного вызова происходит раньше. Точная форма отклонённого ответа живой модели неизвестна.

## Decision Log

23 декабря, интегратор. Использовать оставшийся раунд и существующий reconcile_series. Не принимать результат автоматически при нарушении контракта. Уточнения о смысле и реальное изменение ревизии имеют приоритет.

## Outcomes & Retrospective

Результаты будут добавлены после интеграции.

## Context and Orientation

В api/swim_coach_service.py функция _run_tools обслуживает потоковый первый разбор и предложение для сравнения. Инструмент parse_swim_import передаёт структуру в data/swim_import_store.py. В models/swim_import_series.py функция reconcile_series сопоставляет строки с узлами и восстанавливает повторы и отдых. Успешный повторный разбор попадает во временное предложение в data/swim_import_reparse.py до явного принятия.

## Plan of Work

На первом этапе через реальный API вернуть неверный метраж при синтетическом вызове инструмента, затем корректный набор шагов. В tests/e2e/swim_acceptance_app.py подключить анонимную неделю для обоих путей. Наблюдать ошибку на исходной версии.

На втором этапе проверить тип и результат вызова, остаток попыток и версию перед коррекцией. Подсказка модели должна согласовываться с проверкой строк. Повторная ошибка должна завершать ход. Проверить обычный успешный путь, новое уточнение и защиту от повторной записи.

## Concrete Steps

В отдельной рабочей копии с Python 3.11, пакетами requirements.txt, requirements-dev.txt и requirements-web.txt, Node 24, зависимостями web и Chromium для Playwright выполнить из корня проекта. Launcher создаёт отдельную базу и при необходимости временный сервер.

    python scripts/run_isolated_tests.py -q -m "not live and not debug and not e2e" tests/smoke/test_*swim*.py tests/smoke/test_{deepseek_provider,deepseek_responses_provider,coach_native_tools,ai_coach_runtime,coach_token_budget,ai_provider_probes,issue_555_review_regressions,coach_activity_structure_tool,contract_extractor,api_call_inventory,web_contract_drift,chat_manager_config}.py
    python scripts/run_isolated_tests.py -q -m e2e tests/e2e/test_swim_{series_repair_journey,question_reduction_journey,coach_journey,reparse_journey,import_ui,exercise_ui,exercise_context_journey}.py
    python -m ruff check .
    npm --prefix web run contract:extract -- --check
    git diff --check origin/main

## Validation and Acceptance

Сопоставить результаты до и после исправления. При успешной коррекции проверить длины отрезков, число кругов, отдых в выдохах и секундах, инструкции, инвентарь и отсутствие пропущенных фрагментов. Отмена сравнения сохраняет весь исходный документ. При исчерпании попыток проверить завершение без замены. Ожидается нулевой код завершения команд после исправления.

## Idempotence and Recovery

Повторять тесты только через изолированный запуск. Ошибка валидации не даёт прав записывать черновик. Для отмены поставки достаточно вернуть код без преобразования данных.

## Artifacts and Notes

Используется управляемый провайдер без сети. Такой прогон проверяет передачу подсказки и поведение приложения. Вероятность правильного ответа внешней модели измеряется отдельно.

## Interfaces and Dependencies

Публичные схемы и зависимости прежние. Веб-клиент получает итог через действующие маршруты.
