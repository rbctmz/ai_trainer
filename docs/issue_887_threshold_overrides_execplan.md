# Редактор порогов #887: ручные FTP и LTHR поверх импортированного профиля

This ExecPlan is a living document. The sections `Progress`, `Surprises & Discoveries`, `Decision Log`, and `Outcomes & Retrospective` must be kept up to date as work proceeds.

This document is maintained in accordance with `.agent/PLANS.md` in the repository root. The normative Class A slice specification it implements is `docs/issue_887_threshold_overrides_slice_spec.md` (redaction 2.1, after independent review rounds 1–2: R1–R7 dispositions in spec §Disposition); read that file first — it contains owner decisions D1–D14, resolver regimes, the `after_reset` preview contract, the evidence matrix, and the RED matrix. Where this plan and the slice spec disagree, the slice spec wins and this plan must be corrected in the same commit.

## Purpose / Big Picture

Сегодня FTP атлета приходит только из синка Intervals.icu (и из `.env` как запасной вариант для расчёта нагрузки), а изменить его можно только правкой окружения или внешнего сервиса. После релиза 1 этой работы атлет открывает «Настройки → Тренировки и пороги», вводит FTP 255 Вт, видит единицу измерения и предупреждение, что это заметное изменение действующего значения, нажимает явную кнопку сохранения — и с этого момента локальный расчёт нагрузки и новые планы используют 255, даже если следующий синк привезёт 245. На экране честно видны обе цифры и серверно вычисленный результат кнопки «Вернуть автоматический выбор»: после сброса TSS вернётся к 245 (или к env/builtin, если профиля нет), а planning — к импульсному значению профиля или к отсутствию цели. Вчерашняя тренировка, сохранённая до ручной правки, от сегодняшней правки не изменится: ручной порог применяется к истории только там, где доказан точный момент старта активности и ручное значение тогда действовало. LTHR редактор добавляется релизом 2 после #735 и в релиз 1 не входит, кроме зарезервированных ключей схемы.

## Progress

