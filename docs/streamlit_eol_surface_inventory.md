# Streamlit EOL — инвентаризация оставшихся поверхностей (#834)

- **Статус:** инвентаризация от 2026-12-07 и итог в PR удаления
- **Родитель:** [`streamlit_eol_assessment.md`](streamlit_eol_assessment.md),
  `docs/architecture/adr_0001_web_primary_ui.md`
- **Метод:** сверка `app.py`, `ui/` с web-маршрутами `web/app/`, API-контрактами
  `api/routers/` и компонентами `web/components/`. Проверка по коду, не по
  скриншотам.

## Решения по поверхностям

Классы решений:

- **migrate** — нужен owner-issue на перенос до удаления `ui/`;
- **delete-with-ui** — web уже покрывает сценарий либо сценарий осознанно
  снимается; отдельный перенос не нужен;
- **dev-exception** — диагностика/тестирование вне продукта; дальнейшая судьба
  (re-home или retire) фиксируется в ADR об удалении.

| Поверхность | Где | Web-аналог | Решение |
|---|---|---|---|
| Инкрементальная синхронизация | `ui/pages/admin.py::render_data_management_page`, `app.py:173` | `SyncControl` на `/dashboard` (`web/app/dashboard/page.tsx:42,128`) | **delete-with-ui** |
| Явная полная перезагрузка периода (7–90 дней) | `ui/pages/admin.py:150-160` | API поддерживает `SyncRequest.days`, UI передаёт `days` только при явном выборе (`web/components/sync/SyncControl.tsx`) | **migrate** → [#838](https://github.com/rbctmz/ai_trainer/issues/838) (реализовано в этом срезе) |
| Статистика БД (активности/HRV/сон/здоровье) | `ui/pages/admin.py:162-191` | `DataCoverageCard` + `GET /api/sync/coverage` (`api/routers/system.py:96-102`) | **delete-with-ui**: покрытие важнее сырых счётчиков |
| Очистка БД | `ui/pages/admin.py:193`, `app.py:240-266` | нет (осознанно) | **delete-with-ui**: destructive-действие не переносится в продукт; оператор использует `scripts/sqlite_backup_restore.py` |
| Логи синхронизации | `ui/pages/admin.py::render_sync_logs_page` | нет | **dev-exception**: файлы `logs/garmin_sync_*.log` + `scripts/doctor_env.py` |
| Backup status в шапке | `ui/components/backup_status.py`, `app.py:112` | `BackupStatusBanner` в `web/app/layout.tsx:34` | **delete-with-ui** |
| Управление чатами | `ui/components/chat_management.py`, `app.py:152` | `/coach`: список, rename, archive/restore, delete (`web/app/coach/page.tsx`, `api/routers/coach.py:510-547`) | **delete-with-ui** |
| Dev-помощники (seed Phase 1) | `ui/components/development_tools.py` | demo seed в onboarding (`/api/demo/seed`), dev-флаги `/decisions`, `/recovery`, `/showcase` (`web/lib/flags.ts`) | **delete-with-ui** |
| Garmin-подключение в сайдбаре | `ui/components/garmin_connection.py` | env-конфигурация (`GARMIN_EMAIL`/`GARMIN_PASSWORD`, `INTERVALS_ICU_API_KEY`), состояние источников в `SyncControl` | **delete-with-ui** |
| Welcome | `ui/pages/welcome.py` | `/` → `/today`; onboarding с demo seed и подсказкой по источнику (`web/app/dashboard/page.tsx::Onboarding`) | **delete-with-ui** |
| Acceptance-runtime | `run_acceptance.sh` → Streamlit | web E2E (Playwright), изолированный API/web стек | **dev-exception**: ADR обязан либо перевести на web, либо явно вывести из продукта |

## Что это значит для ADR об удалении

1. Единственный `migrate`-пункт — #838 — закрывается этим срезом: период полной
   перезагрузки доступен в web `SyncControl`. После merge блокеров для ADR не
   остаётся.
2. `dev-exception` не блокируют удаление продукта, но ADR должен назвать их
   судьбу: логи синхронизации и acceptance-runtime нельзя молча потерять.
3. `delete-with-ui` фиксируют осознанный отказ от сценария: очистка БД и сырые
   счётчики не переносятся. Для очистки операторский путь — documented SQLite
   backup/restore, для статистики — coverage-карточка.
4. Остаточная граница `services/data_cache.py:59` (`state.get_state_manager`)
   остаётся входом в ADR: после удаления `state/` fallback должен исчезнуть.

## Риски и как они закрываются

- **Потеря полной перезагрузки окна** — закрывается #838.
- **Потеря диагностики по логам** — файлы остаются на диске; путь и команда
  `doctor_env.py` документированы. Если ADR решит удалить и это, нужен
  отдельный read-only endpoint.
- **Потеря destructive-очистки** — принимается: web не должен иметь кнопку
  вайпа БД; оператор работает через backup/restore.
- **Garmin login виджет** — web намеренно конфигурируется через `.env`;
  сценарий «войти паролем в UI» не переносится (совпадает с курсом
  Intervals-primary и ASR-SEC-1).
- **Приёмка** — web E2E уже существует; `run_acceptance.sh` остаётся
  dev-инструментом до ADR.

## Итог для переключения (2026-12-09)

[ADR-0011](architecture/adr_0011_streamlit_removal.md) принят. С момента merge
[PR #850](https://github.com/rbctmz/ai_trainer/pull/850) продукт запускается
через `./run_web.sh`. Ручная приёмка снимается. Web E2E через
`python -m pytest -m e2e tests/e2e -q` самостоятельно запускает изолированный
FastAPI/Next.js. Просмотр логов в Streamlit снимается. Оператор читает stderr
FastAPI, `docker compose logs --tail=100 api` и существующие файлы
`logs/garmin_sync_*.log`. Полная перезагрузка периода остаётся в web под
шапкой Dashboard. Исходная таблица сохранена как свидетельство #834.
