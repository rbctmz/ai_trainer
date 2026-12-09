# Спецификация и ревью удаления Streamlit

- **Issue** — [#847](https://github.com/rbctmz/ai_trainer/issues/847).
- **Автор** — Codex, Domain / API Implementer в рамках принятого ADR. **Checker** — независимый reviewer итогового кандидата. **Merge owner** — `rbctmz`.
- **Дата** — 2026-12-09. **Baseline** — `f41cdb57bf6993755f3902243cc6b6f2fd3f05a4`. SHA кандидата фиксируется в PR.

## Change Class

Class A. Снимаются поддерживаемые CLI и меняется операторский workflow, поэтому применяются [ADR-0011](architecture/adr_0011_streamlit_removal.md) и [ExecPlan](streamlit_removal_execplan.md). Review trigger manual, раунды 0/2. Accepted SHA и исключение из бюджета N/A до результата.

## Scope

Один обратимый PR с M1–M5, включая перенос временной приёмки, явный путь БД, покрытие домена, снятие legacy и обновление документации.

## Non-goals

Изменения web/API behavior, SQLite schema, provider credentials и пользовательских данных, переписывание истории, удаление исторических документов или принятие решения за владельца.

## Definition of Done

- [x] Scratch guard сохраняет ownership и fail-closed запуск; web E2E проходит на финальном head.
- [x] Явный путь SQLite и миграция тестов подтверждены на синтетических данных.
- [x] Streamlit удалён, поиск импортов и чистая установка проходят.
- [x] Web, Docker, smoke и contributor-safe проверки проходят на `18e5bf5`.
- [x] Актуальные команды и rollback зафиксированы. #831 передан с доказательством отсутствия listener на `:8510`.
- [x] Независимое ревью завершено; owner acceptance проставлен, merge — решение владельца.

## Public Contracts

Команды `run.sh` и `run_acceptance.sh` снимаются на M4. Поддерживаемые команды `run_web.sh`, Compose и web E2E остаются. API, TypeScript, SQLite, конфигурация провайдеров и типы событий сохраняются.

## Failure, Reset, Rollback, Idempotency

Чужая БД, каталог чатов, недействительный receipt или пересечение SQLite families дают отказ до main. Повтор запуска использует новый временный scope. Новое persistent state N/A. Откат — обратный PR с прежними командами и зависимостями, существующее хранилище сохраняется.

## State Boundaries and Identity

Scratch scope связывает временный путь с дескриптором и владельцем. Все тесты используют synthetic SQLite. Изменения курсоров, форматов и live state N/A.

## Evidence Boundary Matrix

| Identity | Evidence | Expected result |
| --- | --- | --- |
| Живой receipt и принадлежащие scope пути | Родитель и child согласованы | Допустить main |
| Подменённая БД или receipt | Путь или ownership не подтверждены | Завершить до main |
| Одна семья SQLite под двумя именами | Реальная и demo пересекаются | Завершить до main |

## RED Matrix

| Инвариант | Baseline / RED | GREEN |
| --- | --- | --- |
| Общий guard переживает снятие launcher | Характеризация положительного и отрицательного запуска на старом импорте | Те же результаты через общий модуль и web E2E |
| Путь к БД обязателен | Вызов без пути обращается к legacy state | Пропуск пути отвергается, две SQLite дают независимые чтения |
| Запуск без Streamlit | Пакет находится после исходной установки | Чистый runtime, импорт API и E2E проходят без пакета |
| Только поддерживаемые команды | README и launcher содержат Streamlit | Web и Docker работают, команды обновлены, rollback проверен |

## ASR / ADR Traceability

ASR-MOD-2/3, ASR-DEP-2 и ASR-SEC-1. ADR-0001, ADR-0002, ADR-0007, ADR-0011. Изоляция сохраняется переносом общей проверки, схема SQLite сохраняется без миграции.

## Delivery Slices

M1 перенос guard. M2 явный путь. M3 миграция assert coverage. M4 снятие legacy зависимостей. M5 доказательства web/Docker/rollback и документация.

## Evidence Bundle

- M1 baseline — 14 целевых проверок. Расширенная матрица до переноса дала 6 из 6.
- M1 candidate — Ruff и diff check прошли. Целевой pytest дал 18 из 18, health оригинального Streamlit launcher — 1 из 1.
- M1 browser — 5 из 5 в `test_web_stack_e2e.py` и `test_swim_coach_journey.py` на временных SQLite. Локальный запуск использовал Node 20.
- M2 candidate — 47 целевых тестов. Подтверждены отдельные SQLite, чтение свежих строк и включительные даты.
- M3 candidate — 140 целевых тестов на общих функциях, API и моделях. Проверки виджетов и прямых импортов удалённых страниц сняты. Dashboard API, handoff синхронизации, Coach и plan/fact остаются покрыты `test_m3_sync_ui_contract.py`, `test_web_stack_e2e.py`, `test_swim_coach_journey.py`, `test_planning_week_by_week.py` и `test_planning_service_forecast.py`. Четыре root-скрипта старого app выводили диагностику, а проверки форматирования остаются в `test_ai_coach_output.py`.
- M4/M5 — Ruff, Python import gate, clean install без Streamlit и Plotly, 87 целевых проверок и 48 тестов агрегации, contract extractor и backup/restore. После снятия launcher прошли 6 Playwright-сценариев, включая обе отправки sync со стабом. CLI backup и restore прошли integrity check, штатный запуск показал восстановленную активность. Listener :8510 отсутствовал после прогона.
- Тестовый merge/revert дал исходное дерево `f41cdb5`, восстановленный Streamlit launcher ответил на health. Локальные web lint/build/contract прошли.
- Финальный head `18e5bf5` — GitHub CI полностью зелёный: Contributor-safe pytest 4805 passed, Playwright 170 passed, web contract, Gitleaks, Docker API image. Compose-проверка сохранила SQLite после пересоздания API. Native Codex review — чистый раунд 1/2. [CI](https://github.com/rbctmz/ai_trainer/actions/runs/48269968930)
- Независимое ревью — дефектов кода не найдено; единственная P2-находка (устаревший evidence bundle) закрыта обновлением этого документа, runtime не менялся.
- Изменения API/TypeScript/schema N/A.

## Review Findings

| Severity | Observed и проверка | Решение |
| --- | --- | --- |
| P2 | ExecPlan и эта спецификация на `18e5bf5` ещё содержали незакрытые DoD, «review ожидается», «0 из 2» и «draft PR», хотя CI, Docker job и native review уже зелёные. | Evidence обновлён; runtime не менялся. |
| P3 | PR body утверждал, что независимое ревью и решение владельца ещё впереди. | Описание PR обновлено. |

Дефектов кода, контрактов, схемы или rollback-процедуры независимое ревью не выявило.

## Native Review Rounds

1 из 2: чистый native Codex раунд на `18e5bf5` (`review-gate/codex-clean`). Evidence-обновление меняет только Markdown; финальная проверка гейта — на текущем head.

## Final Verdict

Кандидат готов: runtime проверен, CI и Docker зелёные, native review чистый, evidence обновлён. Открытым остаётся только merge-решение владельца.
