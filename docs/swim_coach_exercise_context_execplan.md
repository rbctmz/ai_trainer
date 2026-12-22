# Подключить справочник к разбору плавания

## Purpose / Big Picture

Коуч сможет узнать знакомую технику по её названию в задании, в том числе при повторном разборе. Результат можно сравнить с предыдущей версией. Границы [задачи #932](https://github.com/rbctmz/ai_trainer/issues/932) заданы в [спецификации](swim_coach_exercise_context_slice_spec.md).

## Progress

- [x] 2026-12-21 18:46Z. Проверены инструменты и исходная версия ab45ec2, согласованы границы работ.
- [x] 2026-12-21 18:49Z. Воспроизведены четыре отказа HTTP на 698339f и два отказа Playwright на ca7de26.
- [x] 2026-12-21 18:53Z. Интеграция c54e1bc в fc26548 и обе локальные проверки завершены. CI и ревью в [PR #933](https://github.com/rbctmz/ai_trainer/pull/933).

## Surprises & Discoveries

Observed — в models/swim_coach_tools.py есть поиск по каталогу. Inferred — стоит проверить, доступен ли он до предложения структуры. Verified by — get_tool_schemas в режиме propose_only оставляет только разбор и вопрос, а api/swim_coach_service.py ограничивает первый вызов. Содержание ответов реальной модели не проверялось.

Observed — CI на 750cc55 остановился на import file mismatch при сборе двух одноимённых модулей. Inferred — раздельный запуск скрывал конфликт. Verified by — после переименования браузерного файла в test_swim_exercise_context_journey.py общий сбор через scripts/run_isolated_tests.py --collect-only -m "not live and not debug and not e2e" tests/ выбрал 5 152 из 5 408 тестов без ошибок.

## Decision Log

21 декабря, интегратор. Искать совпадения локально до запроса модели, чтобы не расходовать дополнительный вызов и сохранить лимит попыток. Передавать минимум данных. Явное связывание шага с ревизией проверяет существующий код импорта.

21 декабря, Domain/API. models/swim_exercise_context.py ищет на одной строке самое длинное совпадение, сохраняя знак +. Источник задаёт порядок подсказок. Лимиты на сериализованное сообщение составляют 10 подсказок и 8 000 символов. При коллизии даём общее число и до четырёх вариантов без идентификаторов. Если пользователь позднее выбрал вариант только в диалоге, Коуч получает указание записать его в инструкции шага, когда явная ссылка недоступна.

## Outcomes & Retrospective

Observed — без выборки оба браузерных сценария вернули контрольный вопрос «Что означает маяк?». Inferred — стоит проверить, достаточно ли передать точную карточку до выбора первого инструмента. Verified by — на fc26548 тот же синтетический провайдер привязал версию 1 по псевдониму и показал версию 2 в отдельном сравнении. После отмены сохранилась версия 1. В смешанной серии сохранены 300 м без автоматической привязки и добавления инвентаря.

Прошли 737 тестов по плаванию, чату, провайдерам и контрактам, 30 браузерных проверок, Ruff, contract:extract --check и git diff --check. В тестах Python предупреждение о совместимости Starlette с httpx. Проверен состав запроса, реальная модель может сформулировать другой ответ. Отсутствующие во встроенном справочнике упражнения не получают подсказку.

## Context and Orientation

Из корня проекта открыть api/swim_coach_service.py. Оба пути выполняют _run_tools. В models/swim_coach_tools.py экземпляр инструментов знает базу и сохранённый источник. data/swim_exercise_store.py читает карточки, а data/swim_import_store.py фиксирует версию техники для выбранного шага. Версия является неизменяемым снимком.

## Plan of Work

На первом этапе в tests/smoke и tests/e2e проверить первый запрос к подставному провайдеру. В tests/e2e/swim_acceptance_app.py он должен вернуть вопрос при отсутствии данных и валидный разбор при наличии карточки. Убедиться в отказе до правки Python.

На втором этапе выделить подбор актуальных карточек в Python. Сравнить нормализованные слова с именами и псевдонимами, сохранить неопределённость при совпадении нескольких вариантов. Передать только ограниченную выборку как данные, указать правила её использования модели. Проверить обычный разбор, уточнения, сравнение и отмену на временной базе.

## Concrete Steps

В отдельной копии с Python 3.11, зависимостями requirements.txt, requirements-dev.txt и requirements-web.txt, Node 24, зависимостями web и Chromium для Playwright выполнить из корня проекта. Изолированный запуск создаст временную базу и запустит тестовые серверы.

    python scripts/run_isolated_tests.py -q -m e2e tests/e2e/test_swim_exercise_context_journey.py
    python scripts/run_isolated_tests.py -q -m "not live and not debug and not e2e" tests/smoke/test_*swim*.py tests/smoke/test_{deepseek_provider,deepseek_responses_provider,coach_native_tools,ai_coach_runtime,coach_token_budget,ai_provider_probes,issue_555_review_regressions,coach_activity_structure_tool,contract_extractor,api_call_inventory,web_contract_drift,chat_manager_config}.py
    python scripts/run_isolated_tests.py -q -m e2e tests/e2e/test_swim_{coach_journey,reparse_journey,import_ui,exercise_ui,exercise_context_journey}.py
    python -m ruff check .
    npm --prefix web run contract:extract -- --check
    git diff --check origin/main

## Validation and Acceptance

Сохранить синтетическую карточку и разобрать источник с её псевдонимом. В черновике проверить ID, ревизию и дозировку. Обновить справочник и начать повторный разбор. Проверить предложение и неизменность текущего черновика до решения пользователя. Прогнать отрицательные случаи спецификации. После реализации все команды должны завершиться с нулевым кодом.

## Idempotence and Recovery

Повторный запуск создаёт независимую тестовую среду. Откатить изменение кода при несовместимости, сохранив существующие данные и версии.

## Artifacts and Notes

Фиксировать исходную ошибку, результаты и ограничения в этом плане, затем привязать PR к #932. Использовать только вымышленные примеры.

## Interfaces and Dependencies

Публичный обмен прежний. Внутренний источник сведений — list_exercises из data/swim_exercise_store.py. Ссылку на версию проверяет ExerciseReference из models/swim_import.py. Внешние зависимости не требуются.
