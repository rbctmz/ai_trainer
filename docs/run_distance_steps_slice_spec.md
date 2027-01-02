# #947 — slice spec: structural run prescription v1

- Issue: [#947](https://github.com/rbctmz/ai_trainer/issues/947). PR: N/A, не создавался.
- ExecPlan: [run_distance_steps_execplan.md](run_distance_steps_execplan.md).
- Автор: Codex, Spec / Architecture Owner. Независимый ревьюер подтвердил M0 PASS после точечной перепроверки. Независимые проверки M1 и M2 завершены. Независимая проверка M3 проведена до отдельного исправления теста ручных привязок. Merge owner: Greg Kisel, отдельное human решение.
- Исходная база проекта — `f6a7ffe4`. База PR от 02.01.2027 — `ab608bc`.
- **M0 PASS (27.12.2026). M1 PASS и M2 PASS (28.12.2026).** Владелец закрыл M2 после независимой перепроверки. Задача #947 открыта. Профильные проверки M3 прошли. Ревью M3 подтвердило A7 без новых P1/P2. После отдельного исправления теста локальный набор прошёл с повторами. Для A8 требуется CI на версии PR.

## Change Class

Class A — Full: новый cross-module document/API contract, persisted identity/provenance и совместимость истории. Escalation triggers: persistence и public-contract boundary применимы; live-provider writes в scope отсутствуют.

Review budget: 0/2 native full-diff rounds. Trigger mode: manual. Review acceptance head: NOT YET. Exception: N/A. Предыдущее read-only обсуждение issue не является native full-diff review реализации.

## Scope

Первый срез — один backend/API workflow: structured input → preview → confirm → immutable version read → offline Intervals workout text. Нет calendar date, scheduling, cycle selection, подгонки по TSS или автоматического планирования. API read нового namespace обязан полноценно читать новый документ; это не только внутренняя dataclass.

Непустой плоский список шагов, run-only, positive strict integer stop values с единицами `m` для дистанции либо `s` для времени. Target — существующая absolute pace форма. Optional supplied estimate отделён от stop; estimator не добавляется. Unsupported consumers получают явную причину до time-only обработки.

M1 включает `models/run_prescription.py`, `api/run_prescription_contract.py`, `data/run_prescription_store.py`, хуки инициализации и полного сброса в `data/database.py` и границу резервного копирования в `services/run_prescriptions.py`. M2 добавляет четыре маршрута, офлайн-сериализатор Intervals и контракт API↔TS. Существующие обработчики планирования и плавания не изменены.

## Storage decision: STORAGE-947-1 (M0 PASS)

Для #947 сохраняем владение данными в выбранной базе. Проверены следующие варианты хранения.

| Кандидат | Observed | Почему прямой reuse не выбран |
|---|---|---|
| `data/planning_build_preview_store.py::apply_preview` | Валидирует retained plan/readiness, вставляет checkpoint, protocol v2 публикует cycle checkpoint | Это plan publication; не нейтральное сохранение отдельного задания вне календаря |
| `Database.save_planning_checkpoint` | `guard_write` + `append_cycle_child` в транзакции | Нельзя обходить cycle invariants приватным `_insert_planning_checkpoint` |
| `data/swim_program_store.py::{create_preview,_validated}` | Typed SwimProgramDocument и union v1/v2 swim documents | Примесь run требует изменения swim validators/public unions/history; schema-neutral engine не обнаружен |
| `Database.set_user_setting` | Overwrite generic key/value | Новый документный lifecycle/version/replay под setting key был бы новым store, а не бесплатным reuse |

Verified by: AST/source probe на pinned archive подтвердил calls `_insert_planning_checkpoint`, `publish_cycle_checkpoint`, `SwimProgramDocument.model_validate` и overwrite `conn.commit`; product imports/DB/provider calls отсутствовали. Результат ограничен названными путями. Дешёвый falsifier: показать уже существующий public adapter, который сохраняет run-only immutable document без cycle/calendar/swim changes, с preview/CAS/receipt/reset/backup.

**Принято в M0.** минимальный run-only repository в уже выбранной SQLite-базе. Две таблицы, один module, четыре ранее описанных HTTP operations. Reuse относится к Database._connect, SQLite transaction policy, existing reset/backup hooks и проверенному pattern подтверждения; swim/planning data и validators не обобщаются. Новый generic storage engine не создаётся. Решение отражено в #947. Владелец разрешил M1.

### Exact persistence contract (M1)

Module: `data/run_prescription_store.py`. Ownership: Database от `api.deps.get_database`, та же SQLite db_path без нового файла/setting/backend. Ни request, ни token не выбирают DB path. Схема создаётся idempotently из `Database.init_tables` через `initialize(conn)` без собственного commit. Existing connection busy_timeout/WAL остаются.

При первом обращении к выбранной базе, в том числе через GET с `?demo=1`, штатная зависимость `api.deps.get_database` может создать `Database(path)` и вызвать `init_tables` до передачи базы обработчику. На этом этапе допустимо идемпотентное создание двух таблиц #947 и предусмотренного индекса без изменения существующих данных. После инициализации оба GET читают один согласованный снимок на запрос. В обработчике и транзакции чтения запрещены DDL, миграции, запись, очистка и восстановление данных. Не добавлять инициализацию в GET или принудительную загрузку обеих баз при старте.

Для каждого GET отдельно начать с пустого кеша экземпляров Database и временной demo-базы со схемой до #947. Использовать настоящую зависимость `get_database` с `?demo=1` и изолированными путями, без подстановки готового Database. Запросить корректный UUID и ревизию 1. Первый запрос даёт 404 `run_prescription_not_found` через новый обработчик, обе таблицы созданы и пусты. Отдельно проследить SQL при инициализации и после неё. Повторить GET с тем же экземпляром. Оба чтения без записи, повтор без инициализации, прежние данные и другая база неизменны. Одного 404 от отсутствующего маршрута недостаточно.

| Table | Columns/constraints | Purpose |
|---|---|---|
| `run_prescription_previews` | `preview_id TEXT PRIMARY KEY NOT NULL`; `prescription_id TEXT NOT NULL`; `base_revision INTEGER NOT NULL CHECK(typeof(base_revision)='integer' AND base_revision>=0)`; `document_json TEXT NOT NULL`; `fingerprint TEXT NOT NULL`; `preview_digest TEXT NOT NULL`; `created_at TEXT NOT NULL`; `expires_at TEXT NOT NULL`; `applied_revision INTEGER NULL`; `applied_at TEXT NULL`; CHECK: обе applied columns NULL либо applied_revision positive integer и applied_at NOT NULL | Frozen request + retained confirmation receipt |
| `run_prescription_versions` | `prescription_id TEXT NOT NULL`; `revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>0)`; `preview_id TEXT NOT NULL UNIQUE`; `document_json TEXT NOT NULL`; `fingerprint TEXT NOT NULL`; `confirmed_at TEXT NOT NULL`; PRIMARY KEY(prescription_id, revision) | Immutable exact confirmed document |

Один partial index `run_prescription_pending_expiry` на previews(expires_at,preview_id) WHERE applied_revision IS NULL ограничивает age-out work. PK versions даёт доступ к последней версии. Нет mutable head table, отдельной receipt table, catalog/search/tag/folder tables, отдельного filesystem artifact или cursors. Межтабличные связи проверяются repository внутри transaction: глобальный foreign_keys=ON не предполагается и не добавляется ради среза. Schema checks/PK/UNIQUE не заменяют эти проверки.

`fingerprint` — SHA-256 canonical document JSON (sorted keys, compact separators, UTF-8, allow_nan=False). `preview_digest` покрывает неизменяемые preview_id/prescription_id/base_revision/document_json/fingerprint/created_at/expires_at с protocol constant1. Applied fields проверяются обратной связью с immutable version; их не включать в неизменяемый preview digest. Это consistency check, не криптографическая аутентификация клиента. Timestamp формат canonical UTC, aware clock; недопустимое сохранённое значение даёт corrupt, а не repair.

Во всех четырёх ответах `fingerprint` — SHA-256 канонического JSON документа, включая ID, шаги и estimated_duration. Вход без оценки нормализуется в null. Кодировка UTF-8, ключи отсортированы, компактные разделители, без ASCII-экранирования Unicode и NaN, результат в нижнем hex. Номер версии, preview_id, время подтверждения и текст экспорта в хеш не входят. Для одного ID и тех же ID шагов в последовательных версиях с оценками 270, 360 и null получаются три разных отпечатка и побайтно одинаковый description. Отпечаток экспорта равен отпечатку прочитанной версии.

Server creates preview_id UUID4, document/step IDs из valid request сохраняются; token never reused. Receipt — applied_revision/applied_at плюс version с тем же preview_id, document, fingerprint и confirmed_at. Проверяются prescription id, revision=base_revision+1 и timestamp. Applied replay возвращает `RunPrescriptionVersion` ровно этой версии, а не MAX(revision), без новой записи и без переактивации.

Repository signatures: `initialize(conn) -> None`; `create_preview(db, payload, *, base_revision:int, validate_response:Callable[[dict],None], clock:Callable[[],datetime]|None=None) -> dict`; `confirm_preview(db, preview_id:str, *, validate_response:Callable[[dict],None], clock:Callable[[],datetime]|None=None) -> dict`; `get_version(db, prescription_id:str, *, revision:int) -> dict`. `_head`, `_read_preview`, `_read_version` и `_cleanup_expired_pending` private; они используют caller connection. Public list/search/get-current/delete отсутствуют. Clock — callable, а не готовый datetime; production clock вызывается после writer lock, тестовый clock умеет продвинуться во время ожидания. Validate_response задаётся service как чистый callback проверки public DTO и JSON encoding; data module не импортирует API DTO и не выполняет сеть/LLM/DB side effects в callback.

### Transaction / time / retention

Preview: validation до write; BEGIN IMMEDIATE; вызвать server clock после lock; сверка H и R по правилу ниже; CAS against base_revision (новый document base0); integrity-checked cleanup не более100 expired pending rows; insert frozen preview; построить/проверить полный public envelope и JSON encoding через validate_response; один commit; cleanup connection; postcommit marker. Ошибка до commit с успешным rollback откатывает также cleanup. Два previews одного base можно подготовить, но оба примениться не могут.

Confirm: BEGIN IMMEDIATE; validate row/document/digests и двустороннюю связь с versions по таблице ниже до ветвления. Для applied — validate linked version/receipt и public response в той же transaction; вернуть без записи, stale/expiry/head CAS не нужны. Для pending — сверить H и R, затем вызвать fresh clock после lock и integrity checks; now>=expires_at даёт409 expired, включая равенство. Только затем CAS head=base_revision; INSERT version(base+1), UPDATE applied fields, validation обеих связей и public response/JSON encoding; один commit. Writer lock serializes конкурирующие подтверждения. Чтение версии после штатной инициализации базы — один read transaction и отсутствие cleanup/migration-on-read.

Clock нельзя вычислять на HTTP request entry, перед BEGIN IMMEDIATE или копировать swim-pattern instant-before-lock. Counterexample в acceptance: request time=expiry−1s, lock acquired=expiry+1s →409 expired, ни новой version, ни applied marker. Готовый datetime вместо injectable callable не является корректной подменой clock в таком тесте.

### Защита номера ревизии при утрате версии

Перед созданием preview и перед применением pending confirm под тем же `BEGIN IMMEDIATE` проверить историю только этого prescription_id. После проверки собственного token для confirm, но до expiry, CAS, очистки и любых записей, получить H = MAX(revision) из versions и R = MAX(applied_revision) из previews. Пустое множество даёт 0. Отвергнуть неполные пары applied. Требуется H = R. При H > 0 должна быть ровно одна отметка применения на H, и она должна совпадать с версией H по preview_id, prescription_id, base_revision+1, документу, fingerprint и времени. Проверить обе стороны и digest. Никакая отметка не может занимать H+1 или более высокий номер. Любое нарушение даёт 503 `run_prescription_corrupt` без записи, очистки или исправления. Только после этого сравнивать base_revision с H. Для pending проверка срока предшествует сравнению base_revision. Корректный applied replay читает только свою пару независимо от текущей версии.

Проверка P2. A и B подготовлены на base=0. После подтверждения A удалить в тестовой копии только строку v1, сохранив отметку A. H=0, R=1. И новый preview, и confirm B обязаны вернуть 503 без изменения обеих таблиц. Повторить при H=1, R=2, при дублирующей отметке на H и при чужом preview_id на H. Контроль с целой парой A и действующим B даёт 409 stale для B, повтор A возвращает исходную версию. Проверка не восстанавливает историю при утрате обеих сторон без следов.

### Receipt integrity and cleanup

| Сохранённое состояние | Нормативный результат до expiry/CAS/cleanup |
|---|---|
| Обе applied columns NULL, version с этим preview_id отсутствует | Корректный pending; может проходить expiry/CAS |
| Обе applied columns заполнены, ровно одна version имеет этот preview_id, id/revision=base+1/document/fingerprint/time совпадают | Корректный applied; replay возвращает эту version, не head |
| Только одна applied column NULL либо неверный тип/range |503 run_prescription_corrupt, ноль записей |
| Applied marker пуст, но version с этим preview_id существует |503 corrupt при прямом confirm/read; не считать pending/stale и не удалять preview cleanup |
| Applied marker заполнен, version отсутствует или связи/содержимое не совпадают |503 corrupt, не404 и не новая version |
| Version найдена, её preview отсутствует/противоречив |503 corrupt при чтении known version |
| Confirm token не найден в previews, но version с этим preview_id есть |503 corrupt — orphan receipt, не неизвестный ресурс |
| Confirm без token в обеих таблицах либо GET без версии и отметки по запрошенному ключу | 404 not found, состояние не создаётся |
| GET без версии при наличии отметки по запрошенному ключу либо с несколькими отметками | 503 run_prescription_corrupt, сериализатор не вызывается |

Оба GET (версия и `/intervals`) после штатной инициализации базы и валидации пути в одной транзакции чтения ищут версию по `(prescription_id, revision)` и отметки по `(prescription_id, applied_revision=revision)`, даже если строки версии нет. Нет ни версии, ни отметки — 404 `run_prescription_not_found`. Есть только одна сторона, несколько отметок или несогласованная пара — 503 `run_prescription_corrupt`. Проверять и обратную связь по preview_id. Обычный pending без отметки не подтверждает существование версии. Только одна целая пара допускает чтение (200) и передачу документа сериализатору. При 404/503 экспорт не запускается. Ошибка представления подписи при экспорте целой пары по-прежнему даёт 422. Никаких записей или восстановления при чтении.

На обоих GET проверить одну и ту же ревизию с четырьмя состояниями. Целая пара с допустимыми подписями даёт 200, отсутствие обеих строк — 404, потеря любой одной строки — 503. Отдельно проверить дубликат отметки и несовпадение preview_id (503), а также pending без версии и отметки (404). Повторить для исторической версии при наличии более новой.

Наличие version с другим preview_id на revision=base+1 не делает pending corrupt: если обе стороны победившей пары целы, действующий pending получает 409 stale. Проверять обратную связь по собственному preview_id, а не объявлять любую новую head corruption.

Cleanup кандидаты: applied_revision IS NULL **и** applied_at IS NULL, expires_at<=fresh server now **и** NOT EXISTS version WHERE version.preview_id=preview.preview_id. В том же writer transaction выбрать<=100 candidates, проверить их document/digest/timestamps/pending state, только затем DELETE с тем же защитным предикатом. Ошибка integrity выбранного candidate →503 corrupt и rollback всей preview операции, без repair-on-delete. Строки со связанной version исключаются даже при пустом marker; cleanup не превращается в глобальный scanner/repair всей истории. Applied preview никогда не age-out.

### Commit and response outcomes

До commit создать точный RunPrescriptionPreviewResponse/RunPrescriptionVersion public result, проверить API DTO через чистый validate_response callback и его JSON encoding. Ошибка callback даёт500 run_prescription_response_invalid и подтверждённый rollback, без новой version/applied receipt; уже существующий applied receipt при replay не меняется. Новый preview/его cleanup также не коммитятся. Вызывающая сторона передаёт в сервис callback из api/run_prescription_contract.py::{RunPrescriptionPreviewResponse, RunPrescriptionVersion}; data layer не импортирует API layer. Callback не может менять frozen document/receipt или вызывать providers.

| Фаза | Что можно обещать | API/retry contract |
|---|---|---|
| Ошибка до commit, активная transaction успешно rollback | Нет изменений этой операции |503 storage_unavailable либо500 response_invalid; повтор того же confirm token допустим |
| Commit возвратил успех | Version/receipt уже сохранены; поздний сбой не откатывает commit | Marker mark_committed обязателен даже при close failure; connection cleanup в finally; первичный outcome не маскируется |
| Commit поднял исключение либо после него потерян ответ/ошибка close | Клиент не может считать запись ни отменённой, ни подтверждённой | Если HTTP ещё возможен:503 run_prescription_commit_outcome_unknown с operation=preview/confirm; при разрыве transport ответа может не быть. Retry зависит от operation, как описано ниже |
| Ответ confirm потерян после успешного commit, затем retry | Корректный applied replay |200 тот же receipt/version, без INSERT и без смены head |
| Commit confirm не произошёл/откатился, затем retry | Pending проверяется заново | Одна возможная version либо409 expiry/stale; не обходить проверки |

Для неизвестного исхода не выдавать универсальное «rollback выполнен» и не выполнять скрытый повтор INSERT. При confirm request содержит известный preview_id: повторяется только он, новый preview не создаётся. При потерянном ответе preview его server token может быть неизвестен: повтор preview с тем же document/base_revision разрешён и может создать лишний pending token, но не confirmed version. Повтор не меняет base_revision автоматически, не обходит CAS и не продлевает старый token; redundant pending очищается по обычному TTL. Дополнительная idempotency table/key для preview не вводится. Если после операции уже прошёл full reset, retry может дать404: это отсутствие ресурса сейчас, не доказательство, что commit никогда не происходил. Known postcommit backup failure сообщает degradation отдельно и не меняет успешный business outcome. Проверки M1 на границе хранилища различают потерянный ответ preview (ещё один pending допустим) и confirm (только тот же token).

TTL pending **24 часа** от server created_at. Это явная предложенная продуктовая политика run, а не научный вывод или уже существующий default. Age-out opportunistic при следующем preview, batch<=100; ни background job, ни cron нет. Неподтверждённый expired token, ещё находящийся в таблице, даёт409 expired; уже очищенный token —404 not found. Applied receipts и versions не удаляются age-out, даже после expiry; replay остаётся корректным. Их retention — до existing full reset, без prune/version deletion API.

### Reset / backup / rollback

`Database.clear_all_data` открывает `BEGIN IMMEDIATE`, выполняет `prepare_reset` и вызывает `_clear_all_data(conn)`. Отдельного reset endpoint нет. После успешного сброса прежний token даёт 404. Повторная инициализация схемы не восстанавливает версии.

В общей транзакции полного сброса оба новых DELETE (сначала versions, затем previews) выполняются без подавления ошибок. Ошибка любого из них должна дойти до внешнего rollback в `Database.clear_all_data`. При любой ошибке, прерывающей сброс до commit, откатываются все изменения этой транзакции, включая уже выполненные удаления из других таблиц. Для прежних операций, где `OperationalError` обрабатывается локально и сброс продолжается, такой гарантии нет. Их обработку в #947 не менять.

На отдельных временных базах вызвать ошибку каждого нового DELETE по очереди. В обоих случаях сброс сообщает об ошибке, обе таблицы и ранее затронутые данные других таблиц совпадают с состоянием до сброса, повтор подтверждения возвращает прежнюю версию. Сохранить проверку сбоя между удалениями и успешного сброса.

После полного reset старый preview_id остаётся недействительным (404). Оба GET по прежним UUID и revision дают 404 до повторного создания этой пары. Новый preview с тем же UUID и base_revision=0 может создать новую v1 только через новый confirm. Тогда оба GET показывают новое содержимое, новый preview_id виден при чтении версии, а повтор старого confirm по-прежнему даёт 404. Адрес версии уникален только в пределах истории между сбросами. Запоздалый ответ не восстанавливает данные.

`services/run_prescriptions.py` оборачивает preview/confirm в existing `backup_operation(db, reason)`; repository гарантирует `mark_committed(db)` после известного успешного commit, даже если close затем выдаёт ошибку; connection cleanup выполняется в finally до выхода backup boundary. Close/backup не маскируют первичный commit outcome. Read/replay без мутации не маркируют new write. Используются reason `run_prescription_preview` / `run_prescription_confirm`. Backup failure после commit не выдаётся за неудачу подтверждения и не приводит к повторной INSERT: существующая backup-status/warning boundary сообщает деградацию отдельно, повтор confirm возвращает receipt. Provider/cloud calls и новый backup worker в service не добавляются.

В M1 выполнен `test_restart_restore_and_historical_replay`. Временная база содержит три версии и ещё один pending. После `backup_database` и `restore_database` в новый путь `inspect_database` даёт одинаковые отпечатки схемы и всех таблиц. Повторное открытие, чтение истории, replay и подтверждение pending проверены на исходной и восстановленной базах.

Supported rollback — операторская последовательность, а не новый endpoint/сервис/flag:

1. Остановить ingress и все API workers для selected store, дождаться завершения или cancellation in-flight запросов и освобождения SQLite writer transactions. Пока старый writer остаётся активным, код не переключать. Никаких действий над runtime владельца сейчас не выполняется.
2. Установить compatibility patch: четыре run routes не зарегистрированы, но сохранены `data/run_prescription_store.py`, нужные `models/run_prescription.py` validation dependencies, Database init/full-reset hooks и existing backup support. Не запускать одновременно старые и compatibility writers. Whole-store backup — existing operator mechanism; автоматическая новая копия/restore этой процедурой не придумывается.
3. Проверить два независимых сценария без DROP и преобразования данных в time/swim.

   Сценарий A — откат без reset. На отдельной синтетической базе после рестарта совместимой сборки четыре маршрута недоступны (404), доменное чтение работает, содержимое обеих таблиц и прежние отпечатки остальных данных неизменны. При тестовом повторном включении pending сохраняет исходный expires_at, applied возвращает тот же результат.

   Сценарий B — полный reset в совместимой сборке на другой синтетической базе с собственными pending и applied. После успешного сброса обе таблицы пусты и после рестарта. При тестовом повторном включении до новых записей оба GET и старый confirm дают 404. При сбое между DELETE вся транзакция сброса откатывается. Отсутствие маршрутов при выключенной функции само по себе не доказывает удаление данных.

4. Feature re-enable — отдельное решение владельца: pending token по первоначальному TTL даёт409 expired, если срок истёк и строка ещё есть, либо404 после cleanup/reset; applied token replay возвращает прежний receipt, если его не удалил full reset. Rollback не продлевает полномочие подтверждения.

Полный checkout старой сборки без hooks не является supported rollback: reset оставит новые данные. Оба сценария M3 проверены на изолированном стенде без переключения рабочего сервера.

### Confirm/reset linearization

Обе операции используют один SQLite writer lock. Не добавлять reset epoch или третью таблицу ради этих сценариев. Тесты координируются barriers/hooks, не случайными sleeps. Writer-drain проверяется в test harness на собственных workers, а не новым production endpoint/service/координатором.

| Порядок/инъекция | Нормативный результат |
|---|---|
| Confirm первым владеет lock и коммитит; reset затем коммитит | Confirm может вернуть200; reset удаляет versions+previews; после reset обе пусты, до повторного создания адреса read404, старый token404 |
| Reset первым коммитит; confirm ждал lock | Confirm404 и не воссоздаёт document; обе таблицы пусты |
| Response/applied replay пришёл клиенту после более позднего reset | Это исторический receipt, не обещание current existence; до нового создания адреса read404, никакой реактивации |
| Reset упал после DELETE versions, до DELETE previews/общего commit | Полный rollback reset восстанавливает обе таблицы и другие затронутые reset данные; receipt/replay остаются согласованными |
| Ошибка первого или второго нового DELETE | Ошибка выходит из `_clear_all_data`, изменения всей транзакции отменены, обе таблицы и прежние данные сохранены |
| Worker был прерван при rollback drain около commit | SQLite оставляет целую pending либо целую applied пару; после restart domain read/retry проверяет фактическое состояние, без половинного receipt |


## Non-goals

- Distance-aware matching/scoring, GPS/lap alignment, pause handling и новые tolerances.
- UI, полноценный Coach flow, library/search/parser/editor, автоматические build/placement/rebuild.
- Дистанционная реализация FIT/TCX, rescale и target conversions. Только unsupported guard там, где новый документ может попасть в такой путь.
- Новый estimator, формулы TSS/CTL/ATL/TSB, target policy/HR/пороги (#884/#735), fitness tests (#670).
- Swim/bike/brick/race/recovery policy changes, изменение старых fingerprints.
- Provider calls, отправка в устройства, запуск сервера владельца, личная БД, новые зависимости.

## Definition of Done

- [x] Сформулирован конечный наблюдаемый API workflow и fixture.
- [x] Названы будущие проверки, роли и границы неразрешённой работы.
- [x] STORAGE-947-1 конкретизирован: минимальный proposed two-table store, точные операции/retention/reset/backup/rollback.
- [x] Решение по хранению перенесено в #947.
- [x] Независимая ревизия исходного M0 проведена. Замечания отражены в A0 и A7.
- [x] M0 PASS (27.12.2026). Независимая перепроверка A0 и исправлений P2/P3 завершена. Владелец закрыл M0.
- [x] M1 PASS (28.12.2026). Домен, DTO и хранение проверены локально. Оба P2 закрыты по итогам независимой перепроверки A6 и A7.
- [x] M2 PASS (28.12.2026). Оба P2 закрыты после независимой перепроверки A3 и A4. HTTP, экспорт, границы вызовов и контракт API↔TS проверены на синтетических данных.
- [ ] Каждый функциональный AC ниже имеет RED/GREEN evidence на implementation head.
- [x] Локальные проверки совместимости, атомарности, reset, rollback, контракта API и офлайн-экспорта прошли.
- [ ] Общий набор A8 прошёл без падений.
- [x] Независимое ревью M3 завершено. Замечание по общему прогону разобрано в ExecPlan.
- [ ] Владелец отдельно принял merge; cleanup выполнен. Merge отсутствует.

## Public Contracts

В M1 реализованы типы документов, запросов и ответов для preview и confirm. В M2 зарегистрированы четыре маршрута и реализовано формирование артефакта.

| Operation | Request | Success |
|---|---|---|
| `POST /api/run-prescriptions/preview` | `{document: RunPrescriptionDocument, base_revision: strict int 0…9007199254740990}` | 200 `{preview_id:UUID, base_revision, document, fingerprint:sha256, expires_at:UTC}` |
| `POST /api/run-prescriptions/confirm` | `{preview_id:UUID, confirm:true}`; document/DB path не принимаются | 200 `RunPrescriptionVersion` |
| `GET /api/run-prescriptions/{id}/versions/{revision}` | UUID id, текстовый сегмент revision по правилу ниже | 200 `RunPrescriptionVersion` |
| `GET /api/run-prescriptions/{id}/versions/{revision}/intervals` | Те же typed path параметры | 200 `{format:"intervals_workout_text_v1", type:"Run", description:string, fingerprint:sha256}` |

Для чисел нового API и зеркала TypeScript верхняя граница M = 9007199254740991 (`Number.MAX_SAFE_INTEGER`). `revision`, `stop.value`, `target.fast`, `target.slow`, заданные `repeat_index` и `estimated_duration.seconds` — строгие целые от 1 до M включительно. `base_revision` — от 0 до 9007199254740990 включительно, чтобы base+1 оставался точным. `schema_version` фиксирован на 1. В обоих GET весь декодированный сегмент revision должен соответствовать `[1-9][0-9]*` и укладываться в диапазон до обращения за версией. `1` допустим. `0`, `01`, `-1`, `+1`, `1.0`, `1e2`, пробелы, буквы и переполнение дают 422 по revision. Вход вне диапазона отклоняется с 422 `run_prescription_invalid_request` по полю без округления и записи. Повреждённые сохранённые значения дают 503, а не ошибку ввода.

Проверить M и M+1 для положительных полей и обоих GET, M−1 и M для base_revision. Допустимая граница проходит числовую валидацию и сохраняет точность при обмене JSON с TypeScript. Для допустимых номеров по-прежнему действуют проверка существования и CAS. Превышение границы даёт 422.

`RunPrescriptionVersion = {id:UUID, revision:positive int, preview_id:UUID, document, fingerprint, confirmed_at:UTC}`. Preview/confirm identities принадлежат approved store; ни один response не содержит credentials, DB paths или придуманную provider delivery receipt. Artifact — текстовое содержимое workout, не event: отсутствуют start_date_local/external_id/moving_time/icu_training_load. Нет утверждения о доставке или пригодности к расписанию.

`RunPrescriptionDocument = {schema_version:1, id:UUID, sport:"run", title:string, steps:RunStep[]}`. `extra="forbid"`; schema_version строго integer 1. `RunStep = {id:UUID, name:string, segment_kind:"warmup"|"work"|"recovery"|"cooldown", repeat_index:positive strict int|null, stop:TimeStop|DistanceStop, target:PaceTarget, estimated_duration:ProvidedEstimate|null}`. Массив определяет ordinal; step IDs уникальны внутри документа. Repeat tree отсутствует.

`DistanceStop = {kind:"distance", value:positive strict int, unit:"m"}`. `TimeStop = {kind:"time", value:positive strict int, unit:"s"}`. Различение по kind обязательно; неизвестная единица, лишние duration/distance поля или двойное условие окончания дают validation error. Bool не является integer. Strict integer исключает ноль/минус/дробь/NaN/inf.

`PaceTarget = {type:"pace", fast:positive strict int, slow:positive strict int, unit:"seconds_per_km"}`, fast<=slow. Это существующая форма absolute pace, не новый способ назначения. Отсутствующий/невалидный обязательный target отклоняется; target не вычисляется из профиля. Metadata relative_low/relative_high/FTP/LTHR не синтезируется. HR/RPE/power conversion вне первого среза.

`steps` — непустой плоский массив. Семь шагов обязательны для контрольного примера. Один валидный шаг допустим, пустой массив даёт 422 по steps. Для v1 fast и slow задаются строго положительными целыми секундами на километр, fast ≤ slow. Дробный темп (например, 285.4), bool и строки отклоняются на preview с 422 `run_prescription_invalid_request` по конкретному полю до записи. Округление запрещено. Правило относится только к новому документу.

`ProvidedEstimate = {seconds:positive strict int, source:"provided"}` либо null. Это предоставленная метаданная, не измерение и не доверенный прогноз приложения. Для time stop тоже разрешена metadata, но она никогда не перекрывает заданные секунды. Ни estimate, ни athlete profile не обязательны для structural save/read/offline export.

Имена/title должны быть непустыми single-line строками. Валидатор не отражает исходный текст в ошибках. Serializer обязан сохранить cue без добавления measurement syntax; если произвольное имя не удаётся безопасно представить в подтверждённой грамматике, offline export даёт `run_label_not_serializable`, а не молча меняет cue. Не выдумывать provider quoting/escaping.

### Canonical fixture

Фиксированные synthetic UUID: document `94700000-0000-4000-8000-000000000001`; step IDs `94700000-0000-4000-8000-000000000101` … `...0107`. Название `Synthetic run`. Это пример для тестов, не тренировочная рекомендация.

| Ordinal | name | segment_kind | repeat_index | stop | target fast/slow seconds_per_km |
|---:|---|---|---:|---|---|
| 1 | Warmup | warmup | null | time 600 s | 360/420 |
| 2 | Rep A | work | 1 | distance 1000 m | 285/315 |
| 3 | Recovery A | recovery | 1 | time 120 s | 360/420 |
| 4 | Rep B | work | 2 | distance 1000 m | 285/315 |
| 5 | Recovery B | recovery | 2 | time 120 s | 360/420 |
| 6 | Rep C | work | 3 | distance 1000 m | 285/315 |
| 7 | Cooldown | cooldown | null | time 300 s | 360/420 |

Три варианта отличаются только estimated_duration всех work: `{seconds:270, source:"provided"}`, `{seconds:360, source:"provided"}` либо null. Step IDs, stop, targets, names и order идентичны. Варианты проверяются на одном UUID задания в последовательных версиях 1, 2 и 3 с base_revision 0, 1 и 2. Для каждой версии проверить оба GET после подтверждения третьей. Нельзя считать несколько изменённых вариантов одним идемпотентным confirm.

### Offline Intervals contract

Restricted output первого fixture:

```text
Synthetic run
- Warmup 600s 6:00-7:00/km Pace
- Rep A 1000mtr 4:45-5:15/km Pace
- Recovery A 120s 6:00-7:00/km Pace
- Rep B 1000mtr 4:45-5:15/km Pace
- Recovery B 120s 6:00-7:00/km Pace
- Rep C 1000mtr 4:45-5:15/km Pace
- Cooldown 300s 6:00-7:00/km Pace
```

Ровно семь step lines, без repeat header, скрытого duration work, дополнительного recovery или данных estimate. `m` в Intervals означает minutes; поэтому distance suffix здесь `mtr`, не `m`. [Maintainer guide](https://forum.intervals.icu/t/workout-builder/1163/1) с обновлениями distance/absolute pace и [community quick guide](https://forum.intervals.icu/t/workout-builder-syntax-quick-guide/123701) проверены 27.12.2026. Источники подтверждают грамматический контекст, не успешный server/device parse. Test parser ограничен этим подмножеством: возвращает ordered stop kind/value/unit + pace ranges; его нельзя выдавать за независимый Intervals engine.

### Errors and compatibility boundary

| Case | Нормативный результат | Side effects |
|---|---|---|
| Invalid document/path/target/estimate | HTTP 422 `detail={code:"run_prescription_invalid_request", fields:[{path,code}]}`; без raw input | Нет новых version/receipt; invalid preview также не сохраняется |
| Оба GET без версии и отметки либо confirm без token в обеих таблицах | HTTP 404 `run_prescription_not_found` | Без записей. Потеря одной стороны или конфликт связей даёт 503 `run_prescription_corrupt` |
| Stale base revision / pending preview | HTTP 409 `run_prescription_stale` | Нет version; не перезаписывать current |
| Expired pending preview | HTTP 409 `run_prescription_preview_expired` | Нет version |
| Corrupt retained data | HTTP 503 `run_prescription_corrupt` | Нет reinterpretation/repair on read |
| Подтверждённый precommit storage failure + успешный rollback | HTTP 503 `run_prescription_storage_unavailable` | Нет изменений этой операции |
| Precommit public response validation/JSON failure | HTTP 500 `run_prescription_response_invalid` | Подтверждённый rollback; нет новой version/receipt |
| Неизвестный исход confirm, включая сбой close после commit | HTTP 503 `run_prescription_commit_outcome_unknown`, operation=confirm, если ответ возможен, иначе обрыв | Повторять только тот же preview_id. Не обещать rollback |
| Неизвестный исход preview, включая потерю ответа | HTTP 503 `run_prescription_commit_outcome_unknown`, operation=preview, если ответ возможен, иначе обрыв | При неизвестном token повторить тот же document/base_revision. Допустим лишний pending без подтверждённой версии |
| Label нельзя представить | HTTP 422 `run_label_not_serializable` | Нет файла, stored document не изменяется |
| Unsupported operation на доказанной существующей boundary | Typed domain unsupported; HTTP boundary422 `run_distance_operation_unsupported` | Нет legacy fallback/output/state mutation; не создавать endpoint ради этой ошибки |
| FIT/TCX/assessment endpoint, которого нет в четырёх operations |404 стандартного router | Ноль legacy calls, никаких дополнительных routes |
| Execution assessment, только если есть доказанный reachable adapter | Domain `{status:"unassessed",reason:"distance_execution_not_supported"}`; нового HTTP assess route нет | Нет completed/missed/качества, matcher не вызывается; иначе тестируется изоляция |

Новые ошибки добавляются только на новой boundary и действительно достижимых адаптерах. Старые time-only API/error shapes не переписываются массово. Domain guard распознаёт новый versioned document до legacy projection; если старый consumer не умеет читать его, возвращает named unsupported. Selected new API read обязан вернуть полную структуру. Ни одного «удобного» adapter, который дописывает estimate в duration_seconds.

### Reachability / guard budget

| Operation | Разрешённый caller→callee path | Что проверяется |
|---|---|---|
| Preview/confirm | new router → run service → run repository → selected Database | Schema/receipt validation; никаких planning/swim/legacy calls |
| Version read | new router → run service/repository read | Полный новый document, без legacy projection |
| Offline Intervals | new router → run repository read → dedicated run serializer | Нет ordinary delivery/_step_seconds/materialization fallback |
| FIT/TCX/rescale/assessment | Нет product path из четырёх operations | Route absence/isolation; legacy files по умолчанию не редактируются |

`models/plan_intervals.py`, `models/plan_vs_fact.py`, `models/fit_export.py`, catalog rescale и ordinary delivery — не обязательные edit targets. Spy tests фиксируют ноль их вызовов для всего нового workflow. Если в будущем integration требует существующий adapter, перед edit указать exact real entrypoint, caller→callee trace и reproducer, поставить guard только там. Не создавать переход в legacy или новый API ради демонстрации guard; произвольная direct Python injection вне product path не расширяет scope. Это ограничение также заменяет прежнюю широкую формулировку A5/direct consumer tests.

API/TS: additive new DTO/routes, зеркалирование `web/lib/types.ts`/contract extraction/registry по существующему workflow; UI implementation unchanged. Existing planning/swim endpoints, thresholds, config/env и provider I/O unchanged. SQLite contract: additive **две новые таблицы** в selected database по STORAGE-947-1; создание проверено на временных базах. Migration не преобразует legacy rows, отдельный engine/library/planner не добавляется.

## Acceptance criteria

| ID | Проверяемый результат |
|---|---|
| A0 | Проверить реализацию принятого решения STORAGE-947-1. Для каждого GET на старой demo-базе подтвердить создание двух пустых таблиц только при штатной инициализации, затем первое и повторное чтение без записи. Сохранить изоляцию баз, существующие данные и границы init/reset/backup без библиотеки или планировщика. |
| A1 | Через proposed HTTP workflow seven-step fixture preview/confirm/read сохраняется целиком; calendar/cycle/checkpoint/demand fingerprints не меняются |
| A2 | Estimate 270/360/null не меняет prescription fields и serializer text; profile thresholds отсутствуют; три разных fingerprint, каждый равен fingerprint своей версии, TSS не придумывается |
| A3 | Проверены числовые границы M и base_revision, точность JSON в TypeScript. Один шаг допустим. Пустой список, дробный темп и некорректный сегмент revision на обоих GET отклоняются. Validation matrix даёт 422 field/code до записи; valid estimate не считается вторым stop |
| A4 | Offline artifact соответствует семи stop и targets; parsed fixture видит 3×distance1000m и time600/120/120/300s; provider calls запрещены |
| A5 | Четыре HTTP operations изолированы от legacy handlers; неподдерживаемые endpoints отсутствуют. Только доказанный reachable adapter требует named refusal/unassessed до fallback, без новых routes/consumer scope |
| A6 | Для обоих GET отсутствие обеих сторон даёт 404, потеря одной или противоречие даёт 503. Перед записью preview и pending confirm проверены H, R и пара последней версии. Потеря версии при сохранённой отметке даёт 503 без повторного использования номера. Confirm использует fresh clock после lock, now>=expiry даёт409; applied replay до expiry/head checks возвращает тот же receipt. Pending/apply/version linkage matrix соблюдена; cleanup не удаляет linked preview; concurrent stale409 |
| A7 | Corruption и known precommit failures не публикуют изменений; public response валидируется/кодируется до commit. Postcommit/unknown confirm outcome не обещает rollback и разрешается retry того же token; lost preview response допускает повтор preview без confirmed version. Повторное создание UUID/v1 после reset не оживляет старый token. Confirm/reset orderings, ошибка каждого нового DELETE и сбой между ними и остановка записей и отдельные сценарии A и B проверены |
| A8 | Legacy time-only projection/export/hashes и swim/program/cycle contracts сохраняются; API extraction и contributor-safe checks проходят |

## Failure, Reset, Rollback, Idempotency

В M1 проверены операции хранилища. Preview удерживает frozen document/hash/base_revision. Confirm принимает token, не новую editable document. Version + consumed preview/receipt коммитятся атомарно под writer transaction. После timeout confirm повторяется тот же token; новый preview не создаётся как замена неизвестному результату confirm.

Pending preview проверяет expiry и CAS после получения lock. Applied replay возвращает именно старую revision, даже если current уже новее. Возвращаемый receipt не меняет active plan/selection. Pending TTL=24h предложен явно; cleanup<=100 при новом preview; applied receipts/versions до full reset. Для уже удалённого pending token404, для retained expired pending409; applied replay не зависит от expiry.

- [x] Реализованы две таблицы в выбранной SQLite-базе, pending 24 часа, applied до полного сброса.
- [x] Транзакции, внедрение отказов, сброс, повторное открытие базы и восстановление проверены в изоляции.
- [x] Полный сброс атомарно удаляет обе группы записей. Проверено разделение двух временных баз.
- [x] Backup hooks и whole-store restore сохраняют preview/version/receipt согласованно.
- [x] Fresh-clock-after-lock/equal expiry, response-validation-before-commit и postcommit unknown outcome/retry проверены.
- [x] Обе очередности confirm/reset и ошибки двух DELETE проверены на уровне хранилища. В M2 проверен ответ confirm после сброса между commit и возвратом ответа.
- [x] M3. Остановка писателей, откат и включение без продления TTL проверены на временных базах.

Runtime rollback конкретизирован выше: stop/drain всех writers → compatibility patch без routes, но с init/reset/read validation → synthetic verification → отдельное feature re-enable. Нет переключения при активных old writers, DROP или продления pending TTL. Простой checkout старого binary не поддерживается. В M3 проверены остановка тестовых писателей и временный совместимый вариант точки входа. Восстановление на временной базе проверено. Личную БД не очищать и не использовать plain copy для WAL backup.

## State Boundaries and Identity

Source of truth: immutable confirmed document в run_prescription_versions выбранной Database; run_prescription_previews удерживает authority и receipt. Preview token принадлежит той же store/namespace; чужой token/read возвращает404. Request не выбирает store path/user credentials. UUID документа/шага не равен hash; изменение estimate меняет content fingerprint, но не переименовывает step UUID и не переписывает старую version. Revision CAS и receipt integrity обязательны.

Никаких planning cycle child checkpoints для хранения отдельно несcheduled документа. Никаких run nodes в swim v1/v2 с ложным kind. Никаких raw settings/files как параллельного хранения; две additive tables являются единственным storage proposal. Нет новых sync cursors: provider sync не участвует.

## Evidence Boundary Matrix

| Identity | Time/provenance | Evidence | Fallback | Expected |
|---|---|---|---|---|
| New document | estimate270/360/null, source provided | Valid explicit stops/targets | Estimate optional | Full structural save/read/export, no invented TSS |
| Existing current document | correct base | Valid frozen preview | None | One new immutable revision |
| Concurrent pending | stale base or expired token | Valid content, invalid authority | Refuse | 409, no partial version |
| Applied historical preview | after newer revision | Valid receipt | Read receipt only | Return old result, never reactivate old version |
| Known version | corrupt JSON/hash/receipt | Invalid retained evidence | Fail closed | 503, no reinterpretation |
| Legacy time-only | old version/no new discriminator | Existing snapshot | Existing path | Byte/semantic equivalence, no migration on read |
| New distance doc | actual1km at240s or360s | Execution not supported in slice | Explicit unassessed | No time-based completed/missed |
| Foreign/reset token | identity absent | No authority | None |404; no cleanup outside selected owned DB |

## RED Matrix

В строках M1–M3 указаны фактические проверки домена, хранения, HTTP, экспорта и отката. NOT YET и CONDITIONAL относятся к будущим проверкам. Исторический baseline не засчитывается как RED.

| AC | Proposed test | Expected pre-implementation failure | GREEN evidence |
|---|---|---|---|
| A0 | `test_run_prescription_store.py::test_two_tables_no_plan_no_swim_side_effect` | New repository/tables absent | M1 passed |
| A0 | `test_run_prescription_api.py::test_cold_get_initializes_selected_store_then_reads_only` для обоих GET | Без новых маршрутов нет именованного 404 и двух таблиц. Раздельно проверить SQL инициализации и обоих чтений | M2 passed |
| A1 | `test_run_prescription_api.py::test_fixture_round_trip` | New routes absent | M2 passed |
| A2 | `test_run_prescription.py::test_estimate_is_metadata` | Model absent | M1 passed |
| A3 | `test_run_prescription_api.py::test_invalid_before_write` | DTO/field errors absent | M2 passed |
| A2/A4 | `test_export_fingerprint_matches_version` | Нет привязки description к отпечатку исходной версии | M2 passed |
| A3 | `test_single_step_and_empty_steps`, `test_strict_positive_fields`, `test_envelopes`, `test_invalid_before_write` | Нет валидации домена | M1 passed. M2 passed для URL и обмена с TypeScript |
| A4 | `test_run_prescription_intervals.py::test_mixed_clock_artifact` | Serializer absent; old fallback writes time | M2 passed |
| A5 | `test_run_prescription_api.py::test_four_operations_do_not_call_legacy` | New workflow absent | M2 passed |
| A5 | `test_run_prescription_api.py::test_other_operation_routes_absent` | Isolation proof ещё отсутствует; route404 само по себе уже может быть green | M2 passed |
| A5 | Reachable-adapter guard test, только если реальный path доказан | Не придумывать RED/adapter ради guard | CONDITIONAL; path сейчас отсутствует |
| A6 | `test_run_prescription_store.py::test_confirm_clock_after_lock`, `test_expiry_equal_rejected_and_cleanup_bounded` | Fresh-clock contract отсутствует | M1 passed |
| A6 | `test_receipt_linkage_matrix`, `test_cleanup_never_deletes_linked_preview`, `test_linked_history_survives_cleanup_and_stays_readable` | New state validator/cleanup отсутствуют | M1 passed |
| A6 | `test_both_gets_version_receipt_matrix` | Не проверены 200/404/503 для текущей и исторической версии и отсутствие экспорта при ошибке | M2 passed |
| A6 | replay/stale/concurrent previews/24h/batch100 | New repository absent | M1 passed |
| A6 | `test_missing_head_version_blocks_preview_and_pending_confirm`, `test_head_receipt_mismatch` | Нет сверки H и R для обоих путей записи, включая повтор номера при H=0 | M1 passed |
| A7 | `test_reset_recreate_same_address_old_token_stays_invalid` | Нет проверки новой v1 и старого token на обоих GET и confirm | M2 passed |
| A7 | `test_public_response_validation_before_commit`, `test_commit_exception_outcome_resolved_by_same_token`, `test_lost_preview_response_only_adds_pending` | Нет контроля результата commit и close | M1 passed на границе хранения. M2 passed для test_write_outcomes |
| A7 | `test_confirm_reset_orderings`, `test_reset_propagates_run_delete_failure` | Нет сериализации подтверждения и сброса | M1 passed на двух соединениях. M2 passed для test_delayed_confirm_response_does_not_restore_after_reset |
| A7 | `test_rollback_drains_writers`, `test_compatibility_restart_preserves_run_state`, `test_reenable_does_not_extend_pending_expiry` | Сохранение истории, исходного TTL и остановка писателей | M3 passed |
| A7 | `test_compatibility_full_reset_on_separate_store` | Сценарий B, предшествующая копия, откат при сбое между DELETE и успешный reset | M3 passed |
| A7 | `test_run_prescription_store.py::test_reset_propagates_run_delete_failure` для versions и previews | Отсутствуют новые DELETE и проверка отката всей транзакции при ошибке каждого из них | M1 passed |
| A7 | `test_restart_restore_and_historical_replay`, `test_failure_between_version_and_receipt`, `test_snapshot_boundary_marks_only_confirmed_writes` | Нет нового состояния | M1 passed |
| A7 | `test_worker_interruption_around_commit` | Завершение процесса непосредственно до commit и после него, повтор через HTTP | M3 passed в обоих случаях |
| A8 | `test_legacy_time_only_fingerprint` | Изменение проекции или экспорта меняет контрольный отпечаток | M3 passed |
| A8 | existing plan/Intervals/swim contracts + extraction | Existing green baseline, regression gate | Контракты прошли. Первое падение воспроизводилось на обеих версиях. Повтор после исправления теста прошёл, см. Evidence Bundle |

## ASR / ADR Traceability

ASR-REL-1 → structure/identity round-trip; REL-2 → unsupported/unassessed; MOD-3 → immutable history compatibility; MOD-2 → Python-owned contract; SEC-1 → safe errors and selected-store ownership. ADR-0001/0011 reused: FastAPI boundary, no Streamlit expansion. New boundary found: persistence for unscheduled authored run document. Store proposal теперь exact и ограничен двумя таблицами. Повторная проверка проекта A0 пройдена. Локально реализованы M1 и M2.

## Delivery Slices

1. **M0 / docs — PASS.** Проект и критерии приёмки согласованы. Этап закрыт.
2. **M1 PASS.** Реализованы доменная модель и хранение на основе утверждённых контрактов.
3. **M2 PASS.** Четыре HTTP-операции, офлайн-экспорт, изоляция от legacy, обновление контрактов и синтетическая приёмка.
4. **M3 в работе.** Сценарии A и B проверены локально. Остаётся проверить CI для A8. Решение о merge принимает владелец.

## Evidence Bundle

- Подготовка PR 02.01.2027. База `ab608bca9ead374ed4af17d9b3a7d85a149a5867`. Отдельный коммит `e86d7c3` фиксирует дату в тесте ручной привязки. При переносе сохранён сценарий LTHR из #953, контракт TS сгенерирован заново. По команде ниже для тех же 20 файлов отпечаток кандидата PR — `342a836da6caebc23490001626954b7e8a91773e1e03b68b2de8f5abed6e7c79`. На этой базе локально прошли 464 теста, Ruff, проверки контракта, web lint и build. Полный локальный набор на предыдущей базе 1663e42 дал 5541 passed и 18 skipped после повторов. Для новой базы результат общего прогона проверяется в CI.

- M3, 28.12.2026 UTC. Локальная приёмка A7 на временных базах прошла. В `tests/smoke/test_run_prescription_lifecycle.py` и `tests/smoke/_run_prescription_worker.py` добавлены семь проверок и вспомогательный процесс. Код продукта не менялся. Тест остановил приём работ, отменил ожидающую команду, дождался выполняющегося confirm и проверил освобождение блокировки SQLite. При принудительном завершении дочернего процесса до commit сохранился исходный pending, после commit сохранилась целая версия с отметкой. Повтор того же токена после открытия базы оставил одну версию.
- Сценарий A. Временная копия api/main.py без импорта и регистрации run router запускалась в отдельном процессе. Проверка здоровья вернула 200, четыре маршрута вернули 404. Доменное чтение и отпечатки схемы и таблиц сохранились. На синтетических данных проверены цикл планирования и программа плавания. После включения за секунду до исходного срока подтверждение прошло. В момент истечения получен 409, после очистки 404. Повтор применённого токена вернул прежнюю запись.
- Сценарий B. На отдельной базе ошибка второго DELETE откатила сброс целиком. Перед успешным сбросом проверена закреплённая резервная копия по отпечаткам всей базы. Обе таблицы пусты до и после повторного открытия. После включения оба GET и подтверждение каждого прежнего токена вернули 404. Проверки моделируют локальное переключение в тестах. Рабочий сервер и личная база не затронуты.
- Совместимость A8. На чистом main `f6a7ffe4b8bf980f98d8934c7b8aab509ed0e700` и в кандидате совпал SHA-256 исходного плана, проекции и экспорта для синтетического бега по времени из _pace_run_plan — `283f04c71f576d24b551e12c22717ccd369e2d8cce267c5cf52bce33bfc08d64`. Совместный прогон 419 проверок M1–M2 и смежных модулей с семью проверками M3 дал **426 passed**, SQLite allowed=2070, blocked=0, одно предупреждение Starlette. Ruff, git diff --check, contract:extract --check, contract:inventory, web lint и build прошли с Node 24.19.0.
- Общий набор A8 от 02.01.2027 UTC на 1663e42. Локальный запуск по группам с фильтром `not live and not debug and not e2e` охватил все 5559 выбранных случаев без двойного подсчёта. Итог после повторов — **5540 passed, 18 skipped, 1 failed**, ещё 289 deselected. В том числе **1257 passed** по #947 и смежным модулям, включая все семь проверок M3. Семь тестов Garmin из общего числа прошли отдельно с разрешённым локальным HTTP-сервером на 127.0.0.1. Внешних вызовов Garmin не было. Ruff, проверка извлечённого контракта, инвентаризация четырёх операций, web lint и build прошли. На чистом 1663e42 подтверждён тот же отпечаток бега по времени. В одноразовых копиях три отрицательных контроля обнаружили оставленные маршруты, пропуск удаления preview и неверное сравнение на границе срока.
- Observed. `tests/smoke/test_manual_activity_links.py::test_api_totals_count_one_activity_after_link` вернул 0 вместо 2 до привязки на чистом 1663e42 и с #947. Inferred. Обе записи от 01.01.2026 вышли из окна в 365 дней. Verified by. При изменении только часов data.database на 01.01.2027 этот тест прошёл на обеих версиях, на 02.01.2027 обе упали. На момент первого прогона тест оставался без изменений. Последующее исправление описано выше.
- Отпечаток M3 для 20 файлов на базе `1663e4229c2a605570a1542c885fb6b8444cb437` от 02.01.2027 — `f34b88ee9575bb9e6627d66caf15fbc911168053b820d8a752780bc965f19c47`. Все 20 файлов побайтно совпали в рабочем дереве и изолированном Git-клоне. Отпечатки M1 и M2 ниже относятся к прежней базе. Воспроизведение из корня проекта через `shasum -a 256 models/run_prescription.py data/run_prescription_store.py api/run_prescription_contract.py services/run_prescriptions.py tests/smoke/_run_prescription_fixture.py tests/smoke/test_run_prescription.py tests/smoke/test_run_prescription_store.py data/database.py api/main.py api/routers/run_prescriptions.py models/run_prescription_intervals.py tests/smoke/test_run_prescription_api.py tests/smoke/test_run_prescription_intervals.py web/lib/types.ts web/lib/runPrescriptions.ts tests/contracts/registry.json tests/contracts/ts_contract.json tests/smoke/test_web_contract_drift.py tests/smoke/_run_prescription_worker.py tests/smoke/test_run_prescription_lifecycle.py | shasum -a 256`.

- **M2 PASS (28.12.2026).** Независимый ревьюер точечно перепроверил оба исправления и регрессионные тесты. **A3 PASS.** Целое из 5000 цифр в JSON на preview и confirm даёт 422 `run_prescription_invalid_request` с путём поля, без исходного числа в ответе и без записи. **A4 PASS.** Команды `press lap`, `ramp` и `freeride` в имени шага блокируют только экспорт с 422 `run_label_not_serializable`. Сохранение и чтение доступны. Оба P2 закрыты. Перепроверка была статической. При ревью и закрытии этапа тесты не перезапускались.
- M2 после исправлений A3 и A4, 28.12.2026. На исходной версии `079408bc…b01b92` девять новых случаев дали 8 failed и 1 passed. После исправлений все девять прошли. Объединённый изолированный прогон дал **419 passed** (71 проверка M2, 115 проверок M1, 130 проверок контрактов и архитектуры, 103 смежные проверки). SQLite allowed=1961, blocked=0. Одно предупреждение Starlette о переходе с httpx. Ruff, git diff --check и contract:extract --check прошли. Полный набор проекта, CI и живую интеграцию не запускали.
- M2 до исправлений P2, 28.12.2026. На изолированной копии M1 с отпечатком `ed2a5723…178e0237` сначала упали 46 новых тестов. После расширения набора повторный контроль на той же версии M1 дал 62 failed. На локальной реализации M2 прошли все 410 выбранных проверок, включая 62 новых, 115 M1, 130 проверок контрактов и архитектуры и 103 смежных проверки. SQLite allowed=1896, blocked=0. Одно предупреждение Starlette о переходе с httpx. Ruff, git diff --check, contract:extract --check, contract:inventory, web lint и build прошли с Node 24.19.0. Отдельная временная проба скомпилировала TypeScript и проверила точность MAX_SAFE_INTEGER в четырёх вызовах с подменой fetch. Полный набор проекта, CI и откат совместимой сборки в M2 не проверялись.
- POST preview/confirm проходят через `api/routers/run_prescriptions.py`, сервис M1 и выбранную SQLite-базу. Оба GET используют get_version. Только GET intervals передаёт документ в `models/run_prescription_intervals.py`. Проверки показали ноль вызовов старых обработчиков и провайдеров. Отдельные маршруты FIT, TCX, assessment, rescale и delivery отсутствуют. Экспорт принимает в названии и подсказках слова из букв Unicode, разделённые одиночными пробелами. Имена шагов дополнительно проверяются на команды Intervals.icu согласно A4. Остальные подписи сохраняются при валидном вводе, но экспорт возвращает 422 run_label_not_serializable без изменения документа. Текст проверен локальным разбором ограниченной грамматики. Совместимость с парсером сервера или устройства не проверялась.
- Отпечаток M2 на базе `f6a7ffe4b8bf980f98d8934c7b8aab509ed0e700` — `e149b8d1a1b61555bdbf95c9d04d48b521968a0c96d3e3405b68ccca475b1f9e`. Все 18 файлов совпали с изолированной проверенной копией. Для воспроизведения выполнить `shasum -a 256 models/run_prescription.py data/run_prescription_store.py api/run_prescription_contract.py services/run_prescriptions.py tests/smoke/_run_prescription_fixture.py tests/smoke/test_run_prescription.py tests/smoke/test_run_prescription_store.py data/database.py api/main.py api/routers/run_prescriptions.py models/run_prescription_intervals.py tests/smoke/test_run_prescription_api.py tests/smoke/test_run_prescription_intervals.py web/lib/types.ts web/lib/runPrescriptions.ts tests/contracts/registry.json tests/contracts/ts_contract.json tests/smoke/test_web_contract_drift.py | shasum -a 256`.

- Baseline: main `f6a7ffe4b8bf980f98d8934c7b8aab509ed0e700`. Existing dirty files preserved.
- На изолированной копии `f6a7ffe4b8bf980f98d8934c7b8aab509ed0e700` до реализации упали 95 проверок. Причины — отсутствующие модули, типы и обе таблицы. После подключения проверки DTO первые 95 прошли. Расширенный набор выявил ещё один отказ при пропуске INSERT. После исправления и дополнительных проверок первый прогон M1 до независимого ревью дал 106 passed, SQLite allowed=502, blocked=0. Тестовые данные синтетические.
- До исправлений P2 независимого ревью M1 на изолированной копии main с локальными изменениями. Из 5362 проверок по фильтру `not live and not debug and not e2e` в трёх группах сразу прошли 5309. При повторном запуске прошли семь проверок HTTP-заглушки с доступом к loopback, одна проверка правил ревью с Node 24 и 27 пропущенных проверок существующих контрактов с локальным TypeScript. Суммарно 5344 прошли, 18 пропущены (данные и фикстуры, локальная среда и зависимости). Это сводка отдельных прогонов. Ruff и git diff --check прошли. Пять проверок конкуренции M1 дополнительно прошли по три раза.
- SHA-256 восьми локальных файлов кода и тестов M1 — `ed2a5723b4382e46f5482d76077b6cdf74bedf7e58910229a2bf6d2a178e0237`. На момент закрытия M1 файлы совпадали с проверенной копией. В M2 добавлен DTO экспорта в api/run_prescription_contract.py, для сравнения с M1 нужна его исходная редакция. Для воспроизведения из корня репозитория выполнить `shasum -a 256 models/run_prescription.py data/run_prescription_store.py api/run_prescription_contract.py services/run_prescriptions.py tests/smoke/_run_prescription_fixture.py tests/smoke/test_run_prescription.py tests/smoke/test_run_prescription_store.py data/database.py | shasum -a 256`. Отдельного коммита, PR и CI нет.
- На изолированной копии до исправлений прошли 106 проверок M1, упали все 9 новых. После исправлений прошли **115 проверок M1** и отдельно **507 смежных проверок** модулей с `clear_all_data` (одно предупреждение Starlette). Ruff и `git diff --check` прошли. Полный набор проекта после исправлений не перезапускался.
- Независимый ревьюер сначала дал NOT READY, затем точечно проверил исправления и регрессионные тесты. **A6 PASS.** Некорректная `applied_revision` блокирует создание preview и подтверждение ожидающего токена с 503 без записи. **A7 PASS.** Если DELETE пропущен и в любой из двух таблиц остались строки, сброс откатывается. После успешного сброса старый токен даёт 404. Оба P2 закрыты. Повторное ревью было статическим, тесты при нём и при закрытии M1 не перезапускались.
- Historical tests from task: 103 focused passed (2.94s), two characterization/control probes passed (0.05s); earlier255 passed (7.03s). Not rerun for document creation; not GREEN new feature.
- Локальный жизненный цикл проверен в M3. Коммита реализации и CI нет. Проверка на устройстве вне границ среза.
- M1 включает `models/run_prescription.py`, `api/run_prescription_contract.py`, `data/run_prescription_store.py`, хуки инициализации и полного сброса в `data/database.py` и границу резервного копирования в `services/run_prescriptions.py`. M2 добавляет четыре маршрута, офлайн-сериализатор Intervals и контракт API↔TS.
- Независимый ревьюер дал NOT READY по редакции #947 от 2026-12-27T15:57:37Z. Затем тот же ревьюер точечно перепроверил редакцию от 2026-12-27T17:07:06Z, локальные ExecPlan и slice spec на базе `f6a7ffe4b8bf980f98d8934c7b8aab509ed0e700`. Итог повторной проверки — **M0 PASS**. Блокеров для передачи M1 по проекту нет.
- P2 (A0) закрыт. Штатная инициализация отделена от чтения без записи. Для обоих GET описана проверка первого и повторного запроса на старой demo-схеме. P3 (A7) закрыт. Ошибка каждого нового DELETE прерывает транзакцию сброса. Прежняя локальная обработка ошибок сохраняется. Ревью подтвердило достаточность критериев. Полная HTTP-приёмка A0–A8 ещё предстоит.
- Реализация проверена в изолированных копиях. Личная БД, сервер владельца и внешние провайдеры не использовались.

## Blocks evidence boundary

Knowledge search/get выполнен на предыдущем docs-only этапе 27.12.2026; выводы перенесены без изменения, это не новая проверка физиологии: REF-692 **C+** (narrative framework, mixed populations, general interval training) and REF-3959 **C** (running coaching practice, Tier1–3 per card; triathlon transfer only to running). Neither proves a software schema, 3×1000m dose or superiority over timed repeats. Source minutes vs curator metre example is interpretation, not established contradiction. No SUPERSEDED_BY in the opened cards. No direct comparison in this inspected set; no claim about the whole literature. PHYS/SYNTH context retained in issue #947 belongs to #884 target/assessment policy and adds no acceptance criterion here.

Requirement is preservation of explicit user/coach choice. Seven-step fixture is synthetic. New thresholds, training advice and physiology policy are outside this technical slice.

## Review Findings

| Severity | Observed → Inferred → Verified by | Gate | Owner/status |
|---|---|---|---|
| M2 P2 / A3 | Три проверки целых из 5000 цифр в `test_oversized_json_integer_keeps_field_and_does_not_write` подтвердили 422 с путём поля и неизменность обеих таблиц. | PASS | Закрыто 28.12.2026 |
| M2 P2 / A4 | Пять сценариев `test_step_directives_block_only_export` подтвердили отказ при экспорте. Контроль `test_step_directive_substrings_are_plain_text` сохранил обычный текст. | PASS | Закрыто 28.12.2026 |
| M1 P2 / A6 | MAX скрывал ошибочную отметку. Проверяем тип и диапазон каждой applied_revision. Шесть вариантов test_invalid_applied_revision_blocks_writes прошли. | PASS | Закрыто 28.12.2026 |
| M1 P2 / A7 | RAISE(IGNORE) пропускал DELETE. Проверяем обе таблицы до commit. Проверены откат и 404 после успешного сброса. | PASS | Закрыто 28.12.2026 |
| Design P2 / STORAGE-947-1 | Direct reuse не подходит → minimal two-table proposal описан → M1 passed | M0 PASS, M1 passed | Spec/Architecture Owner + human owner |
| M0 P2 / первый GET | `api/deps.py::_db_for_path` при пустом кеше создаёт `Database(path)`, конструктор вызывает `init_tables`. A0 разделяет штатную инициализацию и чтение. | Закрыто на повторной проверке A0, M1 passed в хранилище, M2 passed для HTTP | Spec/Architecture Owner |
| M0 P3 / reset | `data/database.py::_clear_all_data` локально обрабатывает часть прежних `OperationalError`. A7 требует передачи ошибок обоих новых DELETE наружу. | Закрыто на повторной проверке A7, M1 passed | Spec/Architecture Owner |
| Design P2 / повтор номера | При утрате v1 MAX по versions даёт пустую историю, но R=1. Проверка H=R и последней пары обязательна для обеих записей. | Addressed in docs, M1 passed | Spec/Architecture Owner |
| Design P2 / связь при GET | Проверка только versions скрывала потерю строки при сохранившейся отметке. Оба GET проверяют две стороны в одном снимке. | Уточнено в A6, M1 passed в хранилище, M2 passed для HTTP | Spec/Architecture Owner |
| Design P2 / confirm clock | Prelock time может допустить expired после ожидания lock → callable sampled после lock и equality-expiry rejection зафиксированы → M1 passed | Addressed in docs; M1 passed | Spec/Architecture Owner |
| Design P2 / receipt consistency | Null markers допускают linked version в одиночном CHECK → explicit linkage matrix и NOT EXISTS cleanup predicate добавлены → M1 passed | Addressed in docs; M1 passed | Spec/Architecture Owner |
| Design P2 / commit outcome | Поздний сбой не отменяет committed version → public encoding до commit и unknown outcome/retry semantics заданы → M1 passed | Addressed in docs; M1 passed | Spec/Architecture Owner |
| Prior issue scope P2 | Distance scoring would require duration matcher change → defer matching/Coach/UI/FIT-TCX support → scope and AC now explicitly narrowed | Resolved in issue; guards only | #947 backlog |

## Native Review Rounds

| Round | SHA | Trigger | Findings disposition | Stop/exception |
|---:|---|---|---|---|
| 1 | NOT YET | manual, no request sent | N/A | Not started |
| 2 | NOT YET | scoped delta after first round | N/A | Not started |

## Final Verdict


**M0 PASS (27.12.2026). M1 PASS и M2 PASS (28.12.2026).** Владелец закрыл M2 после независимой перепроверки. Задача #947 открыта. Профильные проверки M3 прошли. Ревью M3 подтвердило A7 без новых P1/P2. После отдельного исправления теста локальный набор прошёл с повторами. Для A8 требуется CI на версии PR. Полная приёмка #947 ещё не проведена. Раунды ревью PR не начинались (0/2).

Revision note 27.12.2026: по поручению владельца исправлены три P2 в дизайне, добавлены deterministic confirm/reset и rollback tests, guards ограничены реальной достижимостью. Нет product edits, тестового кода, DDL, запуска агентов или утверждения о GREEN.

Revision note 27.12.2026. Закрыт проектный P2 повторного использования номера. Уточнены количество шагов, точность темпа, источник fingerprint, два сценария повторов, формат URL и повторное создание после reset. Все новые проверки пока описаны только как требования.

Revision note 27.12.2026. Согласованы 404 и 503 для обоих GET, безопасный диапазон целых API и две независимые проверки отката. Реализация и проверки продукта не запускались.

Revision note 27.12.2026. Уточнены A0 и A7 после независимой проверки M0. Изменены только документы и описание #947.

Revision note 27.12.2026. Зафиксирован PASS независимой перепроверки M0. Статусы будущих тестов и приёмки реализации не изменены.

Revision note 27.12.2026. По поручению владельца добавлены результаты локальной реализации M1. Публичный контракт и границы первого среза сохранены.

Revision note 28.12.2026. По решению владельца закрыт M1. Зафиксированы независимый PASS, отпечаток проверенной версии и результаты после исправлений. M2 не начат.

Revision note 28.12.2026. По поручению владельца реализован M2. Записаны результаты RED и GREEN, ограничения экспорта и версия локального кода. M3 не начат.

Revision note 28.12.2026. По решению владельца закрыт M2. Зафиксированы независимый PASS по A3 и A4, результаты проверок и отпечаток 18 файлов. Задача #947 открыта.

Revision note 02.01.2027. Обновлены результаты M3 и отпечаток на локальном HEAD 1663e42. Проверки A7 и сценарии совместимости прошли. Общий прогон A8 остаётся открытым из-за воспроизводимого падения на исходной базе. M3 не закрыт.
