# Удалить Streamlit после перехода AI Trainer на web

Этот ExecPlan ведётся по `.agent/PLANS.md`. Разделы Progress, Surprises & Discoveries, Decision Log и Outcomes & Retrospective обновляются по ходу работы. [Спецификация и ревью](streamlit_removal_slice_spec.md) содержат проверяемые критерии, контракт и evidence bundle.

## Purpose / Big Picture

После [#847](https://github.com/rbctmz/ai_trainer/issues/847) пользователь запускает FastAPI и Next.js командой `./run_web.sh` и продолжает работать со своей SQLite. Оператор читает диагностику API и запускает браузерную приёмку на временной БД. [ADR-0011](architecture/adr_0011_streamlit_removal.md) принят владельцем и задаёт один обратимый PR с пятью этапами. EOL наступает после merge PR удаления.

## Progress

- [x] (2026-12-09) Подтверждены открытый #847, принятый ADR и исходное дерево `f41cdb57bf6993755f3902243cc6b6f2fd3f05a4`. Создан отдельный worktree.
- [x] (2026-12-09) M1. Проверка путей перенесена в общий scratch-модуль, все пять потребителей переключены, launcher продолжает работать.
- [x] (2026-12-09) M2. Явный путь обязателен, legacy-потребители переключены. Проверены две SQLite, свежие чтения и границы окна. Ruff и 47 целевых тестов прошли.
- [x] (2026-12-09) M3. Проверки API и расчётов переключены на общий state, форматирование и отчёт коуча — на доменные модули. Ruff и 140 целевых тестов прошли. Тесты снятых страниц уходят в M4.
- [x] (2026-12-09) M4. Сняты старые entrypoints, зависимости и проверки legacy UI. Doctor проверяет API. Чистая установка прошла без Streamlit и Plotly. Docker-сборка проверяется в CI вместе с health и сохранением SQLite после пересоздания API.
- [x] (2026-12-09) M5. Обновлены команды и runbooks. Штатный web-стек запустился на восстановленной SQLite, оба режима sync проверены в браузере со стабом.
- [x] (2026-12-09) M5. Тестовый merge и `git revert -m 1` дали дерево, равное исходному. Восстановленный launcher прошёл health на временной SQLite. Локальные web lint/build/contract прошли.
- [x] (2026-12-09) M5. Полный CI на `18e5bf5` зелёный: Contributor-safe 4805 passed, Playwright 170 passed, web contract, Gitleaks и Docker API image. Compose-проверка сохранила SQLite после пересоздания API. Native Codex review чистый на `18e5bf5`; независимое ревью подтвердило кандидата и потребовало только обновить evidence, не меняя runtime.

## Surprises & Discoveries

- **Observed** — на исходном дереве `scripts/acceptance_launcher.py` определяет `validate_acceptance_child_environment`. Эту функцию импортируют ранний `sitecustomize.py`, две точки web E2E, `app.py` и legacy-сервис.
  **Inferred** — при удалении файла ранняя проверка и web E2E потеряют импорт. Отсутствие хотя бы одного из этих потребителей опровергло бы соответствующую зависимость.
  **Verified by** — `rg -n 'validate_acceptance_child_environment' app.py scripts services tests` показал все пять потребителей. На M1 все получают ту же функцию из `scripts/scratch_runtime.py`, launcher реэкспортирует её до удаления в M4.
- **Observed** — [#831](https://github.com/rbctmz/ai_trainer/issues/831) фиксирует выбор локального `ai_trainer_env` раньше `PYTHON_BIN` в старом launcher.
  **Inferred** — основной checkout с таким каталогом даёт известный конфликт с тестовой заглушкой, а чистому worktree подойдёт абсолютный путь к подготовленному Python.
  **Verified by** — M1 запускает синтетическую проверку заглушки в чистом worktree без локального `ai_trainer_env`. Проверку исчезновения порта :8510 вести в M5.

## Decision Log

- 2026-12-09, автор. Использовать отдельный worktree и подготовленный интерпретатор по абсолютному пути. Это сохраняет текущие пользовательские файлы и позволяет проверять приёмку без копирования `.env` и рабочих данных.
- 2026-12-09, автор. Перенести функцию без изменения её проверок и с реэкспортом из launcher. Вынесение перед удалением сохраняет прежний импорт и проверяемую границу web E2E.

## Outcomes & Retrospective

M1 завершён. На исходном дереве прошли 14 целевых проверок. Расширенная матрица из шести случаев прошла до переноса функции. После переноса прошли 18 целевых проверок, отдельная проверка health старой команды и 5 Playwright-сценариев. Положительные и отрицательные сценарии работают через общий модуль. M2–M4 сохранили общий runtime и тесты домена. На M5 synthetic backup и restore показали integrity ok. `run_web.sh` прочитал восстановленную активность через API и открыл Dashboard и Coach. Playwright проверил отправку sync без поля days и с days=30. Отсутствие listener на :8510 подтверждено после целевых проверок.

Финальный head `18e5bf5`: CI зелёный (Contributor-safe 4805 passed, Playwright 170 passed, contract, Gitleaks, Docker API image), Compose сохранил SQLite после пересоздания API, native Codex review чистый. Независимое ревью не нашло дефектов кода; единственная находка — устаревший evidence bundle, обновлён этим docs-коммитом без изменения runtime.

## Context and Orientation

`api/main.py` — FastAPI, `web/` — Next.js, `run_web.sh` запускает оба процесса. `app.py`, `ui/`, `state/` и `run.sh` дают legacy fallback. `run_acceptance.sh` запускает изолированный Streamlit через `scripts/acceptance_launcher.py`. Современная браузерная приёмка в `tests/e2e/` сама запускает API и web на временной БД. Scratch scope — временный каталог, чья принадлежность тесту подтверждается дескриптором владельца. Он проверяется ещё до запуска приложения и открытия БД. `utils/app_state.py` — общий state, который нужен API после снятия отдельного пакета `state/`.

## Plan of Work

### M1. Общая проверка временных путей

Перенести функцию из `scripts/acceptance_launcher.py` в `scripts/scratch_runtime.py` вместе с импортом `assert_disjoint_database_families`. Сохранить проверки дескриптора, обоих семейств SQLite, каталога чатов и исходные коды ошибок. Лаунчер импортирует функцию из нового места. В `app.py`, `scripts/_scratch_site/sitecustomize.py`, `services/acceptance_mode.py`, `tests/e2e/conftest.py` и `tests/e2e/swim_acceptance_app.py` переключить импорт. Тест должен доказать, что дочерний Python отказывается запускать main при подмене БД или scope, а валидный scope пропускает выполнение. Старый launcher продолжает проходить сценарий с заглушкой. Прогнать web E2E на временной БД либо записать конкретный локальный блокер и получить результат GitHub CI.

### M2. Явный путь SQLite

Переключить вызовы пяти `load_*` в `ui/pages/{activities,dashboard,hrv,planning,sleep}.py` и `ui/components/execution_feedback.py` на путь выбранной БД. Сделать `db_path: str` обязательным, отклонять пустую строку до `Database()` и удалить fallback и Streamlit-декораторы в `services/data_cache.py`. Подтвердить раздельные чтения двух временных БД, видимость обновления и прежние границы интервала. Остаточные ссылки на clear hook удаляются вместе с потребителями на M4, если поиск подтверждает отсутствие другого регистратора.

### M3. Перенос тестов

Собрать текущий инвентарь импортов командами ниже и по каждому затронутому файлу определить остающийся контракт. Перевести `test_api_dashboard.py`, `test_api_dashboard_acwr_contract.py`, `test_signals_engine.py`, `test_dashboard_tsb_zones.py` и `test_dashboard_metrics_anchor.py` на `make_headless_state`. В смешанных модулях коуча, провайдеров, feedback и post-sync сохранить доменные assertions на Python/API, а браузерные assertions перенести на web при наличии соответствующего сценария. Проверки Streamlit-представления и тесты экспорта страниц уходят в M4. Зафиксировать покрытие каждой смешанной группы по перечню ADR.

### M4. Удаление контура Streamlit

Удалить `app.py`, `ui/`, `state/`, `run.sh`, `run_acceptance.sh`, `scripts/acceptance_launcher.py`, `tests/e2e_acceptance_{live,flows}.py`, `.streamlit/`, legacy-сервис `services/acceptance_mode.py` и связанные тесты. Подтвердить отсутствие активных потребителей legacy-only helpers перед их удалением. Сохранить `utils/app_state.py`, `scripts/scratch_runtime.py`, web E2E и тесты изоляции. Сделать doctor проверкой FastAPI/web, сохранить используемую Gemini/gRPC конфигурацию. Убрать Streamlit из runtime requirements, проверить установки Python и Node, `Dockerfile.api` и имена существующих CI jobs.

### M5. Документация, проверка и rollback

Перевести действующие команды в `README.md`, `AGENTS.md`, `CLAUDE.md`, карте документации и runbooks на web. Добавить датированное состояние переключения к аудиту и инвентаризации, сохранив исторические свидетельства. Проверить synthetic backup/restore и запуск с восстановленной SQLite, оба режима SyncControl и Coach без live-провайдера. Проверить чистую установку, Docker, откат на тестовой ветке и сохранение именованного volume. Записать полный SHA родителя и результаты в PR. #831 передать владельцу с результатом проверки отсутствия listener на :8510 после smoke.

## Concrete Steps

Все команды выполняются из отдельного worktree. Активировать существующее подготовленное Python-окружение или использовать полный путь к его интерпретатору. Для CI завести чистое окружение Python 3.11 и установить dependencies из requirements и web lockfile. Для M1:

    python scripts/run_isolated_tests.py tests/smoke/test_scratch_entrypoints.py::test_acceptance_child_rechecks_environment_before_main tests/smoke/test_scratch_entrypoints.py::test_acceptance_default_runs_in_owned_scope_and_cleans_it tests/smoke/test_scratch_entrypoints.py::test_acceptance_refuses_external_database_before_doctor_or_server tests/smoke/test_acceptance_mode_service.py -q
    python scripts/run_isolated_tests.py tests/smoke/test_scratch_entrypoints.py::test_acceptance_starts_real_isolated_streamlit_health -q
    python -m pytest -m e2e tests/e2e/test_web_stack_e2e.py tests/e2e/test_swim_coach_journey.py -q

Для M3 и M4 найти импорты и ссылки:

    rg -l '^[[:space:]]*(from|import)[[:space:]]+(app|ui|state|streamlit)([[:space:].,]|$)' tests --glob '*.py' | sort
    rg -n 'acceptance_launcher|acceptance_mode|streamlit_compat|modern_ui|utils\.visualizations|importlib\.|__import__\(' tests --glob '*.py'
    git grep -nE '^[[:space:]]*(from|import)[[:space:]]+(ui|state|streamlit)([[:space:].,]|$)' -- '*.py' ':!docs/**' ':!archived/**' ':!backups/**' ':!spikes/**' ':!debug/**' ':!examples/**' ':!research/**' ':!output/**'

Итоговый grep по активному Python возвращает 1 с пустым выводом. Исторические примеры Python находятся в docs и сохраняются. Просмотреть динамические импорты до закрытия gate. Для финальной приёмки:

    python -m pip install -r requirements.txt -r requirements-web.txt -r requirements-dev.txt
    npm --prefix web ci
    export PLAYWRIGHT_BROWSERS_PATH="$(mktemp -d)/chromium"
    python -m playwright install chromium
    python -m ruff check .
    python scripts/run_isolated_tests.py -m 'not live and not debug and not e2e' tests/
    python -m pytest tests/smoke -q
    npm --prefix web run lint && npm --prefix web run build
    npm --prefix web run contract:extract -- --check
    python -m pytest -m e2e tests/e2e -q
    python -c 'from importlib.util import find_spec; assert find_spec("streamlit") is None'
    docker compose build api

## Validation and Acceptance

M1 сохраняет вызов launcher и отказывает до входа в main при чужом пути. M2 сохраняет строки в нужном окне и свежие чтения из указанной БД. M3–M4 сохраняют web/API покрытие, устраняют импорты legacy и позволяют чистую установку. Для M5 выполнить синтетический backup/restore по `docs/sqlite_backup_restore.md`, запустить web с восстановленной копией в отдельной среде и открыть Dashboard, Coach и оба режима SyncControl со стабами. `curl -fsS http://127.0.0.1:8000/api/health` должен вернуть статус `ok` при стандартном порте. Повторить запуск с предыдущим деревом после revert на тестовой ветке. Рабочая БД и live-интеграции находятся вне проверки.

## Idempotence and Recovery

Тесты используют каждый раз собственный scope. Для отката после merge остановить новый стек и применить `git revert -m 1 <merge_sha>` для merge commit или `git revert <commit_sha>` для squash в отдельном PR. Сохранить SQLite и volume. Пересобрать предыдущие requirements и проверить запуск. Реальный backup и остановку writer-процессов владелец выполняет при переключении по ADR. В тесте использовать отдельную копию и отдельный Docker project.

## Artifacts and Notes

Исходное дерево `f41cdb57bf6993755f3902243cc6b6f2fd3f05a4`. Источники решения — [ADR-0011](architecture/adr_0011_streamlit_removal.md), [аудит EOL](streamlit_eol_assessment.md), [инвентаризация](streamlit_eol_surface_inventory.md). Результаты проверок добавляются после каждого этапа.

## Interfaces and Dependencies

`scripts/scratch_runtime.py::validate_acceptance_child_environment(env: dict[str, str]) -> ScratchScope` остаётся общим контрактом изоляции. Загрузчики `services/data_cache.py` принимают явный `db_path: str`. Продуктовый контракт web/API и SQLite остаются прежними. Изменяемые CLI — старые команды fallback и ручной приёмки.

## ASR / risk traceability

ASR-MOD-2 сохраняет общее доменное покрытие и web-контракты. ASR-MOD-3 сохраняет чтение существующей SQLite. ASR-DEP-2 проверяется backup/restore и откатом. ASR-SEC-1 и ADR-0007 сохраняют изоляцию временного запуска без рабочих токенов. ADR-0001 устанавливает web-first, ADR-0002 закрепляет SQLite, ADR-0011 задаёт переход.

2026-12-09 — создан ExecPlan реализации после принятия ADR-0011. В M1 записана эквивалентность поведения до и после переноса.

2026-12-09 — записаны результаты M2–M5, Docker-сборка добавлена в CI, web sync-проверка выполнена через синтетические ответы.
