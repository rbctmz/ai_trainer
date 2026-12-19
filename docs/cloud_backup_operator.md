# Облачные снимки: операторский контур M2/M3 (#626 / #754 / #757)

M2 добавляет отправку и проверку готового снимка через restic. По умолчанию
контур выключен. Этот документ и пример LaunchAgent не устанавливают задание,
не создают рабочий repository и не разрешают личное включение. M3 добавляет
read-only API/web status и ежемесячный isolated full-domain drill. Контракт:
[cloud_backup_slice_spec.md](cloud_backup_slice_spec.md); локальные копии и
остановленное восстановление: [sqlite_backup_restore.md](sqlite_backup_restore.md).

## Что запускается

Один существующий checkout тренера и его Python, отдельная короткая команда:

```text
/absolute/ai_trainer/ai_trainer_env/bin/python /absolute/ai_trainer/scripts/cloud_backup.py status --config /absolute/private/cloud/config.json
/absolute/ai_trainer/ai_trainer_env/bin/python /absolute/ai_trainer/scripts/cloud_backup.py run --config /absolute/private/cloud/config.json
/absolute/ai_trainer/ai_trainer_env/bin/python /absolute/ai_trainer/scripts/cloud_backup.py drill --config /absolute/private/cloud/config.json
```

`status` читает только операционные метаданные. Он не открывает SQLite, не
загружает ключи, не обращается к сети и не создаёт отсутствующие пути. `run`
требует явный opt-in, совпадение выбранной real SQLite и включённых локальных
снимков. Demo/acceptance отказывают до чтения cloud config. Сначала выполняется
существующий `check_snapshot(reason='cloud_upload')`, затем готовые `snapshot.db`
и `manifest.json` копируются под локальной блокировкой в приватный staging.
Сеть начинается после освобождения блокировки и проверки самой staging SQLite.
Изменение config во время подготовки прекращает попытку до загрузки ключей.

Repository ID проверяется до отправки. Успех публикуется после no-cache restore
точного restic snapshot ID и сравнения manifest, SHA-256, схемы и типизированных
строк. Неизменившийся локальный снимок повторно проверяется из облака без новой
отправки. Сбой после отправки до receipt может дать дубликат при повторе.

## Приватная конфигурация

Один отдельный каталог вне checkout и BACKUP_DIR: владелец текущий пользователь,
режим `0700`; config/receipt `0600`, без symlink/hardlink. Минимальный config:

```json
{"version": 1, "enabled": false}
```

После отдельного решения о включении оператор заполняет все поля:

```json
{
  "version": 1,
  "enabled": true,
  "database_path": "/absolute/selected/ai_trainer.db",
  "backup_root": "/absolute/local/backups",
  "source_namespace": "<64 lowercase hex from the checked local manifest>",
  "repository_url": "s3:https://s3.cloud.ru/ai-trainer-backups/<dedicated-prefix>",
  "expected_repository_id": "<64 lowercase hex from the existing restic config>",
  "aws_profile": "ai-trainer-backups",
  "keychain_service": "ai-trainer-cloud-backup"
}
```

Плейсхолдеры намеренно не проходят валидацию. `database_path`/`backup_root` должны
совпадать с выбранными `Settings.DATABASE_PATH`/`Settings.BACKUP_DIR`; local
`AUTO_BACKUP_ENABLED` должен быть включён. `source_namespace` берётся из
проверенного локального manifest, а не угадывается. Источник и снимок должны
содержать `user_settings.dataset_origin=real`. Unknown provenance отказывает.
Путь `Settings.CLOUD_BACKUP_CONFIG` разрешается независимо от пути SQLite;
CLI всегда требует явный `--config` и ничего не создаёт при импорте Settings.

Для одного repository используется один config/каталог и один LaunchAgent.
Каталог содержит `receipt.json`, lock и временные каталоги только своей попытки.
Чужие, подменённые и повреждённые данные не дают разрешения на cleanup/adoption.
Автоматического удаления старых orphan-каталогов нет.

## Зависимость и ключи

Проверенная версия — restic **0.19.1** по `/opt/homebrew/bin/restic` (macOS
Apple Silicon). Другие версии/платформы этим контуром пока не заявлены.
Repository version 2 должен уже существовать в отдельно согласованном prefix.
Продукт не выполняет `init`, `unlock`, `forget` или `prune`. Создание рабочего
repository и независимого recovery kit — отдельный операторский шаг с владельцем.

S3 key ID/secret читаются только из явно выбранного раздела приватного
`~/.aws/credentials`; fallback на DEFAULT, session token и inherited AWS keys
не используются. Для отправки и восстановления AWS CLI не требуется. Сам файл ключей не попадает в
payload. Не добавляйте ключи или пароль в Git, SQLite, plist, аргументы команды
или журналы.

Для замера объёма используется AWS CLI v2 по пути `/opt/homebrew/bin/aws`.
После успешной проверки облачной копии и завершения плановой проверки
восстановления, если она требовалась, задание суммирует размеры текущих
объектов выделенного префикса через `ListObjectsV2` со всеми страницами.
Сюда входят служебные файлы restic. Старые версии объектов и незавершённые
загрузки в сумму не входят. Это оценка объёма репозитория, а не счёт провайдера.