- [x] (2026-12-13) Slice spec + ExecPlan v1; независимое ревью раунд 1 — BLOCK (R1–R7).
- [x] (2026-12-13) Редакция 2 по R1–R7; раунд 2: R1/R2/R4/R5/R7 закрыты, R3/R6 P2 закрыты редакцией 2.1 в обоих документах. Бюджет ревью 2/2; M0 и M1 делегируемы сейчас, M2 — после этих уточнений (внесены).
- [x] M0: baseline characterization 198 passed на `e0c6a95` (выполнено владельцем 2026-12-13 до делегирования M1).
- [x] M1: журнал + резолвер с режимами current/historical/unknown_start + `Settings.*_EXPLICIT` (write-API нет). Draft PR #888: RED — коллекция падала на отсутствующем API, затем 6 поведенческих падений по ревью раунда 1; GREEN — 22 passed в `test_threshold_overrides.py`, baseline + новые = 220 passed одним прогоном.
- [x] (2026-12-16) M2 в #889. Garmin, repair и пары Bike HR учитывают FTP на доказанное время старта. Проверены оба инварианта R6 и drift по D15. После интеграции с `2363175` прошли 231 тест M0–M2 и отдельно два теста планирования в UTC.
- [x] (2026-12-16) M3. Новые планы учитывают ручной FTP и его источник. Реализация на базе `9e80450` прошла 596 тестов и семь независимых сценариев. PR #903 вошёл в main как `dc8165e`.
- [x] (2026-12-17) M4. Чтение `effective_thresholds` и предпросмотр сброса вошли в main через #904 (`444ddc2`). Прошли 377 тестов и четыре независимые HTTP-проверки. CI после слияния зелёный.
- [x] (2026-12-17) M5. PUT и явный сброс FTP с проверками D10, D11 и D14 вошли в main через #905 (`0d29a8f`). Локально прошли 485 тестов и 14 независимых HTTP-сценариев. После слияния прошли 4983 теста Python и 195 браузерных тестов.
- [x] (2026-12-17) M6. В ветке на базе `0d29a8f` реализованы редактор FTP в Настройках и карточка «Обзора». Финальная приёмка и слияние отслеживаются отдельно.
- [ ] M7 (релиз 2 после #735). Ручной LTHR для каждой дисциплины. [Матрица перехода](issue_887_m7_lthr_slice_spec.md) и [прогресс проверки](issue_887_m7_lthr_execplan.md).
- [ ] Финальная приёмка релиза 1: contributor-safe, Web E2E, lint/build, contract freshness, независимое ревью, human merge gate.

## Surprises & Discoveries

- **Observed** — на 320 × 700 после перехода из «Обзора» фокус оставался на заголовке порогов, но при поздней загрузке покрытия заголовок уходил за экран.
  **Inferred** — перед целевой секцией появлялся высокий список сигналов. Перестановка секций без резерва высоты давала обратную проблему для `#coverage`.
  **Verified by** — в `test_threshold_journey.py` оба сценария с задержкой ответа воспроизводили уход заголовка за экран. Пороги размещены между копиями и покрытием. Пока идёт запрос профиля, под форму зарезервировано место. Обе проверки прошли.

- **Observed** — на `7fa3751` при одновременных PUT ответ мог вернуть значение соседнего запроса. При отказе записи в `coach_decisions` и установка, и сброс оставляли строку в журнале, хотя клиент получал ошибку.
  **Inferred** — отдельные транзакции разделяли изменение порога, запись аудита и чтение ответа.
  **Verified by** — в `tests/smoke/test_threshold_settings_api.py` три сценария падали до исправления. В `e739d51` они прошли с общей транзакцией `BEGIN IMMEDIATE`. Тесты проверяют конкурирующие значения, повтор одинакового PUT и отказ аудита через триггер SQLite на временной БД.

- **Observed** (R1, подтверждено автором редакции 2): repair в `data/database.py` запускается при открытии БД и перезаписывает строки (`_repair_legacy_activity_tss`, ~1071–1130); Garmin-batch берёт одно FTP на пакет (`services/sync.py:693`); `parse_utc_instant` превращает date-only строку в полночь UTC (`datetime.fromisoformat`).
  **Inferred**: без явного режима `unknown_start` сегодняшний ручной FTP протечёт в исторические строки при reopen.
  **Verified by**: спека D7 + RED-тесты reopen по обе стороны set/reset в M2; falsifier — вчерашняя доказанная активность меняет `tss_ftp_used` после сегодняшнего set.

- **Observed** (R4, воспроизведено): `_power_tss(60, 200, 1e-160)` и `_hr_tss(60, 150, 1e-160)` бросают `OverflowError`; при 1 Вт результат конечен (4 000 000 TSS).
  **Inferred**: любого конечного положительного ввода недостаточно; нужен целочисленный нижний порог.
  **Verified by**: D10 (целое [1, 1000]) + девять негативных API-тестов в M5.

- **Observed** (R2): пустой журнал при per-discipline резолвере меняет run/swim числа относительно скалярного legacy (ревьюер: `_hr_tss` 84,7 при 163 против 77,9 при 170; существующий planning-тест ожидает скалярную цель).
  **Inferred**: релиз 1 обязан быть FTP-only; LTHR-переход — отдельное решение #735.
  **Verified by**: characterization baseline в M0/M1 зелёная до и после релиза 1.

- **Observed** (R6, синтетика раунда 2): Intervals-only строка 60 мин/200 Вт при FTP 250 после импорта — 90 `intervals_icu_provider_fallback`; после открытия БД repair переводит её в локальный 64 `power_tss_bike`, а нагрузка на связи остаётся 90 при обоих открытиях. При manual 255 на старте локальный результат ожидается 61,5.
  **Inferred**: «сохранить provider-fallback после reopen» и «сохранить область repair» — разные инварианты; противоречие снимается их разделением, а не заморозкой метода.
  **Verified by**: два инварианта в спеке (State Boundaries) + characterization в M2 до правок repair.

- **Observed** (R7): `web/scripts/extract-contract.mjs` читает `web/lib/types.ts` и пишет `tests/contracts/ts_contract.json`.
  **Inferred**: в v1 направление было перепутано; клиент остался бы без полей при зелёном `--check`.
  **Verified by**: D13 + порядок M4 (типы → реестр → extract → check).

## Decision Log

- (2026-12-17) M6 показывает сравнение перед каждым допустимым сохранением, включая закрепление импортированного FTP. В D10 нет численной границы заметного изменения. Фильтр 10% из D15 относится к серверной проверке расхождения с прошлыми тренировками.

- Decision: релиз 1 — только FTP, включая UI; LTHR-ключи зарезервированы схемой, LTHR-поведение релиза 1 не меняется.
  Rationale: R2 — нельзя одновременно сохранять прежние числа и менять источник для run/swim до #735.
  Date/Author: 2026-12-13, Spec / Architecture Owner по ревью R1 и рекомендации владельца.

- Decision: резолвер имеет три режима; `unknown_start` исключает manual на всех ступенях и не трактует дату как полночь.
  Rationale: R1; доказанным считается только старт с временем в исходной строке.
  Date/Author: 2026-12-13, Spec / Architecture Owner.

- Decision: откат кода ограничен (D12): поддержан forward-fix или restore бэкапа до фичи; старый repair при открытии пересчитает manual-строки по profile-only.
  Rationale: R1 gate требует выбрать исправление вперёд или явный лимит допустимого отката.
  Date/Author: 2026-12-13, Spec / Architecture Owner.

- Decision: ручной ввод — только JSON-целое [1, 1000] Вт (релиз 2: [1, 250] уд/мин), без округления; агент-лог без чисел.
  Rationale: R4 overflow + решения владельца по открытым вопросам раунда 1.
  Date/Author: 2026-12-13, Spec / Architecture Owner.

- Decision: порядок M1→M6 открывает write-API только после готовности потребителей FTP (история, planning, drift, API-чтения).
  Rationale: R1 gate («Не открывать запись до готовности потребителей FTP, включая Planning»).
  Date/Author: 2026-12-13, Spec / Architecture Owner.

## Outcomes & Retrospective

M1 вошла в main через #888. В M2 проверка полного импорта выявила потерю времени старта при нормализации даты. Новые строки сохраняют признак `started_at_proven`. Для старых строк без этого признака ровно полночь остаётся неподтверждённой.

При проверке обновления с `914ff5a` две из шести проверок падали из-за разных типов ID у активности и пары. После приведения ключей к строкам прошли все шесть сценариев для TEXT и INTEGER. Проверены дата без времени, полночь и точное время при первом открытии и повторном открытии. Вызов синхронизации не нужен. Регрессия со старой схемой входит в `tests/smoke/test_threshold_manual_consumers.py`.

В M3 ручное значение и профиль читаются в транзакции сбора входных данных. При активной ручной настройке `planning_ftp` входит в зависимости превью, даже если его число совпало со снимком профиля. Без неё прежний состав входов сохраняется. Подтверждение устаревшего превью требует пересборки. При повторном подтверждении уже опубликованного плана сохраняется исходный результат.

Для проверки M3 к команде M0 из Concrete Steps добавлены `tests/smoke/test_threshold_overrides.py`, `tests/smoke/test_threshold_manual_consumers.py`, `tests/smoke/test_threshold_planning.py`, `tests/smoke/test_planning_build*.py`, `tests/smoke/test_planning_entry_capture_m4b.py` и `tests/smoke/test_issue_554_review_*.py`. В отдельной синтетической проверке семь сценариев падали до M3 и прошли после него. В частности, при ручных 255 Вт и новом снимке 245 Вт велосипедные этапы связок и одиночные сессии строятся по 255 Вт, после сброса новый план использует 245 Вт. В отсутствие профиля после сброса используется RPE.

В M4 пять сценариев контракта GET падали до реализации из-за отсутствия `effective_thresholds`. На собранной ветке прошли M0, тесты `test_threshold_{overrides,manual_consumers,planning}.py`, сверка HTTP с контрактом, тесты экстрактора, валидатора и инвентаризации API. Проверены `contract:extract -- --check`, `contract:inventory`, Ruff, lint и build.

Профиль и ручной FTP читаются из одного снимка SQLite. Тест в `test_api_athlete_profile_contract.py` меняет оба значения между чтениями. Первый ответ и предупреждение показывают исходные 255 Вт, следующий запрос видит 280 Вт. В отдельных HTTP-проверках на временных базах подтверждены изоляция демо, различение явных и встроенных 250 Вт, сохранение дробного FTP и совпадение предпросмотра с результатом сброса через хранилище. Запись через API остаётся задачей M5.

В M5 оба маршрута возвращают объект FTP той же формы, что `effective_thresholds.ftp` при GET. Для PUT нужен `application/json` с единственным целочисленным полем `value`. Для POST сброса тело пустое. В M6 можно вызвать `postJSON(path, undefined)`. Неверный ввод даёт 422 без эха данных. Повтор команды сохраняет факт обращения в аудите с результатом `no_change`, не добавляя событие порога.

Сценарии контракта сначала получили четыре ответа 404 на M4. Проверка реестра дополнена поддержкой PUT. К набору M4 добавлены `test_threshold_settings_api.py`, проверки брифинга, Agent Log v2, решений коуча, автоматических копий и SQLite restore. Синтетическая проверка подтвердила, что при восстановлении из файла сохраняются и ручной FTP, и его аудит. Личные данные не использовались.

### M6. Настройки и Обзор

Атлет должен сразу видеть FTP для нагрузки и новых планов, сравнить его с импортом и понять последствия сброса. «Обзор» показывает значение для TSS и источник даже при отсутствии профиля. Ссылка переводит фокус на «Тренировки и пороги». Форма сохраняет только по явной команде. Результат сброса для обоих контекстов приходит от сервера. Выбор источников, LTHR, максимальный пульс и перерасчёт истории в интерфейс не добавлялись.

Сценарий с реальным API на временной демо-БД падал на базе M5 из-за отсутствующего поля. После интеграции проверены сохранение с клавиатуры, обновление импортированного профиля при активном ручном FTP, переход из «Обзора» и сброс. В отдельном проходе импорт 245,5 Вт остался дробным, ручные 300 Вт пережили имитацию импорта 255 Вт, сброс вернул 255 Вт. Вторая временная БД осталась без изменений. Синхронизация с внешним провайдером и проверка владельцем в этот прогон не входили.

Проверки на 320, 390 и 1280 px в двух темах находятся в `tests/e2e/test_threshold_*.py`. Включены ошибки чтения и записи, запрет повтора при сохранении, разные источники без профиля и отсутствие цели в новых планах. [Снимки изолированного сценария](design/evidence/issue-887/).

## Context and Orientation

Репозиторий: FastAPI в `api/`, Next.js в `web/`, доменная логика в общем Python. Streamlit удалён (ADR-0011).

Ключевые файлы:

- `config/settings.py:173-175` — `USER_FTP=250`, `USER_LTHR=170` (дефолты), `USER_MAX_HR=185` (мёртв, вне scope). M1 добавляет `USER_FTP_EXPLICIT`/`USER_LTHR_EXPLICIT` (присутствие в `os.environ`).
- `data/athlete_profile_store.py` — образец store (DDL, append-only, `ftp_history`/`ftp_timeline`).
- `data/database.py` — инициализация таблиц (~396, рядом `create_athlete_profile_table`), фасады, `clear_all_data` (~5798, список таблиц ~5893), `_repair_legacy_activity_tss` (~1071, UPDATE при открытии, датированный FTP через `resolve_ftp_for_activity`).
- `data/data_processor.py` — `resolve_athlete_tss_profile` (21), `parse_utc_instant` (39; date-only → полночь — для резолвера нужен отдельный признак наличия времени), `resolve_ftp_for_activity` (77, verified), `_power_tss`/`_hr_tss` (230–243, делитель в квадрате), `resolve_tss` (394, скалярный lthr — релиз 2).
- `services/sync.py:309` — sync профиля из Intervals до расчёта; `:693` — одно FTP/LTHR на Garmin-batch.
- `services/intervals_icu.py:782,829` — нормализация (lthr только из cycling) и sync снимка. Журнал не затрагивает.
- `services/bike_hr_pairs.py:~101` — датированный FTP из истории; скалярный lthr.
- `services/activity_ingest.py:221-254` — Intervals-ingest: provider TSS сохраняется при отсутствии локального; приоритет не менять (R6).
- `api/planning_service.py:1429,1752` — сырой профиль и `build_zone_snapshot` без env.
- `models/workout_catalog.py:~802` — `_resolve_provenance` жёстко подписывает `athlete_profile.*`.
- `models/threshold_drift.py` — дрейф FTP; сегодня ранний выход без профиля (D15 меняет источник сравнения).
- `api/routers/athlete_profile.py` — `GET /api/athlete-profile`; сырой профиль отделён от `effective_thresholds`. Предупреждения доступны и при `has_data=false`.
- `api/routers/settings.py` + `api/briefing_settings.py` — прецедент записи настройки и demo через `get_database` (`api/deps.py`).
- `web/lib/types.ts:~740` — типы профиля. Контракт: `web/scripts/extract-contract.mjs` читает types.ts и реестр `tests/contracts/registry.json`, запись — `tests/contracts/ts_contract.json`; команда `npm --prefix web run contract:extract` (D13).
- `web/app/settings/page.tsx` — композиция Настроек; `web/components/dashboard/AthleteProfileCard.tsx` — карточка «Обзора» (при отсутствии профиля утверждает «использует .env» — M6 исправляет на эффективное значение).

Термины: «доказанный старт» — `started_at_utc` содержит дату **и время** и разбирается `parse_utc_instant`; «unknown_start» — всё остальное; «автоматическая база» — резолвер без manual-слоя (profile → env/builtin для TSS).

## Plan of Work

M0 (baseline). Прогоните characterization-набор из Concrete Steps на неизменённом дереве; зафиксируйте зелень, включая run-планирование по скалярному LTHR. Это доказательство «пустой журнал = сегодняшние числа».

M1 (store + резолвер). Создайте `data/threshold_override_store.py` по образцу `AthleteProfileStore`: DDL из спеки, транзакционный append (сравнение повтора D11 внутри транзакции), current-state, state-at-instant. Подключите DDL в инициализации `Database` и тонкие фасады; добавьте журнал в `clear_all_data`. В `config/settings.py` — флаги явности. В `data/data_processor.py` — резолвер с режимами `current`/`historical`/`unknown_start`: доказанность старта определяется наличием времени в исходной строке (не полагайтесь только на `parse_utc_instant`); historical при доказанном старте сначала смотрит manual-at, при отсутствии возвращает маркер «manual неприменим», не подмешивая текущий. Переключите `resolve_athlete_tss_profile` на current-режим с сохранением чисел при пустом журнале. Write-API на этом шаге нет.

M2 (исторические потребители + drift). Сначала characterization по двум инвариантам R6: provider-нагрузка на связи неизменна при импорте и reopen; область локального пересчёта repair — как сегодня (переход fallback→local при пустом журнале зафиксирован синтетикой: 90→64 при FTP 250). Не расширяйте и не сужайте область repair. Затем: в `_repair_legacy_activity_tss` и `services/bike_hr_pairs.py` — manual-at при доказанном старте (по сырому входу до нормализации; обе формы `2026-07-10` / `2026-07-10T00:00:00Z` — отдельными тестами полного пути), далее прежний датированный profile-path, итог — автоматическая база без manual; локальный FTP для мощности — at-start по D7 (контрольный пример: manual 255 → 61,5 TSS при provider 90 на связи; второй reopen повторяет первый). В Garmin-batch (`services/sync.py`) — per-activity manual-at при доказанном старте, иначе автоматическая база пакета; датированный profile-history в batch не вводится. В `models/threshold_drift.py` источник сравнения — эффективное текущее FTP (D15), но фильтр не тронут: окно 30 дней, последний пригодный `tss_ftp_used`, порог 10% (тесты: manual 250 без снимка против 250/260/275/300/нет активности → пусто/пусто/предупреждение/предупреждение/пусто); роутер профиля зовёт drift и при `has_data=false`.

M3 (planning FTP). `build_zone_snapshot` — через current-резолвер (manual → profile → None), добавьте `zone_snapshot_sources`, пробросьте до каталога; `_resolve_provenance` берёт фактический источник с legacy-фолбэком. Characterization: нет источника → RPE как сегодня; старые чекпойнты байт-стабильны.

M4 (API чтения + контракт по D13). Исполнитель: Domain / API Implementer. Сначала типы в `web/lib/types.ts` (`effective_thresholds` по форме спеки; `lthr` — legacy-скаляр релиза 1) и сценарии реестра (ответы без профиля, оба `after_reset`-случая R3, будущие маршруты записи — записи пока нет, реестр описывает существующую поверхность). Затем `GET` добавляет `effective_thresholds` с серверным `after_reset` по обоим контекстам; docstring исправлен. Затем `contract:extract`, `--check`, inventory, contract-тесты.

M5 (write-API FTP; открывается только после M1–M4). Роуты в `api/routers/settings.py` или отдельном роутере по образцу briefing: `PUT /api/settings/thresholds/ftp`, `POST .../ftp/reset`. Валидация доменная + Pydantic strict-int: отклонить bool, float (включая 255.0), строку, null, пусто, 0, >1000 (D10). Идемпотентность D11 внутри транзакции store. Агент-лог: только факт/поле/дисциплина/результат; тест с контрольным 987 (успех и 422). Demo через `get_database`. Обновите реестр/контракт по D13.

M6 (UI, роль UI / Design Specialist). Секция «Тренировки и пороги» в `/settings`: FTP с единицей Вт, предупреждение о заметном изменении до подтверждения, действующее значение+источник, импортированное, `after_reset`-preview обоих контекстов, явная кнопка сохранения, «Вернуть автоматический выбор». Карточка «Обзора» — на эффективном FTP/источнике (текст про `.env` только при источнике env/builtin). E2E 320/390/1280, обе темы, клавиатура.

M7 (релиз 2). После #735 порядок источников, интерфейс, PUT/reset `lthr/{sport}` и отдельные проверки определены в [спецификации M7](issue_887_m7_lthr_slice_spec.md). Решения первого релиза выше описывают состояние до этого перехода.

## Concrete Steps

Рабочий каталог — корень репозитория; `source ai_trainer_env/bin/activate` один раз.

M0 baseline (ожидается зелёный; число — в отчёт):

    python scripts/run_isolated_tests.py -m "not live and not debug and not e2e" tests/smoke/test_athlete_profile.py tests/smoke/test_athlete_profile_store.py tests/smoke/test_api_athlete_profile_contract.py tests/smoke/test_threshold_drift.py tests/smoke/test_workout_catalog.py tests/smoke/test_workout_catalog_v2.py tests/smoke/test_planning_checkpoint_history.py tests/smoke/test_activity_ingest.py tests/smoke/test_bike_hr_quality_pairs.py tests/smoke/test_activity_tss_reconciliation.py tests/smoke/test_garmin_sync_service.py "tests/smoke/test_api_planning.py::test_explicit_plan_build_prefers_running_pace_then_lthr_then_rpe"

Каждый milestone:

    python -m ruff check .
    python scripts/run_isolated_tests.py -m "not live and not debug and not e2e" tests/smoke/<focused>
    npm --prefix web run contract:extract -- --check   # с M4

HTTP-проверка эффекта (M4/M5, только изолированная БД через тесты):

    GET /api/athlete-profile (нет профиля, manual нет) → effective_thresholds.ftp.tss.source = env|builtin_default, planning.value = null
    PUT /api/settings/thresholds/ftp {"value":255} → 200; tss/planning = 255/manual; after_reset.tss = env|builtin
    повтор PUT 255 → 200, строк журнала не прибавилось
    POST /api/settings/thresholds/ftp/reset → значения = after_reset до сброса

## Validation and Acceptance

По RED-матрице slice spec (редакция 2.1), включая обязательные R1 reopen-сценарии по обе стороны set/reset, `unknown_start` для date-only, интервальные примеры R6 (два инварианта, контроль 90→64 и manual 255→61,5) и девять негативных вводов R4. Полный контур перед PR релиза 1:

    python scripts/run_isolated_tests.py -m "not live and not debug and not e2e" tests/
    npm --prefix web run lint && npm --prefix web run build
    python -m pytest -m e2e tests/e2e -q

## Idempotence and Recovery

Создание таблицы идемпотентно; repair при доказанном старте детерминирован и не flip-flop между открытиями. Откат — по D12 спеки (forward-fix или restore бэкапа до фичи; старый код на manual-строках TSS не гарантирует). Частичное применение срезов безопасно: до M5 write-API нет, журнал в проде пуст.

## Artifacts and Notes

- Нормативная спека: `docs/issue_887_threshold_overrides_slice_spec.md` (таблица disposition R1–R7).
- Ревью раунда 1: BLOCK, 1/2; раунд 2 — только дельта R1–R7.
- M7 гейтится спецификацией #735; ключи дисциплин в схеме не означают LTHR-поведения релиза 1.
