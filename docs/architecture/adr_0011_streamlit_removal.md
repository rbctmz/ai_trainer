# ADR-0011. Удаление Streamlit и переход на web

- **Статус** — Accepted (2026-12-07). Владелец AI Trainer принял решение; реализация — [#847](https://github.com/rbctmz/ai_trainer/issues/847).
- **Дата** — 2026-12-07.
- **Задача** — [#845](https://github.com/rbctmz/ai_trainer/issues/845).
- **Связанные решения** — [ADR-0001](adr_0001_web_primary_ui.md), [ADR-0002](adr_0002_sqlite_primary_store.md), [ADR-0007](adr_0007_mock_ai_demo_acceptance.md).
- **Требования** — [`ASR-MOD-2`, `ASR-MOD-3`, `ASR-DEP-2`](asr_catalog.md).

## Контекст

[Аудит EOL](../streamlit_eol_assessment.md) подтвердил критерии ADR-0001. Изолированная приёмка уже признана dev-инструментом, октябрь и ноябрь 2026 года прошли без пользовательских Streamlit-фиксов, последние доменные агрегаты извлечены в shared Python. Единственный сценарий на перенос из [инвентаризации](../streamlit_eol_surface_inventory.md), явная перезагрузка окна синхронизации, выпущен в web в #838 с улучшением доступности в #842.

За пределами `app.py`, `ui/` и `state/` остаются два тесных стыка. `services/data_cache.py` может брать путь к БД из `state.get_state_manager` и использует `st.cache_data`. Уже работающий web E2E импортирует проверку принадлежности временной БД из старого acceptance launcher. Оператору нужен документированный способ читать диагностику синхронизации после снятия Streamlit-экрана.

## Решение

После принятия ADR FastAPI и Next.js становятся единственным поддерживаемым продуктовым интерфейсом. EOL наступает с merge отдельного PR удаления. До этого действует `maintenance-only` из ADR-0001. Владелец принял решение 2026-12-07 и назначил issue удаления — [#847](https://github.com/rbctmz/ai_trainer/issues/847); исполнитель назначается при старте реализации. Передачу по решению завершает #845.

Сохранённые сценарии принадлежат существующим контрактам web/API и
операторским процедурам, указанным в таблице. #845 отвечает за подтверждение
их исхода до принятия ADR. Назначенное issue удаления отвечает за проверки
этих контрактов при переключении. Ссылки в третьей колонке фиксируют решение
или уже доставленную реализацию каждой поверхности.

| Поверхность из #834 | Итог после EOL и контракт | Evidence / проверка |
| --- | --- | --- |
| Инкрементальная синхронизация | Остаётся `SyncControl` на web Dashboard. | [#834](https://github.com/rbctmz/ai_trainer/issues/834) |
| Полная перезагрузка 7–90 дней | Остаётся явный выбор периода в web `SyncControl`. | [#838](https://github.com/rbctmz/ai_trainer/issues/838), [#842](https://github.com/rbctmz/ai_trainer/issues/842) |
| Сырые счётчики SQLite | Экран снимается. Пользователь смотрит покрытие источников через `DataCoverageCard` и `/api/sync/coverage`. | [#427](https://github.com/rbctmz/ai_trainer/issues/427) |
| Очистка БД | Кнопка снимается. Оператор работает с backup и restore по [runbook SQLite](../sqlite_backup_restore.md). | [#293](https://github.com/rbctmz/ai_trainer/issues/293) |
| Sync logs | Streamlit-просмотр снимается. Оператор читает поток FastAPI и имеющиеся локальные файлы. Команды ниже. | [#845](https://github.com/rbctmz/ai_trainer/issues/845) |
| Backup status | Остаётся `BackupStatusBanner` в web layout. | [#757](https://github.com/rbctmz/ai_trainer/issues/757) |
| Управление чатами | Остаётся `/coach` со списком, rename, archive/restore и delete. | [#834](https://github.com/rbctmz/ai_trainer/issues/834) |
| Dev helpers / Phase 1 seed | Остаются web demo seed и существующие dev-поверхности. | [#256](https://github.com/rbctmz/ai_trainer/issues/256), [#834](https://github.com/rbctmz/ai_trainer/issues/834) |
| Garmin login | Виджет снимается. Остаются конфигурация источников через `.env` и их состояние в `SyncControl`. | [#274](https://github.com/rbctmz/ai_trainer/issues/274) |
| Welcome | Остаются web-маршрут `/` → `/today` и Dashboard onboarding. | [#834](https://github.com/rbctmz/ai_trainer/issues/834) |
| Acceptance runtime | Ручной launcher `run_acceptance.sh` и Playwright-скрипты старого Streamlit снимаются. Изолированный FastAPI/Next.js Playwright E2E остаётся dev-проверкой. | [#625](https://github.com/rbctmz/ai_trainer/issues/625) закрепляет изоляцию, [#845](https://github.com/rbctmz/ai_trainer/issues/845) передаёт замену в issue удаления |

### Диагностика синхронизации

`api/main.py` настраивает логирование в stderr через `utils/logging_setup.py`. При локальном запуске оператор читает терминал `./run_web.sh`. Для Docker и просмотра уже существующих файлов из корня репозитория доступны команды:

```bash
docker compose logs --tail=100 api
find logs -maxdepth 1 -name 'garmin_sync_*.log' -type f -print
tail -n 100 logs/garmin_sync_YYYYMMDD.log
python scripts/doctor_env.py check --runtime --workspace
```

Подставлять имя из вывода `find`, если исторический файл существует. API не обещает создавать такой файл при каждом sync. `doctor_env.py` проверяет работоспособность локального стека. Сырой журнал остаётся операторским артефактом и не публикуется через новый endpoint или web-экран. Файлы `logs/` и исторические результаты приёмки сохраняются.

## План миграции

Выполнить шаги в одном обратимом PR удаления по назначенному issue. Между шагами сохранять проходящие проверки, а перед merge проверять итоговое дерево из чистого окружения.

1. Перенести `validate_acceptance_child_environment(env)` из `scripts/acceptance_launcher.py` в `scripts/scratch_runtime.py`. `scripts/acceptance_launcher.py` импортирует функцию из нового места и продолжает запускать Streamlit до шага 4. Переключить `app.py`, `scripts/_scratch_site/sitecustomize.py`, `services/acceptance_mode.py`, `tests/e2e/conftest.py` и `tests/e2e/swim_acceptance_app.py`. Сохранить проверки принадлежности путей, раздельности семейств SQLite и каталога чатов. На web E2E подтвердить запуск с валидным scope и отказ для подменённого scope или БД до старта приложения.
2. Пока legacy работает, переключить его `load_*` вызовы в `ui/pages/{activities,dashboard,hrv,planning,sleep}.py` и `ui/components/execution_feedback.py` на явный путь выбранной БД. Затем в `services/data_cache.py` сделать `db_path: str` обязательным для `load_activities(days, db_path)`, `load_activities_between(start_date, end_date, db_path)`, `load_hrv(days, db_path)`, `load_sleep(days, db_path)` и `load_daily_health(days, db_path)`. Отклонять пустой путь до создания `Database`. Удалить `_default_db_path`, `_resolve_db_path`, импорт Streamlit и декораторы. Сохранить копирование/преобразование DataFrame, включительные границы точного окна и семантику `Database` для переданного пути. Использовать текущие прямые чтения headless без нового кэша. Проверить два временных SQLite с различными данными и новое чтение после обновления. Если повторный поиск подтверждает, что `data_cache` всё ещё единственный регистратор, одновременно с удалением `ui/components/development_tools.py` на шаге 4 снять `clear_data_caches`, `services/cache_registry.py` и освободившиеся вызовы `clear_caches()` из `services/sync.py` и `services/demo_mode.py`.
3. Перенести проверки по списку в разделе «Миграция тестов». `utils/app_state.py` и `utils/app_state_schema.py` остаются общими. Пока legacy работает, сохранить его тесты в исходном виде либо разделить смешанные модули на проверки общего кода и Streamlit. Удалять Streamlit-проверки вместе с их сценариями на шаге 4.
4. Удалить `app.py`, `ui/`, `state/`, `run.sh`, `run_acceptance.sh`, `scripts/acceptance_launcher.py`, `tests/e2e_acceptance_live.py` и `tests/e2e_acceptance_flows.py` вместе со Streamlit-конфигурацией. После повторной проверки потребителей снять `services/acceptance_mode.py` (bootstrap и reset ручного acceptance) и его запись в `services/__init__.py`. Оставить перенесённую scratch-проверку, web E2E и используемые API настройки изоляции. Связать [#831](https://github.com/rbctmz/ai_trainer/issues/831) с PR удаления для решения владельцем после подтверждения, что локальный smoke больше не поднимает Streamlit на `:8510`. В `scripts/doctor_env.py` заменить runtime/workspace probes на импорты web/API-модулей и актуальные пути исходников. Удалить починку Streamlit protobuf alias, сохранив используемую web Gemini/gRPC конфигурацию. Проверить `scripts/repair_streamlit_proto.py`, `scripts/api_parity_capture.py`, `utils/modern_ui.py`, `utils/streamlit_compat.py`, `utils/visualizations.py`, `.streamlit/`, `setup_env.sh` и `requirements*.txt` по потребителям. Удалить `streamlit` из `requirements.txt` и исключать другие зависимости только при отсутствии активных потребителей. Проверить `.github/workflows/ci.yml` и `Dockerfile.api` на чистой установке. Существующие job names и контрактные проверки оставить рабочими.
5. Обновить `README.md`, `AGENTS.md`, `CLAUDE.md` и `docs/README.md`. `AGENTS.md` остаётся источником команд, `CLAUDE.md` ссылается на него. Просмотреть ссылки на `run.sh`, `run_acceptance.sh`, `streamlit run app.py` и `:8501` в активных quickstart/runbook, включая [Intervals quickstart](../intervals_primary_quickstart.md), [self-hosted](../self_hosted_deployment_execplan.md), [SQLite backup](../sqlite_backup_restore.md) и [документ об изоляции](../database_path_guardrails_slice_spec.md). Добавить датированную запись о фактическом переключении в [EOL-аудит](../streamlit_eol_assessment.md) и [инвентаризацию](../streamlit_eol_surface_inventory.md). Зафиксировать актуальные команды и итог обеих dev-поверхностей с сохранением исходных свидетельств. Код и документация продукта продолжают использовать существующий web/API контракт.

### Миграция тестов

Перед началом реализации получить перечень файлов из корня репозитория:

```bash
rg -l '^[[:space:]]*(from|import)[[:space:]]+(app|ui|state|streamlit)([[:space:].,]|$)' tests --glob '*.py' | sort
rg -n 'acceptance_launcher|acceptance_mode|streamlit_compat|modern_ui|utils\.visualizations|importlib\.|__import__\(' tests --glob '*.py'
```

Вторая команда включает совпадения для ручной проверки, в том числе динамические импорты и код subprocess. Для каждого файла записать в issue удаления исход из следующих групп:

- **API и метрики.** В `tests/smoke/test_api_dashboard.py`, `test_api_dashboard_acwr_contract.py`, `test_signals_engine.py`, `test_dashboard_tsb_zones.py` и `test_dashboard_metrics_anchor.py` заменить `StateManager` на `utils.app_state.make_headless_state` с fixture БД. Сохранить проверки API, сигналов, TSB и метрик. Убрать только вызовы удаляемых страниц, например `test_legacy_dashboard_status_is_anchored`.
- **Смешанные проверки.** В `tests/smoke/test_ai_coach_runtime.py`, `test_ai_tools_proposal.py`, `test_deepseek_provider.py`, `test_deepseek_responses_provider.py` и `test_planning_execution.py` сохранить проверки доменных результатов, адаптеров и tool contracts на headless-импортах. Проверки Streamlit-обёртки, picker и widget state снять при подтверждении соответствующего поведения web или когда сценарий снят. Для `test_post_sync_handoff.py` и dashboard/Coach UI-тестов сохранить наблюдаемый переход и результат sync через существующие API/web проверки. Из `tests/test_main_app_integration.py`, `tests/test_streaming_chat.py`, `tests/test_final_chat_features.py` и `tests/test_improved_formatting.py` перенести защищающие общий контракт assertions в соответствующий API или Playwright-тест, а Streamlit re-export и рендер снять.
- **Legacy-only.** Снять проверки `test_ui_component_exports.py`, `test_ui_page_exports.py`, `test_state_manager_runtime.py`, `test_welcome_garmin_gating.py`, `test_streamlit_width_compat.py` и `test_plotly_theme.py` вместе с их реализациями. В `test_acceptance_mode_service.py` и `test_scratch_entrypoints.py` снять проверки bootstrap/reset ручного лаунчера и обоих удаляемых CLI. Сохранить проверки отказа от чужих путей в общей scratch-проверке и web E2E. В `test_api_state_boundary.py` сохранить инвариант headless импорта и снять проверки регистрации кэша после удаления реестра. В `test_data_cache_runtime.py` заменить проверки fallback и кэша проверками явного пути и свежих чтений.

После переноса повторить поиск и pytest collection. Сопоставить затронутые assertions с оставшимся покрытием и запустить команды приёмки ниже.

Новые команды после переключения из корня репозитория:

```bash
./run_web.sh
curl -fsS http://127.0.0.1:8000/api/health
python -m pytest -m e2e tests/e2e/test_web_stack_e2e.py -q
```

Первые две команды относятся к обычному web-стеку и выполняются в разных терминалах. Третья команда заменяет `ACCEPTANCE_PORT=8510 ./run_acceptance.sh` для воспроизводимой приёмки. Playwright сам поднимает приложение и Chromium на временных данных. Обычный `run_web.sh` использует операторскую конфигурацию и не заменяет механизм временных БД тестов.

## Приёмка PR удаления

Проверять в свежем Python-окружении и с зависимостями из lock-файла web. Для E2E установить Chromium в один и тот же абсолютный `PLAYWRIGHT_BROWSERS_PATH` при установке и запуске, как в `.github/workflows/ci.yml`.

```bash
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
```

Из корня проверить статические импорты в отслеживаемом Python-коде:

```bash
git grep -nE '^[[:space:]]*(from|import)[[:space:]]+(ui|state|streamlit)([[:space:].,]|$)' -- '*.py' \
  ':!archived/**' ':!backups/**' ':!spikes/**' ':!debug/**' ':!examples/**' ':!research/**' ':!output/**'
```

У grep ожидается пустой вывод и код `1`. Отдельно проверить динамические импорты и ссылки на снятые команды в активных entrypoint и документации. Если grep находит совпадение в строке с Python-кодом для subprocess-теста, проверить его смысл. Итоговый gate должен подтверждать отсутствие зависимостей от удалённых модулей, включая импорт через `importlib` и subprocess. Проверить минимум отказ scratch-guard на внешней БД, старт с валидным scope, Dashboard/Coach, наличие управления обоими режимами sync без live-провайдера и запуск с существующей схемой на восстановленной копии SQLite. Для Docker проверить `docker compose ps` и `/api/health` с тем же volume. Если продолжает падать baseline, записать результат на исходном и итоговом SHA и disposition в issue удаления.

## Переключение и откат

Перед merge владелец записывает полный SHA `main` до изменения в PR и проверяет, что rollback PR можно собрать от итогового дерева на тестовой ветке. Решение о снимке — использовать этот SHA без дополнительного тега или долгоживущей ветки. Перед обновлением остановить все процессы-писатели и сделать backup из корня репозитория. При локальном запуске использовать абсолютный путь к фактической БД стека:

```bash
mkdir -p backups
python scripts/sqlite_backup_restore.py backup --database /absolute/path/to/working.db \
  --output "backups/ai-trainer-pre-eol-$(date -u +%Y%m%dT%H%M%SZ).db" --confirm-stopped
```

Для Docker сделать backup в host-каталог после `docker compose down` без флага `-v` по [runbook](../sqlite_backup_restore.md#docker-compose-backup). Запустить обновлённый стек через `./run_web.sh` или `docker compose up -d --build` с прежним рабочим путём или именованным volume. Проверить `/api/health`, ежедневный Dashboard и чтение данных.

Если проверки после переключения не проходят, остановить новый стек. Создать rollback-ветку от актуального `main` и выполнить `git revert -m 1 <merge_sha>` для merge commit или `git revert <commit_sha>` для squash. Опубликовать обратное изменение через обычный PR и после принятия пересобрать окружение из возвращённых requirements. Перезапустить старую версию с тем же рабочим путём БД либо volume. Проверить web health и возвращённую команду `./run.sh` в изолированном окружении. Восстановление backup использовать только при отдельно подтверждённой проблеме с данными, поскольку обычный откат кода сохраняет все записи после обновления.

## Последствия

`ASR-MOD-2` обеспечивается одним продуктовым UI и существующими API и browser gates. `ASR-MOD-3` сохраняет чтение существующей SQLite и действующие форматы интеграций. `ASR-DEP-2` опирается на остановленный backup, проверку запуска с прежним хранилищем и обратимый PR. Ручной экран приёмки, локальный fallback и просмотр журнала в браузере выводятся из поддержки. Отдельных изменений продуктового поведения web/API, схемы, пользовательских данных или истории Git это решение не предусматривает.