Замер занимает до 15 секунд и запускается при запасе от 30 секунд.
Если CLI отсутствует или запрос не удался, остаётся прошлый замер с датой.
До первого замера в настройках объём неизвестен. Результат хранится отдельно
от квитанции в приватном файле `storage-v1-<digest>.json` рядом с конфигурацией.
Открытие настроек не вызывает запрос к S3. При объёме от 5 000 000 000 байт
карточка показывает предупреждение. Загрузка продолжается без изменения хранения.

Отдельный пароль restic хранится в macOS Keychain как generic password:
service = `keychain_service`, account = `ai-trainer-cloud-backup`. Оператор
создаёт запись через Keychain Access и разрешает доступ выбранному Python.
Чтение выполняется с отключённым интерактивным UI: locked/missing/ACL denial
даёт `cloud_credentials_unavailable`, а не диалог фонового задания. Реальное
Keychain provisioning/ACL в M2 автоматически не проверяется и не меняется.

Независимо от единственного Mac сохраните пароль restic, repository URL/ID
и инструкцию получения новых S3 ключей. Без пароля зашифрованные копии не
восстановить. Проверка хранения recovery kit остаётся личной приёмкой.

При согласованной ротации S3 ключа оператор обновляет только выбранный профиль,
проверяет явный `run` с readback и затем отзывает старый ключ. При утрате ключа
получают новый у провайдера; история repository и пароль restic сохраняются.
Смена пароля restic/recovery kit — отдельная операция; M2 не выполняет её и
не меняет ключи автоматически.

## Расписание после отдельного включения

[Шаблон LaunchAgent](../deploy/macos/ai-trainer-cloud-backup.plist.example)
содержит только абсолютные плейсхолдеры. Оператор подставляет существующие
Python/script/config/WorkingDirectory. Отдельный runtime clone не требуется.
Заданы `RunAtLoad` и каждый час на минуте 0; `KeepAlive` отсутствует. Шаблон
не устанавливается из приложения или тестов. Команды `launchctl` здесь не
выполнялись. Перед ручной установкой требуется согласованная проверка config,
ключей, recovery kit, стоимости и успешного readback.

На macOS скрипт `run` с родителем launchd (PID 1) проверяет System Capabilities
через `/usr/sbin/ioreg`. При DarkWake без графической подсистемы один процесс
ждёт следующего пробуждения, проверяя состояние каждые 20 секунд работы Mac.
Два полных пробуждения по краям интервала в 12 секунд засчитываются только
при непрерывном бодрствовании. Это позволяет пропустить короткие системные
пробуждения и выполнить одну отправку после возвращения пользователя.
Скрипт не будит Mac, не удерживает его от сна и не меняет настройки питания.

Во время ожидания не запускаются worker, локальная проверка и сеть.
Даты receipt и ошибки сохраняются. По истечении суток при следующей проверке
полное пробуждение разрешает обычную попытку, DarkWake завершает ожидание
без отправки с прежним статусом. Если macOS не возвращает известный режим,
действует обычный запуск. Перед отправкой оператор заново проверяет конфигурацию.
При ручном запуске из терминала ожидания нет. Существующий LaunchAgent
с прямым вызовом Python менять не требуется.

Сон/выключение Mac пропускают запуски. RPO оценивается по покрытой локальной
проверке, а не по времени upload. Пропущенный запуск не считается успехом.
Отключение: сначала выгрузить известное задание, затем поставить `enabled:false`;
историю repository, password и локальные снимки сохранить.

## Результат и отказы

CLI печатает безопасный JSON, без путей, URL, ID repository и секретов.
`degraded` возвращает exit 2. Состояния: disabled, unknown, ready, stale,
degraded; даты last attempt/verified/covered check/drill сохраняют разные смыслы.
`run` после успешного upload/readback выполняет drill, если он ещё не проходил
либо с успеха прошло30дней. Если выбранный source файл потерян, enabled hourly
run всё равно выполняет due remote-only drill: upload остаётся degraded, данные
не создаются заново. Upload и drill входят в общий600секундный bound.
Явный `drill` доступен независимо от отсутствующих local DB/snapshots/receipt;
он не подтверждает свежесть локального покрытия и возвращает state unknown с
независимым результатом drill. GET `/api/backup/cloud/status` читает только
метаданные и не запускает проверку/SQLite/ключи/сеть. UI показывает локальную
копию, подтверждённое облачное покрытие/чтение и проверку восстановления отдельно.
`ready` требует текущий локальный generation и обе даты verified/covered не
старше 24 часов. Ошибка сохраняет предыдущие успешные даты, но не зелёный статус.

`cloud_busy` — занята локальная/restic блокировка; не удалять lock принудительно.
`cloud_config_invalid`/`cloud_identity_unknown` — проверить привязку и metadata,
не выполнять автоматический init/adoption. `cloud_local_backup_unavailable`/
`cloud_snapshot_invalid` — проверить выбранный real store и локальные снимки.
`cloud_credentials_unavailable`/`cloud_auth_failed` — оператор проверяет профиль
и Keychain. `cloud_network_failed`/`cloud_timeout` — следующая явная попытка
безопасна; `cloud_state_unwritable` требует проверки приватного каталога.
Raw restic stdout/stderr не публикуются.

