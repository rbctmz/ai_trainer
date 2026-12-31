# ASR Catalog — единая точка истины по quality attributes

M3 cloud backup #757 (implementation candidate, base27e5405): ASR-SEC-1 uses a
metadata-only/path-free CloudBackupStatus GET; ASR-REL-1/3 and DEP-2 use isolated
remote restore plus whole-table fingerprints and actual domain readers; MOD-2
keeps freshness in Python and web as a typed consumer. ADR-0001 reused. Evidence:
`docs/cloud_backup_m3_slice_spec.md`, `test_cloud_backup_api.py`,
`test_cloud_backup_drill.py`, `test_cloud_backup_status_ui.py`. Native review,
owner merge and personal activation remain separate gates.

Статусы на 2026-08-03. Источник сценариев: `architecture_analysis_add3.md` §2.
Правило ведения: новый архитектурный трек (ExecPlan) обязан назвать задетые
ASR в секции «ASR / risk traceability» и обновить здесь статус/проверку.
Подтверждённые открытые улучшения ведутся по стабильным ID в
[`../technical_debt_register.md`](../technical_debt_register.md).

| ID | Сценарий | Приоритет | Как обеспечивается | Как проверяется | Статус |
|----|----------|-----------|--------------------|-----------------|--------|
| ASR-PERF-1 | «Сегодня» < 2 сек с 3 годами данных | High | локальный SQLite, canonical snapshot без provider-вызовов на рендере (`include_provider=False`, #228) | `test_today_snapshot_perf_gate.py` — p95 < 2с на 3 годах синтетических данных (#241) | ✅ |
| ASR-PERF-2 | Коуч: первый токен < 5 сек | High | стриминг SSE; native function calling (#190) убрал маркерный второй проход у поддерживающих провайдеров | `first_token_ms` в SSE `done` (#241) + детерминированный гейт на локальном mock-runtime (TD-007, #352, `COACH_FIRST_TOKEN_BUDGET_MS`); live-провайдер остаётся наблюдением | 🟡→✅ (локальный overhead гейтится; live-недетерминизм остаётся метрикой) |
| ASR-PERF-3 | Инкрементальный provider-sync, дельта дня < 10 сек | Medium | Garmin incremental window; Intervals per-provider/per-domain cursors | smoke sync/cursor-сьюты | ✅ |
| ASR-PERF-4 | Planning preview 16 недель < 10 сек | Medium | детерминированный scheduler без БД внутри цикла (#205); week-by-week reader делает один provider-free reconciliation read на bounded 16-недельном окне (#303) | референс-сборки в smoke; `test_planning_week_by_week.py` пинует cap, isolated browser acceptance — отсутствие disclosure N+1 | ✅ |
| ASR-REL-1 | Reconciliation: ни одна активность или исполнимая тренировка не теряется при перепланировании | High | content-derived session identity + lineage (`replaces_session_id`, #206/#209), append-only match/feedback/delivery ledgers; recovery/near-term мутации повторно материализуют точный catalog prescription; user unmatch retire-ит активный feedback всей superseded match-линии; explicit correction can reassign one complete inactive historical match without rewriting it (#531); reader сохраняет leaf/composite IDs и покрывает факт всех 16 отображаемых недель без расширения provider-I/O (#303); multisport read-проекция сохраняет envelope и все provider-linked этапы без двойного агрегата (#433); revisioned evidence-head CAS не даёт устаревшему Recovery Replan публиковать карточку или мутировать план (#552); modern broken sessions fail closed; recovery evidence identity включает версию правил: proposal штампуется `READINESS_CONFLICT_RULE_VERSION`, claim проверяет штамп независимо от evidence head, а атомарный sweep инвалидирует pending-карточки прежних правил на каждом прогоне (включая `data_gap`) (#557) | `test_recovery_transfer_identity_handoff.py`, twin-матрица identity, `test_recovery_replan_materialization_p1.py`, `test_issue_531_unplanned_activity_reassignment.py`, `test_planning_week_by_week.py`, `test_reconciliation_service_migration.py`, `test_api_planning.py`, `test_intervals_plan_delivery.py`, `test_api_activities_multisport.py`, `test_recovery_replan_loop.py` + `test_recovery_evidence_version.py` | ✅ |
| ASR-REL-2 | Отсутствие данных → data gap, не падение | High | gate-исходы silence/data_gap (#154), `has_plan=false` пробросы (#228/#301–#303); readiness salience учитывает persisted fatigue/recovery и legacy-safe fallback (#315); power-curve enrichment сохраняет кэш при provider failure; неполный multisport lineage оставляет envelope авторитетным и не теряет полученные этапы (#433); execution-role принимает только закрытый planner vocabulary; cognitive guardrails коуча требуют `данных недостаточно`/`сигналы смешанные` вместо выдуманной причинной истории (#465); directional drift использует только explicit event/checkpoint lineage, legacy и неполные связи остаются `data_gap` (#468); data gap не supersede-ит последнее полное recovery-решение (#552); интервенционный канал readiness отделён от описательного: пригодность требует подтверждённо сегодняшнего primary-измерения (сон/HRV/RHR), невалидные числа и измерения без provider-даты дают `data_gap`, provenance следует за значением и не наследуется новым значением (#557); датированное наблюдение `training_readiness` не откатывает метрику назад по дате измерения — writer сохраняет более свежие значение и дату и сообщает об отклонённой записи (#565); отсутствие или нечитаемость времени старта активности дают явный `activity_start_missing`/`activity_lookup_failed`, а непригодный снимок — `ineligible` с безопасной причиной, поэтому ложный pre-activity anchor не публикуется (#562) | smoke-гейты loop/ribbon + `test_readiness_conflicts.py`, `test_planning_active_plan_overview.py`, `test_planning_phase_roadmap.py`, `test_planning_week_by_week.py`, `test_best_efforts.py`, `test_actual_role_contract.py`, `test_api_activities_multisport.py`, `test_ai_coach_runtime.py`, `test_coach_drift.py`, `test_recovery_replan_loop.py` + `test_readiness_model.py` + `test_readiness_snapshot_contract.py` + `test_readiness_conflicts.py` + `test_sleep_metric_provenance.py` + `test_rhr_observation_provenance.py` + `test_hrv_training_readiness_provenance.py` + `test_issue_557_acceptance.py` + `test_recovery_capture_contract.py` + `test_recovery_capture_api_contract.py` | ✅ |
| ASR-REL-3 | Обрыв sync/maintenance не портит частичные данные | Medium | атомарный common-ingest; cursor-after-clean-batch; независимые activity/wellness cursors; SQLite restore через validated temp + atomic replace + pre-restore rollback; единая WAL/busy-timeout политика с race-гейтом (TD-003, #347); отказ производной post-sync capture не откатывает уже сохранённые данные провайдера: терминальный ответ становится `partial` со стабильным warning-кодом, а уже записанная ревизия сохраняет `snapshot_id`/`revision` (#562) | M0/M1 ingest/cursor, M4 wellness rollback, `test_sqlite_backup_restore.py` fail-before-replace и `test_sqlite_concurrency_policy.py` writer+reader + `test_recovery_capture_contract.py` + `test_garmin_sync_service.py` + `test_recovery_capture_intervals.py` + `test_issue_562_acceptance.py` | ✅ |
| ASR-MOD-1 | Новый AI-провайдер без правки основного кода | High | `AIProvider` ABC + фабрика; capability-флаги (`supports_native_tools`, #190) делают расширения аддитивными | capability-матрица в `test_coach_native_tools.py` | ✅ |
| ASR-MOD-2 | Новый компонент дашборда без регрессии | Medium | canonical snapshot проекции (#152/#153); `/planning` читает server-owned overview/week DTO без расчёта доменных метрик в TypeScript (#301–#303); `/activities` получает server-owned multisport group DTO вместо lineage-логики в React (#433); `/today` отдаёт server-owned `freshness`/даты факторов и intervention-поля, а страница только рендерит их (ярлыки, баннер, покрытие факторов) без пересчётов в TypeScript (#557); вердикт post-sync capture считает Python-домен и публикует очищенная проекция API, а `SyncControl` только отображает безопасные значения (человеко-читаемый статус и причина, локальное время или честный fallback, отсутствие идентификаторов и машинных кодов) без доменных расчётов в React (#562) | trust-alignment smoke + planning reader browser/API gates + `test_activities_multisport_ui_contract.py` + `test_readiness_today_freshness_ui_contract.py` + `test_recovery_capture_api_contract.py` + `test_m3_sync_ui_contract.py` | ✅ |
| ASR-MOD-3 | Смена схемы — обратная совместимость | Medium | аддитивные поля чекпойнтов, migrate-on-read (#206), append-only журналы; `intervals_plan_deliveries` добавлен через idempotent DDL и читается вместе с legacy proposal evidence; planning reader добавлен отдельными GET-контрактами без изменения checkpoint schema (#301–#303); coach decision/proposal lineage добавляется nullable migrate-on-start колонками (#468); recovery evidence ownership хранится в аддитивной head-таблице и proposal JSON, legacy rows остаются читаемыми и fail closed (#552); провенанс измерений добавлен аддитивными nullable-колонками (`sleep_score_observed_at`, `total_sleep_observed_at`, `rmssd_observed_at`, `resting_hr_observed_at`, `training_readiness_observed_at`) через migrate-on-start; legacy-строки читаются как `NULL`/`unverified` (#557); `recovery_capture` добавлен аддитивным полем терминального результата, провайдер — аддитивным `input_provenance.capture_provider` без изменения схемы и без миграции: прежние snapshots и episodes читаются без мутации (#562) | legacy-byte-equivalence + planning router/service contracts + `test_intervals_plan_delivery.py` + `test_coach_drift.py` + `test_recovery_replan_loop.py` + `test_sleep_metric_provenance.py` + `test_rhr_observation_provenance.py` + `test_hrv_training_readiness_provenance.py` + `test_recovery_capture_contract.py` + `test_recovery_capture_api_contract.py` | ✅ |
| ASR-SEC-1 | Ключи не в логах/UI/git | High | `.env` вне git, UI скрывает поля, env-fallback; contributor-safe Gitleaks блокирует event range и текущее дерево, runtime probe проверяет detector | `test_secret_scanning_ci.py`; live `Secret scan` в PR #296; revoked historical finding требует отдельной policy ([TD-008](../technical_debt_register.md#td-008--политика-для-отозванного-credential-в-git-history)) | 🟡 |
| ASR-SEC-2 | Basic Auth перед публичным доступом | High | Caddy + Basic Auth в self-hosted стеке | деплой-чеклист | ✅ |
| ASR-DEP-1 | `docker compose up` поднимает весь стек | High | compose + `/api/health` + healthcheck (уже реализованы) | самопроверка compose | ✅ |
| ASR-DEP-2 | Обновление без потери данных | High | SQLite в named volume; append-only чекпойнты; stopped-service Backup API snapshot, integrity check, atomic restore и pre-restore rollback (#293) | `test_sqlite_backup_restore.py`: clean-volume domain drill + rollback/failure gates | ✅ |

## Today auto-sync (#944)

Candidate reuses ASR-PERF-1/3, REL-2/3, MOD-2/3, SEC-1: the Today read stays
provider-free and the UI opens from the local snapshot; a separate local status
read and bounded incremental job use the existing single-process manager.
Per-source persisted attempt receipts and opt-out use `user_settings` (full
reset removes them); no new measurement timestamps, historical overrides, or
credential prompts. Provider window readers reject missing/old cursors even if
reset after admission. Evidence: [slice spec](../today_auto_sync_944_slice_spec.md),
`test_today_auto_sync.py` (smoke and E2E), existing cursor/recovery-capture,
contract, and Today performance gates. CI, independent review and live rollout
remain separate.

## Local launch boundary (#938)

ASR-SEC-2 and ASR-DEP-1: the local Bash launcher and npm dev/start bind
explicitly to IPv4 loopback; the Docker web image uses an explicit
container-private listener behind authenticated Caddy. No LAN mode or data
change. Candidate evidence is in [the #938 ExecPlan](../local_loopback_938_execplan.md);
review and live rollout are separate.

## Source-bound swimming drafts (candidate #769, parent #762)

This bounded Domain/API slice applies existing ASRs without promoting their global
status. ASR-REL-1/2: preserve original source, nested prescription, ranges and
unknown distance; unresolved/source gaps remain explicit. ASR-MOD-2/3: shared
V2 rules plus additive tables/version dispatch, frozen V1 canonical hash and
receipts unchanged. ASR-REL-3/DEP-2: append-only revisions, writer-transaction
CAS/preview binding/common-confirm gate, reset and SQLite Backup API restore.
ASR-SEC-1: no provider/credential I/O; private source excluded from validation
errors and public fixtures. Evidence: test_swim_program_v2.py,
test_swim_import_store.py, test_api_swim_imports.py plus M1/catalog regressions.
Coach/web/calendar/watch delivery and live-model quality are not proved here.
Contract: ../swim_import_draft_slice_spec.md; full plan: ../swim_coach_import_execplan.md.

## Source-bound swimming Coach (candidate #771)

Uses the M2B draft authority without adding another domain store. ASR-MOD-2/3:
dedicated import endpoint and adapter; old Coach request and default native/
marker behavior unchanged. REL-1/2: immutable source before provider resolution,
bounded parse/patch, explicit unsupported/errors and readback after partial
failure. SEC-1: source/id/actor/save/send are outside model authority; safe errors
and no free-form AI completion claim. Existing M2B REL-3/DEP-2 receipts/reset/
restore remain the state boundary. Evidence: test_swim_coach_tools.py,
test_api_swim_coach.py and native/runtime/M2B regressions. Live understanding,
provider schema acceptance and browser acceptance remain separate evidence.
Spec: ../swim_coach_tools_slice_spec.md. This does not promote global ASR status.

## Planning preview → confirm (delivered S1; #685 / #691, parent #677)

Статус на 2026-10-17: **S1 реализован и принят; #691 слит как `93fa4f4`
после clean native review, явного human acceptance и GREEN gates/CLEAN**.
Этот подраздел не меняет статусы ранее реализованных механизмов в таблице выше.
Контракт: [`planning_preview_confirm_slice_spec.md`](../planning_preview_confirm_slice_spec.md).
Порядок реализации: [`planning_preview_confirm_execplan.md`](../planning_preview_confirm_execplan.md).

- **ASR-REL-1/2**: сохраняется замороженный результат preview после
  проверки актуальности входов; checkpoint, настройки и receipt подтверждения
  записываются одной SQLite-транзакцией. Повтор возвращает исходный результат,
  не активируя исторический план; stale/corrupt требуют явного безопасного исхода.
- **ASR-MOD-2/3**: сервер владеет семантикой, web передаёт идентификатор preview.
  Хранилище аддитивно, legacy checkpoint читается без миграции JSON; старый
  неподтверждённый raw-build write намеренно отклоняется. Только build-предложения
  Коуча включены в адаптацию, остальные типы не мигрируют.
- **ASR-PERF-4**: расчёт вне writer lock, подтверждение без пересборки и provider
  I/O; критерий reference-preview 16 недель <10 с сохранён. Границы выполненных
  измерений указаны в S1 evidence bundle.

Проверки выполнены в `test_planning_build_confirmation.py`,
`test_planning_build_confirmation_storage.py` и изолированном web E2E, включая
dependency freshness, реальную конкуренцию, rollback, lost-response replay,
reset/retention и API↔TS. Точные выполненные проверки и ограничения live rollout
собраны в [`planning_preview_confirm_acceptance.md`](../planning_preview_confirm_acceptance.md).
После merge на неизменном дереве прошли 51 confirmation/replay cases; это
синтетическое подтверждение, а не live migration/provider или пользовательская
UX-приёмка. ADR-0001 переиспользуется.

## Planning cycle lifecycle (delivered S2; #693 / #701, parent #677)

Статус на 2026-10-19: **Class A, M2 storage/projection, M3a commands, M3b exact build, M3c writer guards и M4 readers/UI реализованы;
полный синтетический lifecycle/API/UI GREEN; native 2/2 clean, human review принят, #701 слит как 5f3b738**.
S1 #685/#691 уже слит как `93fa4f4`; S2 отдельно задаёт выбор/закрытие цикла,
явный исход события и новый календарь. Контракт:
[`planning_cycle_lifecycle_slice_spec.md`](../planning_cycle_lifecycle_slice_spec.md),
план: [`planning_cycle_lifecycle_execplan.md`](../planning_cycle_lifecycle_execplan.md).

ASR-REL-1/2: реализованы сохранение legacy ledger IDs, cycle namespace для новых
sessions/legs без cross-cycle lineage, честные indeterminate и
unknown outcome, отсутствие backdated new assignments. ASR-MOD-2/3: единый Python
selector вместо MAX(checkpoint), conservative legacy import и guards всех
current writers без потери historical reads. ASR-DEP-2: аддитивная atomic
migration/reset/Backup API restore. S1 receipt/replay переиспользуется; новый
selection revision защищает close/switch при том же raw checkpoint.

M1 фиксирует 14 behavioral и 26 preliminary protocol RED. M2 подтверждён
58 новыми storage/projection проверками: atomic migration/rollback, неизменные
legacy JSON/ledger rows, явный selector, boundaries/timezone, unknown scope,
reset/restart/Backup API. M3a добавляет API/TS contracts и явные close/outcome/scope
commands: retained identity, CAS/replay, rollback, append-only receipts, scoped
historical declarations. Независимый M3a review READY после correction
`b5807ad` (закрытие indeterminate с nullable checkpoint CAS); 222 focused GREEN.
M3b добавляет retained v2 lifecycle, атомарную замену/редактирование, namespace
sessions/legs и фактические календарные границы. Независимое review exact
`aedba20..5f5d2dd`: READY для M3b, 473 focused GREEN; author contributor-safe
3591 passed / 14 skipped / 68 deselected (четыре известные M4 reader assertions
исключены дополнительно к стандартным markers). M3c добавляет selected-cycle CAS
для остальных prescription writers и explicit restore ownership; independent
review `5bd782e..cc8d900` READY, 642 focused GREEN; author pinned contributor-safe
3645 passed / 14 skipped / 68 deselected с теми же четырьмя M4 reader exclusions.
M4: shared current/history readers, provider selection до I/O и UI. Независимый
full + scoped review закрыл пять P2; дополнительный provenance proof CLOSED на
`aeff866`. Final contributor-safe 3665 GREEN; 36 isolated M4/S1 browser checks
GREEN, lint/build/contracts GREEN. M5 общий кандидат на неизменившемся main
`93fa4f4`: 540 focused, 82 contract, 3673 contributor-safe и все 58 E2E GREEN;
writer-specific полный snapshot всех таблиц/Coach rollback — 62 GREEN.
Evidence: [общая приёмка](../reports/2026-10-19-issue-693-s2/README.md).
M5 закрыт после native/current-head CI, явного human acceptance и GREEN Review gate/CLEAN. Финальный accepted head 4f612dc, merge 5f3b738; post-merge outcomes записаны отдельно в engineering_process_metrics.md. Личный rollout и пользовательская UX-приёмка не выполнялись.
Следующие checkpoint-измерения относятся к промежуточным M2–M4 до M5. Независимый M2 review: READY после
scoped correction `69a2623` (DELETE guard immutable associations + atomic reset),
77 focused GREEN. Contributor-safe contour с явным исключением M1 RED-модулей:
3427 passed / 14 skipped / 64 deselected; отдельный merge не разрешён.
ADR-0001 переиспользуется, provider writes/live DB/общий UI redesign исключены.

## Comparable-session engine (ASR-REL-1/2, ASR-PERF-2, ASR-MOD-2/3; #500)

The post-workout surface and AI coach share one server-owned, read-only
comparison projection. Candidate identity comes from canonical activities and
latest plan/fact matches; exact stimulus comes only from the matched immutable
checkpoint's versioned `definition_snapshot.step_builder_key`. Missing stimulus,
split/composite actuals, incompatible duration/intensity/structure, or weak
source rows become stable data gaps instead of a plausible nearest workout.

- **ASR-REL-1**: canonical activity ids and checkpoint-linked session ids retain
  split activity and plan lineage; v1 never aggregates multiple actual ids.
- **ASR-REL-2**: no cross-sport fallback, no name-based stimulus inference, and
  no trend/causal permission. One comparison carries explicit guardrails.
- **ASR-PERF-2**: the coach tool performs only bounded local SQLite reads over a
  capped 730-day default window and never calls a provider.
- **ASR-MOD-2/3**: pure selection lives in `models/comparable_sessions.py`; the
  service joins existing persistence, while API/TypeScript fields are additive
  and no schema or backfill is introduced.

Verification: `tests/smoke/test_comparable_sessions.py`, post-workout feedback
and native coach-tool suites, contract extractor, web lint/build, full smoke,
and contributor-safe pytest.

## Active Planning reader (ASR-REL-1/2, ASR-PERF-4, ASR-MOD-2/3; #301–#303)

`/planning` разделяет чтение и мутации: активный append-only checkpoint
открывается через reader-вкладки Overview, Weeks и Execution, а build/edit,
adjust и export остаются явными действиями. При отсутствии checkpoint UI
возвращается к onboarding первого плана.

- **ASR-REL-1**: week DTO переиспользует `plan_days` и канонический
  `reconciliation_at`, сохраняя parent index, `session_id`, composite/brick
  legs и export semantics. Локальный provider-disabled снимок покрывает все 16
  отображаемых недель; provider-backed reconciliation сохраняет cap 12 недель.
- **ASR-REL-2**: no-plan, malformed checkpoint, rest, unplanned и ambiguous
  evidence выражены отдельными состояниями; отсутствующий факт не превращается
  в синтетическое выполнение. Roadmap принимает только семидневный post-plan
  bridge, поэтому далёкая B/C-цель не растягивает текущий план.
- **ASR-PERF-4**: `GET /api/planning/week-by-week` bounded до 16 недель и делает
  один reconciliation read без provider I/O; раскрытие прошлых недель не
  запускает новые API-запросы.
- **ASR-MOD-2/3**: `GET /api/planning/overview` и
  `GET /api/planning/week-by-week` — аддитивные server-owned проекции над
  существующим checkpoint, без новой схемы хранения и без дублирования
  training/reconciliation math в браузере.

Проверка: `test_planning_active_plan_overview.py`,
`test_planning_phase_roadmap.py`, `test_planning_week_by_week.py`,
`test_api_planning_router_contract.py`, `test_plan_actual_reconciliation.py`,
`test_reconciliation_service_migration.py`; Next lint/build и изолированная
browser-приёмка 1280/390 px без overflow, console errors и disclosure N+1.

## TD-002: contributor-safe secret scanning (ASR-SEC-1; #295, закрыт)

PR #296 добавил отдельный least-privilege workflow: immutable SHA для
`actions/checkout` и `gitleaks/gitleaks-action`, только `contents: read`, без
`pull_request_target`, application secrets и write-разрешений. Gitleaks
проверяет полный commit range события и текущее дерево; runtime-only synthetic
probe доказывает, что scanner действительно возвращает leak-detection exit code,
не сохраняя тестовый токен в git.

Одноразовый full-history audit обнаружил legacy password-shaped candidate без
доказательств false positive. Значение не выводилось и не добавлено в baseline;
credential ротирован, две текущие archived debug-копии удалены после отдельного
binary-attributes prerequisite PR #297. Атрибуты подавляют local diff, но
GitHub всё равно показывает удаление; оно опубликовано только после ротации.
Четыре current-tree исключения ограничены точными fingerprint и проверены как
пустой env assignment,
placeholder, документационный Basic Auth пример и error-kind assertion.
Preventive CI смержен в `557cfe9`; post-merge push в `main` прошёл в run
`30382483216`. TD-002 закрыт, а решение по уже отозванному значению в истории
перенесено в TD-008. Поэтому ASR-SEC-1 остаётся 🟡.

## Intervals-primary ingest (ADR-0008; ASR-REL-3, ASR-MOD-3, ASR-PERF-3; #269)

Трек «другой атлет на своих данных через Intervals.icu» (ExecPlan
`docs/intervals_primary_handoff_execplan.md`, ADR
`docs/architecture/adr_0008_intervals_activity_ingestion.md`) вводит provider-link
модель приёма активностей из нескольких источников. Задетые ASR:

- **ASR-REL-3** (обрыв sync не портит частичные данные): `ingest_provider_activity`
  пишет canonical + provider-link + `source_tss`-проекцию в ОДНОЙ
  SQLite-транзакции — сбой не оставляет ни полу-записи, ни orphan-link. Курсор
  двигается ОТДЕЛЬНО, лишь после успешного batch/window (`ingest_provider_batch`),
  не в per-activity транзакции — сбой в середине batch'а не оставляет данные за
  курсором, повтор идемпотентен. Проверка (M0): schema RED→GREEN + ingest-атомарность
  (no-orphan) + batch-failure (cursor).
- **ASR-MOD-3** (смена схемы обратно-совместима): миграция `activity_provider_links`
  аддитивна и идемпотентна; `canonical_activity_id` = существующий `activity_id`,
  потребители не ломаются. Проверка: `test_activity_provider_links_schema.py`
  (RED→GREEN, M0).
- **ASR-PERF-3** (инкрементальный sync): per-provider/per-domain курсоры не
  раздувают окно при activity-only Intervals-синке.

Статус: M0 (#269) — схема + CHECK-констрейнты + `PRIMARY_ACTIVITY_SOURCE` (fail-fast),
common-ingest (`services/activity_ingest.py`: `normalize_provider_activity`,
per-activity атомарный `ingest_provider_activity`, batch-level `ingest_provider_batch`
с cursor-after-batch, офлайн `backfill_provider_links`). Каноническая = детерминированная
ПРОЕКЦИЯ набора связей (per-link `provider_payload`), поэтому слияние/ambiguous/смена
identity — без потерь и order-independent; `source` → garmin только по точному whitelist.
Обязательные матрицы (`test_activity_ingest.py`, 33 tests): order-independence,
backfill-стабильность, batch-cursor на сбое, ingest no-orphan, ambiguous order-independent,
identity-change reproject, атомарный rollback. Подключение реальных источников — M1.

### M3 handoff: source-agnostic UI и Docker quickstart (#272)

M3 расширяет Intervals-primary трек на продуктовую и deploy-поверхность
(`docs/intervals_primary_m3_slice_spec.md`):

- **ASR-SEC-1**: `GET /api/sync/providers` возвращает только configuration flags
  и безопасную metadata; explicit Intervals probe возвращает bounded summary
  (`ok`, `source`, `calendar_count`). API key и ответы провайдера не попадают в
  UI. Проверка: `test_m3_sync_provider_api.py`.
- **ASR-DEP-1**: `docs/intervals_primary_quickstart.md` фиксирует воспроизводимый
  Intervals-only запуск через Docker Compose; конфигурация проверяется
  `docker compose config --quiet` и `test_m3_quickstart.py`.
- **ASR-DEP-2**: quickstart использует существующий named SQLite volume,
  документирует сохранение данных при обычном `down` и помечает `down -v` как
  destructive. Offline backup/restore и проверяемый restore drill завершены
  позднее в #293; актуальный runbook —
  [`sqlite_backup_restore.md`](../sqlite_backup_restore.md).
- **ASR-MOD-2**: reusable `web/components/sync/SyncControl.tsx` потребляет
  явный provider API contract; dashboard не выводит источник из несвязанных
  метрик и не дублирует Garmin-specific логику. Проверка:
  `test_m3_sync_ui_contract.py` и browser handoff.

Статус: M3 завершён; Intervals-only путь от пустой SQLite через sync и planning
onboarding до плана в `/planning` и `/today` подтверждён hermetic API-тестом и
изолированной browser-вертикалью.

### M4 wellness: metric provenance и атомарный доменный cursor (#273)

M4 добавляет bounded `GET /wellness` и чистую mapping-границу
`services/wellness_ingest.py`: `hrv` трактуется только как rMSSD (мс),
`sleepSecs` — как минуты сна, `restingHR` — как пульс покоя. `hrvSDNN`,
provider readiness и готовые CTL/ATL намеренно не входят в канон.

- **ASR-REL-2**: отсутствующие метрики остаются data gap; этапы сна не
  синтезируются. Readiness считается полным по каноническим sleep/HRV/RHR и не
  требует Garmin-only `training_readiness`.
- **ASR-REL-3**: HRV, сон, RHR и `(provider, wellness)` cursor коммитятся одной
  SQLite-транзакцией. Malformed/provider error держит только wellness cursor,
  не откатывая чистый activity-домен.
- **ASR-MOD-2**: Sleep/HRV API возвращают metric-scoped provenance;
  web-поверхности не ветвятся по Garmin как по обязательному источнику.
- **ASR-MOD-3**: `rmssd_source`, `total_sleep_source`,
  `resting_hr_source` добавляются migrate-on-read с
  `legacy_unknown`, без переписывания legacy-значений.
- **ASR-PERF-3**: отдельный per-provider/per-domain cursor ограничивает
  повторную выборку wellness.

Проверка: `test_m4_intervals_wellness.py` (mapping/fail-closed, legacy schema,
atomic rollback, order independence, independent cursors, readiness, API/UI)
и существующая Garmin/readiness regression.

### M5 Garmin demotion: source-aware presentation contract (#274)

M5 завершает Intervals-primary трек только на presentation-границе:
`services/sync_providers.py` выдаёт Intervals.icu первым и безопасное описание
роли каждого источника; `web/lib/sourceLabels.ts` является единой точкой
преобразования provenance в пользовательские подписи.

- **ASR-MOD-2**: Sleep/HRV/Dashboard/Profile больше не дублируют provider
  branches; новый canonical source label добавляется в одном formatter.
- **ASR-MOD-3**: схема, provider-links и backfill не меняются. История владельца
  сохраняется существующими M0/M1 ingest regression suites.
- **ASR-REL-2**: неизвестный или legacy source деградирует в
  «источник не сохранён», а не ломает UI и не раскрывает техническое значение.

Проверка: `test_m5_garmin_demotion.py`, M3/M4 source regressions, Next lint/build
и изолированная browser-приёмка пустого Dashboard. Статус: M5 завершён.

### Data coverage inventory: local aggregate diagnostic (#427)

`GET /api/sync/coverage?days=30|90` и постоянная карточка Dashboard показывают
покрытие канонического локального набора без чтения provider API на рендере.

- **ASR-PERF-1**: запрос ограничен выбранным 30/90-дневным окном и читает только
  SQLite presence/provenance; на локальной 90-дневной истории контрольный замер
  выполняется за единицы миллисекунд.
- **ASR-SEC-1**: контракт содержит только counts, календарные даты и source labels;
  значения health-метрик, имена/ID активностей, provider payload и credentials не
  сериализуются.
- **ASR-MOD-2**: активности имеют event-grain (`canonical_count`, пересекающиеся
  `provider_link_counts`), а ежедневные сигналы — day-grain (`observed_days`,
  `missing_days`, `coverage_pct`). UI не смешивает отсутствие тренировки с
  пропуском ежедневной метрики.
- **ASR-REL-2**: день считается покрытым только при non-null каноническом значении;
  `steps=0` остаётся валидным наблюдением. Источник берётся из metric-scoped
  provenance полей, поэтому карточка описывает сохранённый канон, а не сырой
  ответ провайдера.

Проверка: `test_data_coverage.py`, `test_data_coverage_ui_contract.py`, Next
lint/build и contributor-safe smoke suite.

### Multisport activity grouping: event-grain list and stage disclosure (#433)

`models/activity_lineage.py` является общей read-only границей для Garmin
multisport envelope и явно связанных Intervals.icu этапов. `GET /api/activities`
выдаёт одно событие верхнего уровня, сохраняет этапы в аддитивном `segments`, а
web раскрывает их без provider-вызова. Сырые canonical/provider-link строки не
переписываются.

- **ASR-REL-1**: ни envelope, ни linked stages не теряются; полная положительная
  тройка swim/bike/run использует сумму этапов TSS один раз, в том числе transitions.
- **ASR-REL-2**: partial lineage не подменяет load неполной суммой — envelope
  остаётся авторитетным, а полученные этапы всё равно видимы. Unlinked same-day
  тренировка не группируется по эвристике даты или спорта.
- **ASR-MOD-2**: completeness и lineage определяет Python-проекция, а React
  потребляет типизированные `group_kind`, `group_label`, `segments`; CTL/ATL и
  list totals используют одну shared-дефиницию provider lineage.

Проверка: `test_api_activities_multisport.py`,
`test_multisport_training_load.py`, `test_activities_multisport_ui_contract.py`,
Next lint/build и browser acceptance 1280/390 px.

### Garmin activity structure without Intervals.icu (ASR-PERF-3, ASR-REL-2, ASR-MOD-3)

Garmin-синхронизация сохраняет компактные круги `lapDTOs` в общем локальном
кэше структуры активности. Карточка `/activities` читает их без provider-вызова,
поэтому Intervals.icu больше не обязателен для базовой структуры факта.
Круги Garmin и определённые интервалы Intervals.icu хранятся раздельно и
показываются вместе: ни один источник не скрывает структуру другого.

- **ASR-PERF-3**: используется ограниченная точка API кругов, а не секундные
  потоки; отдельно сохранённые круги исключают повторные запросы.
- **ASR-REL-2**: ошибка или пустой ответ не отменяет сохранение основной
  активности и не удаляет предыдущую структуру.
- **ASR-MOD-3**: общий JSON-контракт расширен полями `source`,
  `intensity_type` и `garmin_laps` без миграции таблицы и с поддержкой старого
  кэша.

Проверка: `test_garmin_activity_intervals.py`, `test_activity_intervals.py`,
Garmin/common-ingest/plan-vs-fact regression suites, полный smoke-набор,
Next lint/build и браузерная приёмка реальной Garmin-only активности с 7 кругами.

### Сопоставление этапов плана с кругами устройства (ASR-REL-1/2, ASR-MOD-3)

Карточка активности сопоставляет непрерывную временную шкалу факта со всеми
этапами плана. Несколько соседних кругов Garmin или участков Intervals.icu могут
составлять один плановый этап: границы выбираются по порядку и минимальному
суммарному отклонению длительности. Если источник вернул только отдельные
усилия без непрерывных временных смещений, сохраняется осторожное
сопоставление рабочих этапов один-к-одному.

- **ASR-REL-1**: автоматические круги внутри длинного этапа не превращают
  выполненную работу в «нет факта».
- **ASR-REL-2**: разреженные или неполные данные не растягиваются искусственно
  на разминку и заминку; интерфейс показывает ограниченный режим сравнения.
- **ASR-MOD-3**: контракт расширен полями `alignment_mode`, `step_matches` и
  сводкой по всем этапам, при этом прежние `matches` и `summary.matched`
  сохранены для существующих потребителей.

Интенсивность сравнивается в метрике планового этапа: скорость относительно
порогового темпа для бега/плавания, мощность относительно FTP для велосипеда
или пульс относительно LTHR для пульсового назначения. Полосы плана и факта
используют эту единую шкалу высоты; цвет факта показывает попадание в целевой
диапазон, а исходные круги внутри сгруппированного этапа остаются видны как
тонкие разделители. При отсутствии нужного порога оценка интенсивности явно
недоступна и не подменяется номером зоны провайдера.

Проверка: `test_plan_vs_fact.py`, включая живой сценарий 5:15 / 19:15 /
5:15 / 5:15 против шести непрерывных участков, Next lint/build и браузерная
приёмка активности `23958642824`.

### Running threshold pace: единицы, provenance и safe fallback (#308)

Профиль Intervals.icu теперь отделяет provider-unit от planning-unit:
`sportSettings[Run].threshold_pace` принимается как м/с, строго валидируется и
хранится в явном каноническом поле
`threshold_pace_seconds_per_km`. Планировщик преобразует это поле в существующий
catalog-input `threshold_pace` только в момент явной сборки нового плана.

- **ASR-MOD-3**: три nullable поля athlete-profile добавляются migrate-on-start
  без переписывания legacy-снимков; тест поднимает реальную старую схему и
  проверяет повторную инициализацию.
- **ASR-REL-1**: profile-sync не вызывает build/repair/delivery и не меняет
  append-only planning checkpoint. Частичный ответ сохраняет последнее валидное
  значение вместе с его исходными `source`/`synced_at`, не выдавая carry-forward
  за свежую provider-наблюдаемость.
- **ASR-REL-2**: строгая цепочка остаётся
  `threshold pace → LTHR → relative RPE`; malformed, ambiguous или
  неправдоподобный темп не ломает построение плана и не затирает валидный.

Проверка: `test_athlete_profile.py` (mapping, bounds, migration,
carry-forward/no-checkpoint-mutation), `test_api_planning.py` (вертикальная
матрица pace/LTHR/RPE), `test_intervals_plan_delivery.py` (`/km Pace` round-trip) и
`test_running_threshold_pace_ui.py` (проверяемое основание цели до отправки).

### Порог ЧСС в назначениях по дисциплинам (#735)

[Спецификация](../issue_735_sport_lthr_slice_spec.md) и
[план работ](../issue_735_sport_lthr_execplan.md) уточняют ветку LTHR из #308.

- **ASR-MOD-3, ASR-REL-3**. Один столбец `athlete_profile.lthr_by_sport_json`
  добавляется при открытии БД. Три значения или причины их отсутствия принадлежат
  одному снимку. Источник и время чтения профиля общие. Старая строка не даёт
  подтверждения дисциплины. Успешный частичный импорт не переносит старый пульс.
- **ASR-REL-2**. Беговой шаблон сначала проверяет темп, затем порог ЧСС бега,
  затем использует шкалу усилия RPE. Велосипед и плавание сохраняют выбор по FTP
  и CSS. Выбор порога для фактической нагрузки уточнён в M7 ниже.
- **ASR-REL-1, ASR-PERF-4**. Сборка использует тот же транзакционный снимок.
  Подтверждение сверяет отпечаток, включая карту дисциплин и отдельную
  версию правила ЧСС. Идентификаторы прежних заданий по мощности и темпу
  сохраняются при тех же входах и одинаковых шагах. У принятого задания
  сохраняются выбранный спорт, число, источник и время. Восстановление опирается
  на само задание, дополнительных запросов к провайдеру нет.

Проверки покрыты `tests/smoke/test_sport_lthr_{import,planning,lifecycle}.py`,
контрактными сценариями профиля и `tests/e2e/test_threshold_dashboard.py`.

### Ручной порог ЧСС для каждой дисциплины (#887 M7)

[Матрица перехода](../issue_887_m7_lthr_slice_spec.md) уточняет источники #735
для локального расчёта по среднему пульсу и для новых назначений.

- **ASR-REL-2/3, ASR-MOD-3**. Выбор в Python для каждого вида спорта идёт
  от закреплённого значения к подтверждённому импорту этой дисциплины.
  Для нагрузки допустима также настройка окружения или встроенный порог.
  Скаляр старого профиля без карты допустим только в велосипедном расчёте
  и совместимом чтении. У цели бега сохраняется приоритет темпа и запасной
  вариант по усилию. Велосипед и плавание сохраняют выбор по FTP и CSS.
- **ASR-REL-1, ASR-PERF-4**. В одном снимке превью с исходным профилем
  зафиксированы активные ручные пороги, их время и идентификаторы событий.
  Повтор не меняет идентичность. Подтверждённое назначение восстанавливается
  по сохранённым данным. Для факта учитывается ручная запись на доказанный
  момент старта. История порогов читается один раз на проход восстановления.
  Действующие записи не меняют расчёт прошлых тренировок задним числом.
- **ASR-SEC-1, ASR-DEP-2**. Событие и запись аудита без числовых значений
  фиксируются в одной транзакции выбранной базы. Общая резервная копия
  сохраняет журнал. Откат и проверки описаны в [плане M7](../issue_887_m7_lthr_execplan.md).

### Оценка порога ЧСС по истории (#953)

[Правила и матрица](../issue_953_lthr_history_slice_spec.md) дополняют #887.
В истории ищем повторяемые усилия для решения атлета о ручном пороге.

- **ASR-REL-1/2, ASR-MOD-2/3**. В одном снимке Python сопоставляет
  канонические тренировки с текущей опорой своего спорта. Один голос за день,
  до пяти дней за 90 завершённых суток, отказы при нехватке, давности или
  несовпадении наблюдений. Ни один порог ЧСС не служит входом отбора.
  Нет запроса к провайдеру, фонового пересчёта и нового хранимого состояния.
- **ASR-REL-3, ASR-SEC-1, ASR-DEP-2**. Отдельная команда после предпросмотра
  повторяет расчёт под блокировкой записи. Смена доказательств, области,
  источника или ручного решения делает подтверждение недействительным.
  Успех атомарно добавляет ручное событие #887 и обезличенную запись аудита.
  Сброс и восстановление используют тот же журнал.
- **ASR-PERF-4**. В настройках один запрос загружает историю, кэш отрезков
  и ответы об усилии сразу для трёх видов спорта. На страницах «Сегодня»
  и «Обзор» эта выборка не выполняется. Проверки указаны в
  [плане #953](../issue_953_lthr_history_execplan.md).

### Swim TSS по темпу (sTSS) и CSS-порог (#362)

Плавание оценивается TrainingPeaks-style sTSS: `hours × IF³ × 100`, где
`IF = CSS-темп / средний темп` (обе в секундах на 100 м). Порог (CSS) приходит
из `sportSettings[Swim].threshold_pace` Intervals.icu (скорость в м/с) и
хранится в явном каноническом поле `swim_threshold_pace_seconds_per_100m` с
provenance `_source`/`_synced_at`. Каскад swim: `pace_tss_swim` →
`hr_zone_tss_swim` → `hr_tss_swim` → `heuristic_duration_swim`.

- **ASR-MOD-3**: три nullable swim-поля athlete-profile добавляются
  migrate-on-start без переписывания legacy-снимков; реальная старая схема
  поднимается в тесте повторной инициализации.
- **ASR-REL-1**: отсутствие/невалидность CSS не ломает расчёт — каскад честно
  остаётся на HR-ветках; частичный ответ профиля сохраняет последний валидный
  CSS с исходными `source`/`synced_at`.
- **ASR-REL-2**: средний темп считается локально из moving-duration и дистанции
  (оффлайн, детерминированно); физически невозможный темп (< 30 с/100м)
  отбрасывается, а не превращается в бессмысленную нагрузку. Статичного
  `.env`-дефолта для CSS нет — выдуманный порог искажал бы TSS тихо.

Проверка: `test_swim_pace_tss.py` (каскад и формула IF³),
`test_athlete_profile.py` (swim mapping/bounds/migration/carry-forward),
`test_api_athlete_profile_contract.py` (поля API) и
`test_swim_threshold_pace_ui.py` (карточка профиля).

### Intervals pace delivery fidelity (#322)

Native workout parser Intervals.icu требует явный маркер `Pace` после
абсолютного диапазона. Delivery сериализует беговой шаг как
`5:30-5:50/km Pace`, а после bulk-upsert повторно читает то же bounded окно и
сверяет каждый обязательный диапазон с `workout_doc.steps[].pace`
(`start`/`end`/`units`). Наличие одних только steps больше не доказывает
исполнение плановой цели.

- **ASR-REL-1**: потерянный или искажённый pace-target даёт retryable `partial`,
  не считается executable и блокирует stale cleanup; локальный checkpoint
  остаётся авторитетным.
- **ASR-MOD-3**: результат доставки расширен аддитивным
  `target_mismatch_count`; power/HR/RPE и legacy fallback сохраняют прежнюю
  семантику.
- **Boundedness**: дополнительный provider GET выполняется только когда в
  выбранном payload есть pace-target, в том же диапазоне дат.

Проверка: `test_intervals_plan_delivery.py` (обычный Run, mismatch,
эквивалентный read-back, Recovery Transfer, power-регрессия),
`test_workout_catalog_v2.py` (provider syntax) и reversible catalog live
acceptance с Run/pace probe.

### Fatigue-aware readiness salience (#315)

Readiness-gate сохраняет публичную роль сессии, но больше не принимает
structured `easy` за обычную лёгкую нагрузку, если materialized prescription
имеет любой fatigue-компонент ≥3 или требует ≥30 часов восстановления.
Day-level проекция берёт component-wise maximum и максимальное recovery по всем
`sessions[]`, поэтому вторая тренировка дня не скрывается за primary session.

- **ASR-REL-2**: legacy/malformed metadata сохраняет прежний role-only fallback
  без false positive; валидная structured цена формирует explainable conflict.
- **ASR-MOD-3**: форма checkpoint не меняется, читаются уже существующие
  аддитивные поля workout catalog; публичная role не переписывается.
- **Boundedness**: базовый горизонт остаётся 3 дня, cap — 7 дней; расширение
  идёт только до ближайшей quality или structured high-load easy session.

Проверка: `test_readiness_conflicts.py` (multi-session aggregation,
fatigue/recovery thresholds, legacy silence, bounded lookahead/API contract) и
Recovery Replan regression suites.

## SQLite backup/restore (ADR-0002; ASR-DEP-2, ASR-REL-3; #293)

TD-001 закрыт stopped-service CLI
`scripts/sqlite_backup_restore.py`. Snapshot создаётся стандартным SQLite
Backup API во временном файле рядом с назначением, проходит
`PRAGMA integrity_check`, `fsync` и публикуется atomic no-clobber hard-link.
Restore существующего target сначала создаёт отдельный validated rollback;
stale `-wal`/`-shm`/`-journal` карантинируются до `os.replace`, возвращаются
при ошибке публикации и удаляются после успешной замены.

- **ASR-DEP-2**: `test_sqlite_backup_restore.py` восстанавливает snapshot в
  отсутствующий файл чистого временного каталога и читает каноническую
  активность, provider-link, planning checkpoint, HRV, сон и resting HR.
- **ASR-REL-3**: invalid backup и injected final-replace failure не меняют
  target; sidecars восстанавливаются, существующий target имеет проверенный
  rollback до мутации, конкурентный artifact не перезаписывается.
- **Operational boundary**: CLI требует `--confirm-stopped`; Docker backup
  выводится через bind mount за пределы named volume. Команды и аварийная
  rollback-ветка находятся в
  [`docs/sqlite_backup_restore.md`](../sqlite_backup_restore.md).

Совместимость validated snapshots #749 (ASR-DEP-2/REL-3/MOD-3, ADR-0002):
`test_legacy_snapshot_schema.py` проверяет narrowly recognized INTEGER/no-PK
activities без изменения schema/ID/types/duplicate rows; CLI plan/copy включает
committed WAL, automatic check/retry/new generation и operator restore сохраняют
содержимое и rollback отдельной synthetic target. Unsupported near-miss shapes
остаются refused. Personal rollout этим доказательством не заявляется.

## Контракт-тесты API-роутеров (ASR-MOD-2, issue #242)

Свип по `api/routers/*` (кодовый долг из ATAM-карты, `architecture_analysis_add3.md`
§4.1: «нет contract tests → рефакторинг ломает api молча»). Установленный
паттерн — прямой вызов router-функций с временной SQLite `Database` (без
`TestClient`/HTTP-слоя, без live-провайдеров), как в существующих
`tests/smoke/test_api_*.py`. Минимум на роутер: (а) успешный ответ с ключевыми
полями схемы, (б) пустое/degraded-состояние без 500, (в) неверный вход там, где
у роутера есть собственная validation-ветка (`HTTPException(422, …)`, маппинг
исключений вида `LookupError -> 404` / `ValueError -> 422`) или Pydantic-констрейнт
на request-модели.

Важно про (в): из-за прямого вызова router-функций проверяются два слоя — своя
validation/exception-ветка роутера и констрейнты request-моделей (то, что
FastAPI отклонит до хендлера). Настоящий HTTP-round-trip через валидацию FastAPI
(path/query `Query`-констрейнты) требует `TestClient` и смены паттерна; он закрыт
для `planning.py` в #248 отдельным файлом — см. ниже.

| Роутер | Тест-файл(ы) |
|--------|--------------|
| `activities.py` | `test_api_operational_states.py`, `test_api_phase1.py` |
| `adherence.py` | `test_adherence_ribbon.py` |
| `athlete_profile.py` | `test_api_athlete_profile_contract.py` |
| `coach.py` | `test_api_operational_states.py`, `test_api_phase1.py`, `test_coach_decisions.py`, `test_coach_native_tools.py`, `test_readiness_snapshot_contract.py`, `test_readiness_conflicts.py`, `test_coach_load_metrics_window.py` |
| `dashboard.py` | `test_api_dashboard.py`, `test_api_operational_states.py`, `test_readiness_snapshot_contract.py`, `test_signals_engine.py`, `test_dashboard_tsb_zones.py` |
| `decisions.py` | `test_coach_decisions.py`, `test_coach_drift.py`, `test_recovery_replan_loop.py`, `test_recovery_transfer_product_surface_web.py` |
| `hrv.py` | `test_api_operational_states.py`, `test_api_phase1.py` |
| `planning.py` | `test_api_planning.py`, `test_coach_constraints.py`, `test_planning_target_demand_history.py`, `test_planning_active_plan_overview.py`, `test_planning_phase_roadmap.py`, `test_planning_week_by_week.py`, `test_api_planning_router_contract.py`, `test_api_planning_router_http_contract.py` |
| `recovery_analytics.py` | `test_api_recovery_analytics.py` |
| `session_feedback.py` | `test_post_workout_feedback.py`, `test_api_session_feedback_router_contract.py` |
| `session_quality.py` | `test_session_quality_forecast.py`, `test_api_session_quality_router_contract.py` |
| `settings.py` | `test_briefing_settings.py` |
| `sleep.py` | `test_api_operational_states.py`, `test_api_phase3.py`, `test_sleep_metric_provenance.py` |
| `system.py` | `test_api_operational_states.py`, `test_sync_job_api.py`, `test_api_phase3.py`, `test_session_quality_forecast.py` |
| `today.py` | `test_api_today.py`, `test_briefing_settings.py` |

Остаток #246 закрыт: 13 ранее непокрытых эндпоинтов `planning.py`
(`target-preview`, `demand` GET/POST, `events`, `plan`, `export/ics`,
`export/workout/{index}`, `reconciliation`, `reconciliation/matches`,
`rebalance/preview`, `rebalance/confirm`, `adjust`, `history`) теперь
исполняются на уровне роутера в `test_api_planning_router_contract.py`
(direct-call: happy-path со схемой, degraded без 500, маппинг исключений
`ValueError → 422` / `StalePlanningCheckpointError → 409` / `IntervalsICUError →
503`, `Response`-контракт export-роутов).

Остаток #248 закрыт: HTTP-слой валидации FastAPI (path/query `Query`-констрейнты
+ round-trip через реальный `Depends`) для `planning.py` теперь пинается в
`test_api_planning_router_http_contract.py` (`TestClient`, `get_database`
переопределён на временную БД): по каждому констрейнту — нарушение границы → 422
и включительная граница → не-422 (404 на пустой БД либо 200 через sentinel для
`/events`, что заодно пинует реальный DI + сериализацию dict). `planning.py` —
ЕДИНСТВЕННЫЙ роутер с path/query `Query`-констрейнтами (`events.days` `ge/le`,
`export/workout.fmt` `pattern`, `export/workout.leg` `ge/le`,
`export/workout.session_id` `min_length`); у остальных
роутеров валидируется только тело запроса через Pydantic `Field(...)`, а оно уже
пинается при конструировании модели в direct-call свите (#242/#246). Поэтому
HTTP-слой свёлся к одному роутеру, а не к свипу по `api/routers/*`.

## Версионированная научная проверка плана (ADR-0009)

Конечные исполнимые сессии активного плана проверяются чистой локальной
политикой после materialization. Blocks служит источником курирования, но не
вызывается в пути построения или чтения плана. Новые checkpoints сохраняют
результат и `policy_version`; старые checkpoints получают явно помеченную
проверку текущей политикой без записи новой версии плана.

- **ASR-PERF-4**: проверка ограничена сохранённым горизонтом и не выполняет
  сетевых вызовов.
- **ASR-REL-2**: отсутствие подтверждённой A-цели или нужного горизонта даёт
  `data_gap`, а не ложное прохождение.
- **ASR-MOD-3**: `science_audit` добавляется к JSON checkpoint и overview
  аддитивно; SQLite migration не требуется.
- **ADR-0004/0006**: v1 только объясняет план. Будущая автопоправка обязана
  стать отдельным preview и новой подтверждённой append-only версией.

Проверка: `test_plan_science_audit.py` (шесть правил, пробелы данных,
иммутабельность) и `test_planning_active_plan_overview.py` (сохранённый снимок,
legacy fallback без записи, web-контракт).

## Открытые долги (по 🟡)

Канонический backlog находится в
[`docs/technical_debt_register.md`](../technical_debt_register.md). Связанные
открытые пункты:

- PERF-2 → [TD-007](../technical_debt_register.md#td-007--детерминированный-latency-гейт-коуча);
- SEC-1 → [TD-008](../technical_debt_register.md#td-008--политика-для-отозванного-credential-в-git-history).

## Граница автономии коуча (ADR-0010; ASR-REL-1/3, ASR-MOD-2/3; #466)

Действия коуча классифицируются по Reversibility, Blast radius и Agency creep;
самая рискованная ось задаёт gate. Обратимая локальная non-executable
заметка/node может быть автономной, но mutation исполнимого плана требует
bounded proposal и DDA-confirm. «Согласен», «ок» и другие vague-assent фразы не
считаются авторизацией; LLM tool call также не заменяет действие пользователя.

#483 закрыл найденный аудитом обход: `create_plan_constraint`,
`retract_plan_constraint` и `repair_plan_day` теперь только строят bounded
proposal. Approval повторно проверяет base/fingerprint и под одним
`BEGIN IMMEDIATE` меняет constraint ledger вместе с child checkpoint; stale,
missing donor, validation/insert failure и replay не оставляют partial state.
Native и marker tool-calling используют один и тот же gate. Внешняя доставка
плана остаётся отдельным A4-действием. Архитектурный статус границы 🟢.

Проверка: `test_coach_autonomy_boundary_docs.py`,
`test_coach_constraint_mutation_gate.py` и
`test_coach_constraint_mutation_product_surface_web.py`.

## Directional drift коуча (ASR-REL-1/2, ASR-MOD-2/3; #468)

Один coach-turn получает explicit `decision_event_id`, который сохраняется в
его final decision и во всех созданных им proposals, включая recovery loop.
Только proposal с explicit origin `source=coach_tool` относится к финальной
рекомендации; recovery gate остаётся `unattributed`. Применённая mutation сохраняет immutable checkpoint lineage
`base → applied`; rollback не стирает исходный edge. Read-only отчёт сравнивает
TSS только когда applied checkpoint прямо называет base своим parent.

Legacy rows, отсутствие checkpoint, неверный parent и неполная TSS-форма —
`data_gap`; time/date/chat proximity не используется. Отсутствие proposal не
считается drift: отчёт фиксирует только явные противоречия уже применённой
мутации (`Push + decrease`, `Moderate/Recovery + increase`, `Monitor +
non-neutral`). Семантика принадлежит Python DTO; `/decisions` только показывает
готовые IDs и TSS-факты.

Проверка: `test_coach_drift.py`, `test_coach_decisions.py`,
`test_recovery_replan_loop.py`, contract extractor и web lint/build.

## Ролевая изоляция агентов (ASR-MOD-2, ASR-SEC-1; #522)

`AGENTS.md` задаёт роли по scope задачи, а не по бренду модели: Spec /
Architecture Owner, Domain / API Implementer, UI / Design Specialist,
Independent Reviewer и Supervisor / Integrator. Cross-boundary работа требует
явного handoff; делегирование не расширяет исходные полномочия. `CLAUDE.md`
импортирует `AGENTS.md` и сохраняет только Claude-специфичные правила, поэтому
архитектура, команды и review policy больше не дублируются в двух источниках.

- **ASR-MOD-2**: UI-роль потребляет существующие API/TypeScript контракты и не
  переносит доменную семантику в React; contract/domain изменение возвращается
  соответствующему owner через handoff.
- **ASR-SEC-1**: reviewer явно исключает `.env*`, логи, локальную БД и
  персональные данные из внешнего анализа; OpenCode требует реального model
  smoke и запрещает `--auto`.
- **ADR-0005**: ExecPlan остаётся воспроизводимой границей передачи работы между
  ролями; имя агента не заменяет acceptance criteria и evidence gate.

Проверка: `tests/smoke/test_agent_role_separation_docs.py` пинует раннюю загрузку
role contract, импорт `@AGENTS.md`, отсутствие дублированного project overview в
`CLAUDE.md` и связь с OpenCode runbook. Изолированный UI showcase вынесен в
отдельный follow-up и не является скрытым prerequisite документационного
контракта #522.

## Реестр ADR

| ADR | Тема |
|-----|------|
| [ADR-0001](adr_0001_web_primary_ui.md) | Web-first направление + критерии EOL Streamlit |
| [ADR-0002](adr_0002_sqlite_primary_store.md) | SQLite как primary store |
| [ADR-0003](adr_0003_canonical_signals_snapshot.md) | Канонический readiness/signals snapshot |
| [ADR-0004](adr_0004_coach_mutations_via_proposals.md) | Мутации коуча только через approval-gated proposals |
| [ADR-0005](adr_0005_execplan_driven_development.md) | ExecPlan-driven development |
| [ADR-0006](adr_0006_append_only_planning_versions.md) | Append-only версии плана |
| [ADR-0007](adr_0007_mock_ai_demo_acceptance.md) | Mock AI для demo/acceptance |
| [ADR-0008](adr_0008_intervals_activity_ingestion.md) | Multi-provider ingest, provider links и provenance |
| [ADR-0009](adr_0009_versioned_scientific_plan_policy.md) | Версионированная научная проверка плана без runtime-зависимости от Blocks |
| [ADR-0010](adr_0010_coach_autonomy_boundary.md) | Три оси автономии коуча и DDA для мутаций |
| [ADR-0011](adr_0011_streamlit_removal.md) | Принятое решение об удалении Streamlit |

**Streamlit EOL (#847, ADR-0011 Accepted).** `ASR-MOD-2` сохраняет API и web-приёмку, `ASR-MOD-3` — чтение существующей SQLite, `ASR-DEP-2` — stopped backup и откат. Проверки переключения ведутся в [ExecPlan #847](../streamlit_removal_execplan.md).

### Intervals subjective observations (#555)

Eight ordinal wellness fields are stored in the separate provider/day
`subjective_wellness` table. They do not enter readiness arithmetic or overwrite
sleepScore/device stress. ASR-REL-2: missing/invalid/stale observations remain
explicit; a fresh activity cannot refresh the observation date. ASR-REL-3:
observations and the existing wellness cursor commit together, with serialized
fetch-order/provider-revision checks. ASR-MOD-2: Today, dashboard and Coach read
the shared labeled projection. ASR-MOD-3: the table and API block are additive,
and full reset removes observations. Verified locally by
`test_issue_555_subjective_wellness.py`, M4/readiness compatibility tests and
synthetic desktop/mobile browser checks. Independent review is pending; this
entry does not claim release or live-provider verification.

### Post-sync recovery snapshot capture parity (#562)

После синхронизации провайдера домен фиксирует производную запись — prospective
readiness-снимок — и публикует вердикт capture в терминальном результате job'а.
Контур замкнут на четырёх ASR (#562):

- **ASR-REL-3 — данные провайдера переживают отказ derived capture.** Capture —
  отдельная производная запись: если запись снимка падает, уже сохранённые
  активности/wellness не откатываются, ответ остаётся `partial` со стабильным
  warning-кодом, а вердикт несёт `capture_failed`. Если отказ случился после
  успешной записи ревизии (нечитаемая граница дня), сохранённые `snapshot_id` и
  `revision` остаются в ответе, а публичный текст исключения не раскрывается.
- **ASR-REL-2 — отсутствие данных даёт явный data gap, а не ложный anchor.**
  Отсутствие или нечитаемость времени старта активности дают
  `activity_start_missing` / `activity_lookup_failed`, непригодный снимок —
  `ineligible` с безопасной причиной (`low_confidence`, `missing_score`, …).
  Ложный pre-activity anchor не публикуется: вердикт считается по ревизии и по
  границе дня (минимальный старт активности дня, иначе локальный полдень), а не
  по «сегодня». Приоритет состояний явный: `capture_failed` →
  `activity_start_missing` → `ineligible` → `saved_before_load` / `saved_too_late`.
- **ASR-MOD-2 — статус и проекция принадлежат серверу.** Пять состояний, карта
  причин, вердикт и белый список публичных полей живут в Python
  (`models/recovery_response.py`, `services/recovery_analytics.py`); API отдаёт
  очищенный блок, а `SyncControl` только рендерит безопасные значения:
  человеко-читаемый статус и причину, локальное время атлета или честное «время
  не определено», без идентификаторов, машинных кодов и сырого `error`.
  Локализация кодов notice и снятие дублирования (notice, уже представленный
  структурным блоком) — тоже представление, без доменных расчётов в React.
- **ASR-MOD-3 — аддитивность без миграции.** `recovery_capture` добавлен
  аддитивным полем терминального результата, провайдер — аддитивным
  `input_provenance.capture_provider`; DDL и схема не менялись, прежние snapshots
  и episodes читаются без мутации, а `web/lib/types.ts` расширен опциональным
  полем с nullable-датами.

Идентичность рана — полный `capture_run_id` (UUID, рождается на границе job'а и
передаётся обязательным keyword-аргументом через provider-neutral runner);
короткий `job_id` остаётся display-хэндлом и штампуется менеджером job'ов.

Проверка: `test_recovery_capture_contract.py` (пять состояний, приоритет
предикатов, идемпотентность рана, чтение истории, провенанс),
`test_garmin_sync_service.py`, `test_recovery_capture_intervals.py` (паритет
Intervals), `test_recovery_capture_api_contract.py` (публичный набор полей и
отсутствие служебных данных), `test_issue_562_acceptance.py` (приёмка M6a с
запиненными JSON-фикстурами), `test_m3_sync_ui_contract.py` (статический
UI-контракт) и браузерная приёмка `tests/e2e/test_recovery_capture_readback.py`
(5 состояний × 2 провайдера через route interception).

Границы: это **не** live-provider E2E и не гарантия персистентности терминального
readback (менеджер job'ов process-local); вне объёма — backfill, polling-надстройки
и автоматическая коррекция плана. Полное разделение проверенного и непроверенного —
в evidence bundle [`../recovery_snapshot_capture_parity_evidence.md`](../recovery_snapshot_capture_parity_evidence.md).

## Planning build readiness (delivered S3 M1–M3; #677 / #708)

Статус на 2026-10-20: Class A, M1 контракт и синтетические RED сохранены как
историческое evidence; M2/M3 реализованы и слиты через #708 как `9d679b3`. [Spec](../planning_build_readiness_slice_spec.md),
[ExecPlan](../planning_build_readiness_execplan.md). Техническая готовность
заданий не доказывает медицинскую безопасность или достижение тренировочной цели.

ASR-REL-1/2: реализованный M3 shared prepare/confirm guard для incomplete/infeasible
assignments, без потери истории и без публикации при отказе. ASR-MOD-2/3:
Python-owned assessment, additive frozen payload, old applied receipt replay.
ASR-PERF-4: bounded pure validation, без provider/rebuild под writer lock.
ASR-DEP-2: новые таблицы, backfill и отдельное retention ownership не вводятся.
Проверки M1: tests/smoke/test_planning_build_readiness_spec.py (--runxfail) и
docs/reports/2026-10-20-planning-readiness-m1/probe.py; результаты в report README.
M1 RED описывает исходный дефект; текущая реализация и допуск публикации — в M3 ниже.
План по-прежнему не получает медицинского или персонального допуска из технической готовности.

## Planning prescription repair (delivered S3 M2; #677 / #708)

2026-10-20: [ExecPlan](../planning_build_readiness_m2_execplan.md),
[evidence](../reports/2026-10-20-planning-readiness-m2/README.md). Shared Python
catalog adds light Recovery eligibility, feasibility-first rotation, bounded
explicit quality downgrade and versioned RPE stage policy. ASR-REL-1/2: no
historical rewrite or silent impossible-request success; ASR-MOD-2/3: additive
immutable provenance, existing DTOs; ASR-PERF-4: 16-week synthetic prepare 0.321s.
M2 сам не оценивает personal training suitability; допуск публикации принадлежит
M3 ниже. Native corrections закрывают raw RPE shape/duplicates, legacy recovery
identity и downward fallback rounding; материализатор итогового стека — v8.

## Final build readiness (delivered S3 M3; #677 / #708)

2026-10-20: [ExecPlan](../planning_build_readiness_m3_execplan.md),
[slice](../planning_build_readiness_m3_slice_spec.md),
[evidence](../reports/2026-10-20-planning-readiness-m3/README.md).
Pure final candidate assessment binds effective load, time, known target policy,
forecast input and immutable snapshot. Shared UI/Coach prepare refuses incomplete
plans before retaining a token; pending confirm validates before active writes,
while old applied receipts replay first. ASR-REL-1/2, ASR-MOD-2/3, ASR-PERF-4 and
ASR-DEP-2 reuse existing transaction/reset ownership. No new table, provider I/O,
Banister under lock, personal suitability approval or UI layout change. Independent
review2/2 READY at3eafc7b; финальный native M3 clean на32ab871, 2/2. После
импорта проверенных M1/M2 native corrections владелец явно принял post-budget
exception и head4c0c07c; GREEN Review gate/CLEAN предшествовал merge9d679b3.
Финально3836 локальных contributor-safe и364 focused passed; main CI39432895573:
3813 Python/39 skipped/82 deselected,58 E2E и24 contract passed. Runtime/test tree
merge равен принятому head. Generator limitations — #707; ledger follow-up — #709.
Личный rollout, live provider writes и персональная тренировочная пригодность не заявлены.


## Planning entry load (S3 M4 merged; #710, parent #677)

2026-10-21: independently reviewed M4a specfb06cb8, M4b176b77e,
M4c3a28f99 and UI consumerf0650b5. Local3965 contributor and63 isolated E2E
passed. Final CI39670959095, native round1 clean and owner acceptance verified;
#711 merged accepted7b98ff3 as00de158 on2026-10-22 Europe/Moscow. The checkpoint
paragraphs below preserve staged history, not current missing work. Main CI
39675328437 was verified SUCCESS on2026-10-24. Parent#677 closed via#717;
#712 remains separate. No live rollout is claimed.
[Spec](../planning_entry_dose_m4_slice_spec.md),
[ExecPlan](../planning_entry_dose_m4_execplan.md),
[evidence and strict RED](../reports/2026-10-21-planning-entry-dose-m4/README.md).
ASR-REL-1/2: proposed per-sport observed exposure, explicit completeness/declared
limits and entry constraints; no invented cross-sport capability or missing-data
success. ASR-MOD-2/3: proposed additive frozen API/TS evidence, old applied replay
and historical reads preserved. ASR-PERF-4 remains 16 weeks <10s; profile is bounded
outside the write lock. ASR-DEP-2 reuses existing preview/checkpoint/reset ownership,
no new table. Four strict XFAIL establish missing behavior, not runtime GREEN.
M4b/c must verify the profile boundary matrix, successful constrained controls,
all-table rejection/rollback, stale/replay/reset and typed contract extraction.
Operational windows/medians are product heuristics, not validated safe doses;
training_suitability remains not_assessed. ADR-0001/0002/0003/0006/0008/0009 reused.


M4b checkpoint (2026-10-21, #711): pure sport-exposure/reference projection,
validated/retained coverage and starting limits, frozen entry-load-v1 and additive
API/TS shapes implemented. Existing authoritative aggregate-load projection is
unchanged; zero-TSS physical legs remain duration evidence. Final assignments,
can_publish and M4c atomic guard are NOT YET; no entry assessment is emitted
by builds at this checkpoint. Independent delta review READY on `176b77e`
(83 + 145 checks); author final contributor-safe 3921 passed, 4 expected M4c
XFAIL; web lint/build/contracts green. [M4b evidence](../reports/2026-10-21-planning-entry-load-m4b/README.md).


M4c/UI current checkpoint: per-sport constraints apply to final executable
assignments and frozen prepare/confirm evidence; other writers drop stale
support. Explicit UI declarations/typed refusal/provenance consume the server
contract, with no browser dose derivation. Original final-build XFAILs now pass.
Bounded independent backend/UI reviews READY; all63 isolated browser journeys
pass. [M4c evidence](../reports/2026-10-21-planning-entry-load-m4c/README.md),
[UI/M4d local evidence](../design/evidence/issue-710/README.md). Limits remain
operational heuristics; this is not clinical validation or owner merge approval.

## Planning confirmation explanation (S4 M1; #714, parent #677)

2026-10-22: Class B existing-DTO presentation proposed; **M1 specification only**,
independent M1 review READY on7337fb5 (round1/2;56 compatibility checks and
synthetic probe independently pass). [Spec](../planning_confirmation_s4_spec.md),
[ExecPlan](../planning_confirmation_s4_execplan.md),
[synthetic characterization](../reports/2026-10-22-planning-confirmation-s4-m1/README.md).
ASR-REL-1/2: keep frozen confirm/history and unknown/stale/uncertain semantics;
MOD-2/3: UI consumes existing server fields, no new comparison/dose math or DTO;
PERF-4: no additional provider/current-state read to explain a frozen candidate.
Missing old-period comparability uses an explicit no-comparison fallback; richer
physical totals or new server comparison require separate Class A Domain/API
handoff. No new architecture boundary/ADR, runtime/UI implementation, clinical
verdict or owner unaided usability is claimed by M1.56 existing compatibility
checks passed; future S4 BDD/browser checks are not executed by this record.


### Planning comparison extension (S4 C1; #714)

23October2026: owner approved Class A extension after edit comparison was not
understandable through the candidate-only fallback. [Comparison spec](../planning_confirmation_s4_comparison_spec.md)
and [ExecPlan](../planning_confirmation_s4_execplan.md) define proposed raw
selected-checkpoint→final-candidate facts retained in the same preview response.
ASR-REL-1/2 preserve frozen replay/unknown/history; MOD-2/3 keep comparison in
shared Python with additive optional API/TS and no backfill; PERF-4 reuses
captured data and bounded date projections outside writer lock. ADR-0001/0002/
0005/0006/0009 reused, new ADR N/A. C1 author draft only: no new runtime behavior,
UI, independent verdict, native acceptance or performance outcome claimed yet.


## Runtime database path (#624; M1–M3 merged, implementation issue closed)

Approved [contract](../database_path_relocation_slice_spec.md) and
[plan](../database_path_relocation_execplan.md). M1 #726 merged as 89fa21a:
cwd-independent platform selection and separate legacy-family refusal before
opening a fresh default. Explicit paths/Docker and `_connect` remain unchanged.
ASR-DEP-2 / ASR-REL-3: M2 (#727, merge 66c7d5f) reuses Backup API/no-clobber publication, fingerprints
all saved schema/tables/types/IDs/raw JSON, and preserves verified rollback on
later failure. `test_database_relocation.py` covers WAL, future filename-family
collisions, unsupported schema/virtual objects and injected copy/validation/
publication races. ASR-SEC-1: private outputs, no row contents in JSON. No new
API/schema/dependency (ASR-MOD-3). M3 `test_database_relocation_drill.py` adds actual CLI→fresh API/domain process,
new-write restart/fresh restore/reset and retained snapshot proof. This is
synthetic accepted evidence: M3 #728 merged b75d510 after clean native review
and explicit owner merge; #624 closed. Native Windows/ACL remain unverified;
no live data or service operations are included.
Live migration/activation still requires a separate owner decision.


## Scratch DB boundary (#625; M1 specification only)

[Proposed contract](../database_path_guardrails_slice_spec.md) and
[ExecPlan](../database_path_guardrails_execplan.md): ASR-REL-3 / ASR-DEP-2
require test/acceptance/maintenance refusal before opening an unowned target;
ASR-SEC-1 requires credential-free scratch execution and safe diagnostics.
Existing resolver/SQLite Backup API are reused, ordinary product writes and
`Database._connect` stay unchanged. M1 synthetic probes characterize current
gaps, not a delivered guard: runtime isolation/alias/cleanup acceptance remains
pending M2–M4. No new ASR or ADR, API/schema/UI or live-data operation.


### #625 M2 candidate: pytest boundary (not final M3/M4 acceptance)

The candidate adds owned scratch scopes, safe family/URI parsing, early pytest
bootstrap and child handoff validation, with failure before foreign SQLite open
or unsafe basetemp cleanup. Ordinary product Settings/Database._connect and
schema/API/UI remain unchanged. Synthetic RED/GREEN and limits are recorded in
[ExecPlan](../database_path_guardrails_execplan.md). Final full/native acceptance
is pending; standalone acceptance/maintenance protection is M3, not implied by
this test-only audit. ASR-REL-3 / DEP-2 / SEC-1 guarantees are not promoted to
complete for the whole #625/#622 track.

### #625 M3 candidate: acceptance and maintenance boundaries

M3 extends the M2 scratch boundary to standalone acceptance, E2E, diagnostics
and explicit maintenance flows; it validates before a SQLite write or provider
call. Working-store writes require an operator-attested stop and a matching
verified backup. Ordinary product Database connections remain unchanged.
Evidence and unverified platforms are recorded in the ExecPlan; M4 and overall
#625/#622 acceptance remain pending.

## Automatic local snapshots (#623 M1, specification candidate)

[Contract](../automatic_snapshots_slice_spec.md) and
[ExecPlan](../automatic_snapshots_execplan.md) apply ASR-REL-3 / ASR-DEP-2 /
ASR-SEC-1: post-commit snapshot or visible degradation, validated atomic artifact
publication and bounded daily/weekly retention. Ordinary source schema stays
unchanged; manual CLI stopped-service boundary remains. M1 only characterizes
online SQLite consistency on synthetic data; automatic service, deadline/fault
handling, API/UI and retention are NOT IMPLEMENTED. Off-device RPO remains #626.


## Automatic local snapshots — #623 M3 integration checkpoint

M1 #743 / M2 #744 сохраняют принятые ASR-REL-3, ASR-DEP-2, ASR-SEC-1.
M3 branch добавляет shared post-commit hooks и lifecycle в
services/snapshot_runtime.py поверх M2 bounded Backup API/OS lock. Проверки:
test_snapshot_runtime.py, test_backup_api.py, test_backup_status_ui.py и
существующие sync/planning/feedback/contracts/lifecycle regressions. Сбой копии
не откатывает commit, source schema не меняется, API не принимает пути,
read-owned derivations покрывает daily check. Default off; личное включение и
M4 retention/reset/restore ещё не выполнены. Подробности и границы evidence:
[ExecPlan](../automatic_snapshots_execplan.md), [inventory](../automatic_snapshots_m3_inventory.md).


### #623 M4 implementation checkpoint

ASR-REL-3 / ASR-DEP-2: automatic retention validates catalog before deletion and
preserves daily/weekly/latest/reset pins; pre-reset durable pin precedes DELETE
inside source writer exclusion. Synthetic auto-copy -> existing restore -> fresh
application validates checkpoint/coach/match/feedback/readiness/provider evidence
and rollback. ASR-SEC-1: owned namespaces only, unknown/corrupt artifacts never
deleted, path-free maintenance reason in existing API/UI. No new schema/engine.
See [acceptance inventory](../automatic_snapshots_m4_acceptance.md) and
[ExecPlan](../automatic_snapshots_execplan.md) for current evidence/pending CI.
M3/M4 review and owner merges are pending; personal rollout/default remain off.


## Encrypted off-device snapshots (#626 / M1–M3 accepted; live15.11.2026)

[Контракт](../cloud_backup_slice_spec.md) и [план](../cloud_backup_execplan.md):
ASR-DEP-2/REL-3 — restore в новый owned target, проверенный hash/schema/domain
evidence, failure/retry без удаления прежних local/cloud копий; ASR-SEC-1 —
restic authenticated encryption до передачи, recovery key вне единственного Mac;
ASR-MOD-2 — shared Python freshness, read-only API/web projection. ADR-0002
получает принятое владельцем opt-in ciphertext exception, ADR-0001/0007 reused.
M1 #753, M2 #755 и M3 #758 merged после native review и owner acceptance;
последний merge2f42cf7. Shared CLI transport, metadata-only API/web status и
30-day full-domain drill реализованы, продуктовый default остаётся off.

Отдельный owner-approved rollout15.11.2026 завершён на macOS: рабочая БД вне
checkout с проверенными safety backup/rollback, local/cloud opt-in, Keychain и
hourly LaunchAgent. Владелец подтвердил независимый recovery kit в iCloud «Пароли»
на другом устройстве. Реальные Cloud.ru upload/exact-ID readback и remote-only
full-domain restore без доступа к local source/snapshots и без прежнего receipt
прошли; новый temp, production untouched, RTO11.186s. Фоновый job exit0,
local/cloud API/UI ready; wrong-password exit12. Срезы #623/#624/#625 уже приняты;
предыдущие candidate sections выше — исторические checkpoints.

ASR-REL-3/DEP-2 evidence и ограничения отражены в
[операторской инструкции](../cloud_backup_operator.md) и ExecPlan. RPO≤24ч
требует работающего Mac, сети и credentials; sleep/offline пропускают запуски,
stale/degraded видимы. RTO измерен на текущем dataset/сети, не на всех масштабах.
Cloud prune отсутствует, стоимость контролирует владелец; bucket privacy
сообщена владельцем, отдельного policy audit нет. Native Windows/ACL не проверены.

## Daily decision alignment (#939 candidate)

ASR-REL-1/2 and ASR-MOD-2: expected not-observed session is distinct from a missing or ambiguous fact; shared gate/story preserves nonmutating review/sync actions and fences proposal checkpoint, fingerprint, rule version and evidence revision. Overview reads report and current durable head without publishing a recovery decision or calling a provider, then rechecks identities. ASR-PERF-1: existing Today performance contour retained; separate readonly Overview acceptance in `test_api_today.py`; UI shared action/navigation test in `test_today_decision_story_ui.py`. [Slice spec](../daily_decision_939_slice_spec.md), [ExecPlan](../daily_decision_939_execplan.md). No live rollout or review acceptance yet.