## Изолированный drill и потеря ноутбука

Drill проверяет existing repository ID, выбирает последний remote snapshot для
фиксированного host ai-trainer и восстанавливает exact ID с no-cache/verify в
новый private temp. Manifest namespace, bytes/hash, integrity/schema и typed
fingerprints всех таблиц сверяются; реальные readers читают cycle/checkpoints,
matches/feedback/readiness/decisions/provider/manual identity. Source не нужен
и не заменяется. Успех обновляет только last_drill_at; upload/covered даты не
выдумываются. Foreign/corrupt receipt отказывает до сетевой операции; отсутствующий
receipt допустим. Ошибка/неполный drill сохраняет предыдущую успешную дату и
даёт cloud_drill_failed; просрочка — cloud_drill_due. Private drill_pending
отмечает фазу до чтения из облака; interruption/watchdog не затирают успешный
upload и делают незавершённый drill видимым. CLI drill с warning даёт
exit2. Молчаливого выбора более старой копии после ошибки нет.

После утраты Mac получить независимый recovery kit (пароль restic, repository
URL/ID, сохранённый config с source_namespace) и новые S3 credentials у Cloud.ru.
В новом private config сохранить прежнюю repository/source binding; запускать
явный drill до личной активации. Это удаляет проверенный temp после проверки.
Для сохранения выбранной восстановленной копии оператор отдельно скачивает
проверенный exact snapshot ID в новый private target по restic/runbook, сверяет
manifest и затем согласует stopped-service restore с rollback по локальному
runbook. Старый namespace не перепривязывается к новой БД автоматически.
Потеря всех паролей restic означает невосстановимость; S3 secret её не исправляет.
При corrupt snapshot оператор явно выбирает предыдущую копию для отдельной
проверки; history не удаляется. Личный source restore — отдельное разрешение.

Весь операторский запуск ограничен 600 секундами, staging под local lock —
10 секундами. На macOS общий лимит включает сон компьютера. Во сне код не
выполняется. После пробуждения родительский процесс проверяет остаток времени
с интервалом до секунды. Если лимит истёк до подтверждения отправки, сохраняются
даты предыдущей успешной проверки и выставляется `cloud_timeout`. Если
отправка уже подтверждена, прерывание последующей локальной очистки не отменяет
это подтверждение. Следующая попытка выполняется по обычному расписанию.

При timeout уничтожается группа процессов этой попытки и удаляется
лишь её собственный временный каталог с прежней идентичностью. Успех не
публикуется до полной readback-проверки. Локальная retention остаётся 14 daily /
8 weekly / latest / reset pins. Облачного prune в v1 нет: объём и стоимость
растут; наличие Free Tier не доказывает нулевую стоимость.

## Проверенная граница и рабочая приёмка15.11.2026

M2 проверяется синтетическими SQLite и fake transport; отдельный тест использует
настоящий restic с локальным зашифрованным repository, если бинарник установлен.
В CI без restic этот тест явно skipped. Это не live Cloud.ru, не реальный
Keychain/LaunchAgent. M3 native LOCAL encrypted domain fixture проверяет потерю
локальных originals/receipt и идентичные проекции в двух свежих процессах
приложения; RTO измеряется в этом synthetic сценарии, не на личной БД.
Ранее выполненный маленький
Cloud.ru probe описан в #626 comment 6879508968 и не заменяет эти приёмки.

После отдельного подтверждения владельца рабочая macOS установка обновлена до
main2f42cf7 (#758), выбранная БД перенесена в application-data directory с
проверенным safety backup и сохранёнными source/rollback. Local и cloud opt-in
включены только в её приватной конфигурации. Пароль restic хранится в Keychain;
полный recovery kit в iCloud «Пароли» владелец проверил на другом устройстве.
Это выполненная личная приёмка custody, а не автоматическая проверка iCloud.

Настоящие Cloud.ru upload/exact-ID readback и full-domain drill прошли. Отдельный
remote-only запуск с новым config без receipt и недоступными source/local backups
прошёл за11.186s; production не удалялась и не заменялась. Неверный пароль restic
отклонён с exit12. Hourly LaunchAgent установлен, фактический RunAtLoad завершился
exit0; local/cloud API и рабочий UI показали ready. По read-only listing выделенного
prefix все10 объектов STANDARD,3,513,529байт на18:35Z. Это снимок объёма, не тариф
и не гарантия бесплатного хранения. Публичное evidence — #626/#622; приватные
операторские receipts содержат binding и не публикуются.

Ограничения остаются: RPO требует работающего Mac/сети/credentials, месячный
drill проверен первоначальным запуском, не месяцем наблюдения. RTO относится к
текущему объёму и сети. Cloud prune отсутствует, стоимость контролирует владелец.
Bucket policy отдельно не аудировалась: приватность сообщена владельцем; код не
меняет ACL. Default-off для остальных установок сохранён.
