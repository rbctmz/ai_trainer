"""Garmin sync orchestration helpers."""
from __future__ import annotations
from services.snapshot_runtime import backup_boundary

from dataclasses import dataclass, field
from datetime import datetime, timedelta
import logging
import time
import uuid
from typing import Any, Dict, Literal, Mapping

from config.settings import Settings
from data.data_processor import (
    ActivityProcessor,
    resolve_auto_threshold,
    resolve_historical_manual_threshold,
    resolve_activity_lthr,
    resolve_activity_proven_instant,
)
from data.data_processor_phase1 import Phase1DataProcessor
from data.threshold_override_store import DISCIPLINES, ManualThresholdTimeline
from models.activity_intervals import normalize_garmin_splits_payload
from services.activity_ingest import ingest_provider_activity, normalize_provider_activity
from services.swim_workout_fact import sync_garmin_swim_references
from services.sync_cursor import bounded_cursor_date, resolve_window_from_cursor
from utils.app_state import HeadlessState
from utils.product_semantics import normalize_sport_key

from . import garmin as garmin_service
from . import intervals_icu as intervals_icu_service


logger = logging.getLogger(__name__)

SyncCounts = Dict[str, int]
DEFAULT_SYNC_DAYS = 30
_TRANSIENT_ERROR_MARKERS = (
    "429",
    "rate limit",
    "rate-limit",
    "too many requests",
    "timed out",
    "timeout",
    "temporar",
    "503",
    "502",
    "connection aborted",
    "connection reset",
    "connection error",
    "remote disconnected",
)


def _resolve_batch_activity_ftp(database, activity, auto_ftp):
    """Per-activity FTP for a Garmin sync batch (#887 D7).

    A proven raw Garmin start (``startTimeGMT`` with a time component, even
    genuine midnight) resolves the manual layer at that instant; without a
    raw start the stored form applies (exact-midnight stored values stay
    unproven). No applicable manual value -> the batch automatic base,
    which excludes the current manual value.
    """
    raw_start = activity.get("startTimeGMT")
    if raw_start:
        hist = resolve_historical_manual_threshold(
            database, "ftp", "bike", started_at_raw=raw_start
        )
    else:
        # Batch rows were normalized this run (date-only starts became
        # None), so a present started_at_utc proves its own time component
        # — raw semantics apply, unlike legacy stored rows in repair/pairs.
        hist = resolve_historical_manual_threshold(
            database,
            "ftp",
            "bike",
            started_at_raw=activity.get("started_at_utc"),
        )
    return hist["manual_value"] if hist["manual_value"] is not None else auto_ftp


def _resolve_batch_activity_lthr(database, activity, profile, *, timelines=None):
    """The normalized Garmin row retains whether its raw start contained a time."""
    sport = normalize_sport_key(activity.get("sport"))
    if sport not in DISCIPLINES:
        return None
    instant = resolve_activity_proven_instant(
        activity.get("started_at_utc"), activity.get("started_at_proven")
    )
    return resolve_activity_lthr(
        database, sport, profile=profile, proven_instant=instant,
        timeline=timelines[sport] if timelines is not None else None,
    )["value"]


def _empty_activity_counts() -> SyncCounts:
    return {"new": 0, "updated": 0, "skipped": 0}


def _empty_sync_counts() -> SyncCounts:
    return {"new": 0, "updated": 0}


# Provider-neutral progress contract lives in services.sync_contracts (review P1.1
# / §5): neither the Garmin nor the Intervals adapter owns the shared type. Re-exported
# here so every existing ``from services.sync import SyncProgressUpdate`` keeps working.
from services.recovery_analytics import (  # noqa: E402
    build_capture_failure_block,
    project_recovery_capture,
)
from services.sync_contracts import SyncProgressCallback, SyncProgressUpdate  # noqa: E402


@dataclass
class GarminSyncResult:
    """Structured sync result that the UI can render."""

    activity_result: SyncCounts = field(default_factory=_empty_activity_counts)
    hrv_result: SyncCounts = field(default_factory=_empty_sync_counts)
    sleep_result: SyncCounts = field(default_factory=_empty_sync_counts)
    health_result: SyncCounts = field(default_factory=_empty_sync_counts)
    training_status_result: SyncCounts = field(default_factory=_empty_sync_counts)
    warnings: list[str] = field(default_factory=list)
    details: list[str] = field(default_factory=list)
    success_messages: list[str] = field(default_factory=list)
    mode: str = "full"
    days: int = DEFAULT_SYNC_DAYS
    # Which provider this result came from. Additive in M1 (§5); defaults to
    # 'garmin'. M2 adds the internal structured capture result alongside it.
    source: str = "garmin"
    recovery_capture: dict[str, Any] | None = None
    backup: dict[str, Any] | None = None

    def totals(self) -> SyncCounts:
        """Aggregate new/updated/skipped counts across every synced domain."""
        domain_results = (
            self.activity_result,
            self.hrv_result,
            self.sleep_result,
            self.health_result,
            self.training_status_result,
        )
        return {
            "new": sum(counts.get("new", 0) for counts in domain_results),
            "updated": sum(counts.get("updated", 0) for counts in domain_results),
            "skipped": self.activity_result.get("skipped", 0),
        }


@dataclass(frozen=True)
class SyncWindow:
    """Resolved date range for one sync run."""

    start_date: datetime
    end_date: datetime
    days: int
    mode: str  # "full" | "incremental"


def resolve_sync_window(
    database: Any,
    days: int | None = None,
    now: datetime | None = None,
    *,
    max_cursor_age_days: int | None = None,
) -> SyncWindow:
    """Pick the date range to sync.

    Explicit ``days`` forces a full reload of that period. Without it the window
    starts at the oldest of the per-table latest dates, re-syncing that boundary
    day on purpose: same-day activities and evolving daily metrics arrive after
    the first sync of the day, and the date-keyed UPDATE path absorbs the overlap
    without duplicates.
    """
    end_date = now or datetime.now()

    if days is not None:
        if max_cursor_age_days is not None:
            raise ValueError("bounded incremental sync cannot reload history")
        days = max(1, int(days))
        return SyncWindow(end_date - timedelta(days=days), end_date, days, "full")

    # TD-005/D3 (#355): the Garmin ACTIVITY window comes from the shared cursor
    # table, exactly like Intervals (`services.sync_cursor`). A present cursor
    # re-syncs the boundary day (overlap 1); a corrupt cursor fails closed; only
    # an ABSENT cursor falls back to the legacy per-table latest dates below.
    get_cursor = getattr(database, "get_sync_cursor", None)
    cursor_value = get_cursor("garmin", "activities") if callable(get_cursor) else None
    if max_cursor_age_days is not None:
        bounded_cursor_date(cursor_value, day=end_date.date(), max_age_days=max_cursor_age_days)
    if cursor_value:
        start_date, resolved_end, _bootstrapped = resolve_window_from_cursor(
            cursor_value,
            now=end_date,
            overlap_days=1,
            bootstrap_days=DEFAULT_SYNC_DAYS,
            max_cursor_age_days=max_cursor_age_days,
        )
        gap_days = max(1, int((resolved_end.date() - start_date.date()).days))
        return SyncWindow(start_date, resolved_end, gap_days, "incremental")

    get_latest = getattr(database, "get_latest_data_dates", None)
    latest_dates: dict[str, str | None] = {}
    if callable(get_latest):
        try:
            latest_dates = get_latest() or {}
        except Exception:  # pragma: no cover - defensive path
            latest_dates = {}

    known_dates = sorted(value for value in latest_dates.values() if value)
    if not known_dates:
        return SyncWindow(
            end_date - timedelta(days=DEFAULT_SYNC_DAYS),
            end_date,
            DEFAULT_SYNC_DAYS,
            "full",
        )

    try:
        start_date = datetime.strptime(known_dates[0], "%Y-%m-%d")
    except ValueError:
        return SyncWindow(
            end_date - timedelta(days=DEFAULT_SYNC_DAYS),
            end_date,
            DEFAULT_SYNC_DAYS,
            "full",
        )

    gap_days = (end_date.date() - start_date.date()).days
    if gap_days < 0:
        gap_days = 0
    if gap_days > DEFAULT_SYNC_DAYS:
        start_date = end_date - timedelta(days=DEFAULT_SYNC_DAYS)
        gap_days = DEFAULT_SYNC_DAYS

    return SyncWindow(start_date, end_date, max(1, gap_days), "incremental")


def _advance_garmin_activity_cursor(
    database: Any,
    end_date: Any,
    *,
    clean: bool,
) -> None:
    """Advance the shared Garmin activity cursor after a clean fetch+ingest pass.

    A dirty pass (fatal fetch error) advances nothing so the next run re-reads
    the same window; the idempotent upsert absorbs the overlap. Per-activity
    warnings do NOT block the advance (M1-T3b contract): the batch was processed.
    """
    if not clean:
        return
    set_cursor = getattr(database, "set_sync_cursor", None)
    if not callable(set_cursor):
        return
    value = end_date.date().isoformat() if hasattr(end_date, "date") else str(end_date)[:10]
    set_cursor("garmin", "activities", value)


def build_sync_status_payload(result: GarminSyncResult, days: int | None = None) -> dict[str, Any]:
    """Build a dashboard-friendly summary of the latest sync outcome."""
    if days is None:
        days = result.days
    synced_at = datetime.now().isoformat(timespec="seconds")
    period_label = (
        f"последние {days} дней"
        if result.mode == "full"
        else "период с последней синхронизации"
    )
    activity_changes = result.activity_result["new"] + result.activity_result["updated"]
    recovery_changes = (
        result.hrv_result["new"]
        + result.hrv_result["updated"]
        + result.sleep_result["new"]
        + result.sleep_result["updated"]
        + result.health_result["new"]
        + result.health_result["updated"]
        + result.training_status_result["new"]
        + result.training_status_result["updated"]
    )

    if result.warnings:
        title = "Синхронизация Garmin завершена частично"
        summary = (
            f"За {period_label} удалось получить не все данные. "
            "Проверьте замечания ниже, затем решите, нужен ли повторный запуск."
        )
        severity = "warning"
        sync_state = "partial"
    elif activity_changes > 0:
        title = "Синхронизация Garmin завершена"
        summary = (
            f"Загружены свежие тренировки и метрики за {period_label}. "
            "Теперь можно сразу перейти к интерпретации формы и ближайшей нагрузки."
        )
        severity = "success"
        sync_state = "succeeded"
    elif recovery_changes > 0:
        title = "Синхронизация Garmin обновила сигналы восстановления"
        summary = (
            f"Новых активностей за {period_label} не появилось, "
            "но HRV, сон или статус тренированности обновились."
        )
        severity = "success"
        sync_state = "succeeded"
    else:
        title = "Новых Garmin данных не найдено"
        summary = (
            f"За {period_label} новых записей не появилось. "
            "Можно продолжить анализ по уже сохранённым данным."
        )
        severity = "info"
        sync_state = "succeeded"

    payload = {
        "sync_state": sync_state,
        "severity": severity,
        "title": title,
        "summary": summary,
        "synced_at": synced_at,
        "days": days,
        "mode": result.mode,
        "counts": result.totals(),
        "activity_changes": activity_changes,
        "recovery_changes": recovery_changes,
        "highlights": list(result.success_messages[:4]),
        "notices": list((result.warnings + result.details)[:4]),
        # Additive in M1 (§5): the sole new key vs. the pre-M1 payload (gate M1-T3).
        "source": result.source,
    }
    # Issue #562 M4: публикуется только очищенная проекция блока capture —
    # служебный возврат обёртки (episode_refresh со str(exc)) наружу не идёт.
    capture = project_recovery_capture(getattr(result, "recovery_capture", None))
    if capture is not None:
        payload["recovery_capture"] = capture
    from services.snapshot_runtime import attach_sync_backup
    return attach_sync_backup(payload, result.backup)


@backup_boundary("provider_sync", database_arg="state", response=True, changed=True)
def sync_garmin_data(
    state: HeadlessState,
    days: int | None = None,
    on_progress: SyncProgressCallback | None = None,
    capture_run_id: str | None = None,
    *,
    max_cursor_age_days: int | None = None,
) -> GarminSyncResult:
    """Synchronize Garmin activities and related health metrics into local storage.

    ``days=None`` runs an incremental sync from the last known data in the DB;
    an explicit ``days`` forces a full reload of that period.
    """
    if not garmin_service.is_authenticated(state):
        raise ValueError("Не подключен к Garmin Connect")

    client = garmin_service.get_client(state)
    database = state.database
    window = resolve_sync_window(database, days, max_cursor_age_days=max_cursor_age_days)
    result = GarminSyncResult(mode=window.mode, days=window.days)

    # Refresh the athlete's FTP/weight/LTHR from Intervals.icu (issue #102) before
    # resolving any activity's TSS this run, so a freshly-synced FTP is used
    # immediately rather than only on the *next* sync. A missing configuration
    # or a failed request is folded into warnings, never raised: this is an
    # optional signal the rest of the Garmin sync does not depend on.
    profile_sync = intervals_icu_service.sync_athlete_profile(database)
    if not profile_sync["synced"] and profile_sync["reason"] != "not_configured":
        result.warnings.append(f"⚠️ Intervals.icu athlete profile: {profile_sync['reason']}")

    start_date, end_date, days = window.start_date, window.end_date, window.days
    date_list = _build_date_list(start_date, end_date)

    _emit_progress(
        on_progress,
        percent=10,
        message=(
            f"📊 Загрузка активностей за {days} дней..."
            if window.mode == "full"
            else "📊 Загрузка новых данных с последней синхронизации..."
        ),
        step_text="Шаг 1/5: Получение активностей...",
    )

    activities, activities_error = garmin_service.get_activities_with_error(
        state,
        start_date,
        end_date,
    )
    if activities_error and activities_error.get("message"):
        result.warnings.append(activities_error["message"])

    _emit_progress(
        on_progress,
        percent=30,
        message=f"⚙️ Обработка {len(activities)} активностей..." if activities else "⚙️ Новые активности не найдены",
        step_text="Шаг 2/5: Обработка активностей...",
        stats_message=f"Найдено активностей: {len(activities)}" if activities else None,
    )
    result.activity_result = _sync_activities(
        database,
        activities,
        warnings=result.warnings,
        activity_intervals_client=client,
    )
    sync_garmin_swim_references(database, as_of=end_date.date())
    _advance_garmin_activity_cursor(database, end_date, clean=not activities_error)

    _emit_progress(
        on_progress,
        percent=70,
        message="💓 Загрузка HRV и данных восстановления...",
        step_text="Шаг 3/5: Загрузка HRV...",
    )
    hrv_data, hrv_warnings = _collect_hrv_data(client, date_list, on_progress)
    _extend_warnings(result.warnings, hrv_warnings)

    _emit_progress(
        on_progress,
        percent=80,
        message="😴 Загрузка данных сна...",
        step_text="Шаг 4/5: Загрузка сна и здоровья...",
    )
    sleep_data, daily_health_data, phase1_warnings = _collect_phase1_daily_data(
        client,
        date_list[: min(len(date_list), days + 1)],
    )
    _extend_warnings(result.warnings, phase1_warnings)

    _emit_progress(
        on_progress,
        percent=85,
        message="🎯 Загрузка статуса тренированности...",
        step_text="Шаг 4/5: Загрузка сна и здоровья...",
    )
    training_status_data, training_status_warnings = _collect_training_status_data(client)
    _extend_warnings(result.warnings, training_status_warnings)

    _emit_progress(
        on_progress,
        percent=95,
        message="💾 Сохранение расширенных данных...",
        step_text="Шаг 5/5: Сохранение данных...",
    )

    # Metric-scoped provenance keeps Garmin and Intervals coexistence
    # deterministic.  Provider-only fields (sleep stages, stress/body battery)
    # remain available even when Intervals is the primary wellness source.
    for values in hrv_data.values():
        if values.get("rmssd") is not None:
            values["rmssd_source"] = "garmin"
    for values in sleep_data.values():
        if values.get("total_sleep_minutes") is not None:
            values["total_sleep_source"] = "garmin"
        if values.get("sleep_score") is not None:
            values["sleep_score_source"] = values.get("sleep_score_source") or "garmin"
    for values in daily_health_data.values():
        if values.get("resting_hr") is not None:
            values["resting_hr_source"] = "garmin"
        if values.get("steps") is not None:
            values["steps_source"] = "garmin"

    if hrv_data:
        result.hrv_result = database.sync_hrv_data(hrv_data)
    if sleep_data:
        result.sleep_result = database.sync_sleep_data(sleep_data)
    if daily_health_data:
        result.health_result = database.sync_daily_health(daily_health_data)
    if training_status_data:
        result.training_status_result = database.sync_training_status(training_status_data)
        # Issue #565: отклонённая более старая запись readiness не теряется молча.
        rejected_readiness = int(
            result.training_status_result.get("stale_readiness_rejected", 0) or 0
        )
        if rejected_readiness:
            result.warnings.append(
                "⚠️ Garmin readiness: пропущено записей с более старой датой измерения — "
                f"{rejected_readiness}"
            )


    # Scientific capture is derived and fail-open: a valid Garmin sync is not
    # rolled back if the prospective journal cannot be refreshed. Test/fake
    # database handles that predate the journal simply skip this optional hook.
    # API jobs pass a stable full UUID; direct/demo callers receive one here.
    if callable(getattr(database, "save_readiness_snapshot", None)):
        effective_capture_run_id = capture_run_id or str(uuid.uuid4())
        try:
            from services import recovery_analytics

            capture_result = recovery_analytics.capture_post_sync_recovery_state(
                database,
                capture_run_id=effective_capture_run_id,
                provider="garmin",
            )
            result.recovery_capture = dict(capture_result.get("recovery_capture") or {}) or None
        except Exception:
            # Defensive last boundary: the provider sync stays committed and no
            # raw exception text enters the future public response contract. The
            # code is a literal on purpose: this branch is reachable even when the
            # wrapper import itself failed, so its constants may be unavailable.
            logger.warning(
                "recovery capture failed: %s", "snapshot_capture_failed", exc_info=True
            )
            result.recovery_capture = build_capture_failure_block(
                provider="garmin",
                capture_run_id=effective_capture_run_id,
            )

        block = result.recovery_capture or {}
        status = str(block.get("status") or "capture_failed")
        revision = block.get("revision")
        if status == "capture_failed":
            reason = str(block.get("reason") or "snapshot_capture_failed")
            _append_warning(result.warnings, f"⚠️ Recovery snapshot capture: {reason}")
        else:
            result.details.append(f"Recovery snapshot: {status} · rev {revision or '—'}")

    result.details.extend(_build_sync_details(sleep_data, daily_health_data, training_status_data))
    result.success_messages = _build_success_messages(result)

    _emit_progress(
        on_progress,
        percent=100,
        message="✅ Синхронизация завершена!",
        step_text="✅ Синхронизация завершена!",
    )

    return result


def _emit_progress(
    on_progress: SyncProgressCallback | None,
    *,
    percent: int,
    message: str,
    step_text: str | None = None,
    stats_message: str | None = None,
) -> None:
    if on_progress is None:
        return
    on_progress(
        SyncProgressUpdate(
            percent=percent,
            message=message,
            step_text=step_text,
            stats_message=stats_message,
        )
    )


def _build_date_list(start_date: datetime, end_date: datetime) -> list[datetime]:
    date_list: list[datetime] = []
    current_date = start_date
    while current_date <= end_date:
        date_list.append(current_date)
        current_date += timedelta(days=1)
    return date_list


def _db_date(date_value: datetime) -> str:
    return date_value.strftime("%Y-%m-%d")


def _pop_client_error(client: Any) -> dict[str, Any] | None:
    pop_error = getattr(client, "pop_last_error", None)
    if callable(pop_error):
        try:
            return pop_error()
        except Exception:  # pragma: no cover - defensive path
            return None
    return None


def _should_retry_client_error(error: dict[str, Any] | None) -> bool:
    if not error:
        return False
    message = str(error.get("message") or "").lower()
    return any(marker in message for marker in _TRANSIENT_ERROR_MARKERS)


def _call_client_method(
    client: Any,
    method_name: str,
    *args: Any,
    warning_context: str,
    max_attempts: int = 3,
) -> tuple[Any, dict[str, Any] | None]:
    method = getattr(client, method_name)
    last_error: dict[str, Any] | None = None

    for attempt in range(1, max_attempts + 1):
        result = method(*args)
        last_error = _pop_client_error(client)
        if last_error and _should_retry_client_error(last_error) and attempt < max_attempts:
            logger.warning(
                "Повтор Garmin %s после transient ошибки (%s/%s): %s",
                warning_context,
                attempt,
                max_attempts,
                last_error.get("message"),
            )
            time.sleep(0.5 * attempt)
            continue
        return result, last_error

    return None, last_error


def _call_optional_client_method(
    client: Any,
    method_name: str,
    *args: Any,
    warning_context: str,
    max_attempts: int = 3,
) -> tuple[Any, dict[str, Any] | None]:
    method = getattr(client, method_name, None)
    if not callable(method):
        return None, None
    return _call_client_method(
        client,
        method_name,
        *args,
        warning_context=warning_context,
        max_attempts=max_attempts,
    )


_OPTIONAL_SIGNAL_LABELS: dict[str, str] = {
    "respiration": "respiration",
    "spo2": "SpO2",
    "skin_temperature": "skin temperature",
}


@dataclass
class _OptionalSignalTracker:
    """Отслеживает опциональные wellness-сигналы (respiration/SpO2/skin-temp)
    за один прогон sync, чтобы не ретраить и не варнить одну и ту же
    неподдерживаемую метрику на каждую дату."""

    unsupported: set[str] = field(default_factory=set)
    missing_day_counts: dict[str, int] = field(default_factory=dict)
    last_messages: dict[str, str] = field(default_factory=dict)

    def record_skip(self, signal_key: str) -> None:
        """Дата пропущена без сетевого вызова, т.к. сигнал уже помечен unsupported."""
        self.missing_day_counts[signal_key] = self.missing_day_counts.get(signal_key, 0) + 1

    def record_failure(self, signal_key: str, error: dict[str, Any] | None) -> None:
        if not error:
            return
        self.missing_day_counts[signal_key] = self.missing_day_counts.get(signal_key, 0) + 1
        message = error.get("message")
        if message:
            self.last_messages[signal_key] = message
        # Не-transient ошибка означает, что сигнал недоступен для этого
        # аккаунта/устройства, а не временный сбой сети — ретраить и дальше
        # опрашивать его до конца прогона бессмысленно.
        if not _should_retry_client_error(error):
            self.unsupported.add(signal_key)

    def summarize_warnings(self) -> list[str]:
        summaries = []
        for signal_key, count in self.missing_day_counts.items():
            label = _OPTIONAL_SIGNAL_LABELS.get(signal_key, signal_key)
            last_message = self.last_messages.get(signal_key)
            suffix = f": {last_message}" if last_message else ""
            summaries.append(f"⚠️ Garmin {label} недоступен за {count} дн.{suffix}")
        return summaries


def _fetch_optional_daily_signal(
    client: Any,
    method_name: str,
    date_value: datetime,
    *,
    signal_key: str,
    warning_context: str,
    tracker: _OptionalSignalTracker,
) -> Any:
    if signal_key in tracker.unsupported:
        tracker.record_skip(signal_key)
        return None
    data, error = _call_optional_client_method(
        client,
        method_name,
        date_value,
        warning_context=warning_context,
    )
    tracker.record_failure(signal_key, error)
    return data


def _append_warning(warnings: list[str], message: str) -> None:
    message = str(message or "").strip()
    if not message or message in warnings:
        return
    if len(warnings) >= 8:
        return
    warnings.append(message)


def _extend_warnings(warnings: list[str], new_warnings: list[str]) -> None:
    for message in new_warnings:
        _append_warning(warnings, message)


def _sync_activities(
    database: Any,
    activities: list[dict[str, Any]],
    *,
    warnings: list[str] | None = None,
    activity_intervals_client: Any | None = None,
) -> SyncCounts:
    """Persist Garmin activities through the common provider-link ingest (M1 D1).

    Each processed+TSS-resolved activity flows through
    ``normalize_provider_activity(..., "garmin") → ingest_provider_activity`` — the
    same funnel Intervals uses — instead of the legacy bulk ``sync_activities``.
    The returned counts stay 1:1 with the old contract: ``skipped`` = no
    ``activity_id`` (filtered before normalize, as before); ``new`` =
    ``canonical_created`` (the projection created the ``activities`` row);
    ``updated`` = the canonical already existed.

    Success-path behaviour is unchanged (gate M1-T3). Failure-path is
    DELIBERATELY changed (gate M1-T3b): the WHOLE per-activity pipeline (resolve_tss,
    pre-clean, normalize, ingest) is guarded, so any single activity's failure — a
    bad TSS input, a non-scalar field that trips clean_value, or an ingest rollback
    (which is atomic and leaves no orphan link, M0) — is folded into ``warnings``
    while the sync CONTINUES with the rest, instead of the old bulk write's
    all-or-nothing abort. A ``warnings`` list is appended to when provided (the
    Garmin sync passes ``result.warnings``); callers that only want the counts may
    omit it.
    """
    counts = _empty_activity_counts()
    if warnings is None:
        warnings = []
    retried_activity_ids = _retry_pending_garmin_activity_intervals(
        database,
        activity_intervals_client,
        warnings,
    )
    if not activities:
        return counts

    df = ActivityProcessor.process_activities(activities)
    if df.empty:
        return counts

    # #887 D7: batch base excludes the manual layer; per-activity proven
    # starts inside a manual window override it via _resolve_batch_activity_ftp.
    profile_snapshot = database.get_athlete_profile() or {}
    ftp_auto = resolve_auto_threshold(
        database, "ftp", profile=profile_snapshot
    )["value"]
    manual_history_getter = getattr(database, "get_manual_threshold_history", None)
    lthr_timelines = {
        sport: ManualThresholdTimeline(
            manual_history_getter("lthr", sport) if callable(manual_history_getter) else []
        )
        for sport in DISCIPLINES
    }
    swim_css = profile_snapshot.get("swim_threshold_pace_seconds_per_100m")
    for _, row in df.iterrows():
        # The ENTIRE per-activity pipeline — row.to_dict → resolve_tss → pre-clean →
        # normalize → ingest — runs under ONE try/except, so ANY per-activity failure
        # (a bad TSS input, a non-scalar field that trips clean_value, an ingest
        # rollback) becomes a warning and the sync CONTINUES with the next activity
        # instead of aborting the whole batch (gate M1-T3b). Only an empty
        # activity_id is a distinct SKIP (not a failure), matching legacy
        # sync_activities. activity_id is captured first so the warning can name it.
        activity_id = None
        try:
            activity_dict = row.to_dict()
            activity_id = database.clean_value(activity_dict.get("activity_id"))
            if not activity_id:  # matches legacy sync_activities' skip test
                counts["skipped"] += 1
                continue
            activity_ftp = _resolve_batch_activity_ftp(
                database, activity_dict, ftp_auto
            )
            activity_lthr = _resolve_batch_activity_lthr(
                database, activity_dict, profile_snapshot, timelines=lthr_timelines
            )
            activity_dict.update(
                ActivityProcessor.resolve_tss(
                    activity_dict,
                    ftp=activity_ftp,
                    lthr=activity_lthr,
                    swim_threshold_pace_seconds_per_100m=swim_css,
                )
            )
            # Normalize values to SQLite-native scalars BEFORE they enter the link
            # payload: the projection re-derives the canonical row from that JSON
            # snapshot, so a pandas Timestamp/NaT must be collapsed to the same
            # string/None the legacy `sync_activities` stored (via clean_value) — else
            # a date like "2026-07-10 00:00:00" would replace "2026-07-10" and break
            # date-keyed reads. clean_value is idempotent for these scalars.
            cleaned = {key: database.clean_value(value) for key, value in activity_dict.items()}
            candidate = normalize_provider_activity(cleaned, "garmin")
            outcome = ingest_provider_activity(
                database, candidate, primary_source=Settings.PRIMARY_ACTIVITY_SOURCE
            )
            if outcome["canonical_activity_id"] not in retried_activity_ids:
                _cache_garmin_activity_intervals(
                    database,
                    outcome["canonical_activity_id"],
                    candidate.provider_activity_id,
                    activity_intervals_client,
                    warnings,
                )
        except Exception as exc:  # per-activity failure → warn and continue (M1-T3b)
            _append_warning(
                warnings, f"⚠️ Активность {activity_id or '<без id>'} не сохранена: {exc}"
            )
            continue
        if outcome.get("canonical_created"):
            counts["new"] += 1
        else:
            counts["updated"] += 1

    return counts


def _retry_pending_garmin_activity_intervals(
    database: Any,
    client: Any | None,
    warnings: list[str],
) -> set[str]:
    """Повторить незавершённое обогащение, не привязываясь к окну активностей."""
    get_pending = getattr(database, "get_activity_interval_retries", None)
    if client is None or not callable(get_pending):
        return set()
    try:
        pending = get_pending()
    except Exception as exc:
        _append_warning(
            warnings,
            f"⚠️ Очередь повторной загрузки кругов Garmin недоступна: {exc}",
        )
        return set()
    attempted: set[str] = set()
    for item in pending or []:
        if not isinstance(item, Mapping):
            continue
        canonical_activity_id = str(
            item.get("canonical_activity_id") or ""
        ).strip()
        provider_activity_id = str(item.get("provider_activity_id") or "").strip()
        if not canonical_activity_id or not provider_activity_id:
            continue
        attempted.add(canonical_activity_id)
        _cache_garmin_activity_intervals(
            database,
            canonical_activity_id,
            provider_activity_id,
            client,
            warnings,
        )
    return attempted


def _mark_garmin_activity_intervals_retry(
    database: Any,
    canonical_activity_id: str,
    provider_activity_id: str,
    message: str,
) -> None:
    """Сохранить повторную попытку рядом с необязательным кэшем структуры."""
    get_cached = getattr(database, "get_activity_intervals", None)
    save_cached = getattr(database, "save_activity_intervals", None)
    if not callable(get_cached) or not callable(save_cached):
        return
    cached = get_cached(canonical_activity_id)
    payload = (
        dict(cached)
        if isinstance(cached, Mapping)
        else {
            "source": "garmin",
            "analyzed": None,
            "intervals": [],
            "groups": [],
        }
    )
    previous = payload.get("garmin_retry")
    try:
        attempts = (
            int(previous.get("attempts") or 0)
            if isinstance(previous, Mapping)
            else 0
        )
    except (TypeError, ValueError):
        attempts = 0
    payload["garmin_retry"] = {
        "provider_activity_id": str(provider_activity_id),
        "attempts": attempts + 1,
        "message": str(message or "пустой ответ Garmin")[:500],
    }
    save_cached(canonical_activity_id, payload)


def _cache_garmin_activity_intervals(
    database: Any,
    canonical_activity_id: str,
    provider_activity_id: str,
    client: Any | None,
    warnings: list[str],
) -> None:
    """Сохранить Garmin-круги как необязательное обогащение активности.

    Основная активность уже записана. Любой сбой этого шага остаётся предупреждением
    и никогда не откатывает успешную синхронизацию. Круги Garmin хранятся отдельно
    от определённых интервалов Intervals.icu, поэтому оба представления доступны в
    карточке. Уже сохранённые круги повторно не запрашиваются.
    """
    get_cached = getattr(database, "get_activity_intervals", None)
    save_cached = getattr(database, "save_activity_intervals", None)
    if client is None or not callable(get_cached) or not callable(save_cached):
        return
    fetch = getattr(client, "get_activity_splits", None)
    if not callable(fetch):
        return

    try:
        cached = get_cached(canonical_activity_id)
        if cached and (
            cached.get("garmin_laps")
            or (cached.get("source") == "garmin" and cached.get("intervals"))
        ):
            return
        payload = fetch(str(provider_activity_id))
        if payload is None:
            pop_error = getattr(client, "pop_last_error", None)
            error = pop_error() if callable(pop_error) else None
            message = (
                str(error.get("message"))
                if isinstance(error, Mapping) and error.get("message")
                else "пустой ответ Garmin"
            )
            _mark_garmin_activity_intervals_retry(
                database,
                canonical_activity_id,
                provider_activity_id,
                message,
            )
            _append_warning(
                warnings,
                f"⚠️ Структура активности {provider_activity_id} не загружена: "
                f"{message}",
            )
            return
        compact = normalize_garmin_splits_payload(payload)
        if compact["intervals"]:
            if cached and (
                cached.get("source") != "garmin"
                and (cached.get("intervals") or cached.get("groups"))
            ):
                combined = dict(cached)
                combined["garmin_laps"] = compact["intervals"]
                combined.pop("garmin_retry", None)
                save_cached(canonical_activity_id, combined)
            else:
                save_cached(canonical_activity_id, compact)
        elif cached and cached.get("garmin_retry"):
            completed = dict(cached)
            completed.pop("garmin_retry", None)
            save_cached(canonical_activity_id, completed)
        elif not cached:
            save_cached(canonical_activity_id, compact)
    except Exception as exc:
        try:
            _mark_garmin_activity_intervals_retry(
                database,
                canonical_activity_id,
                provider_activity_id,
                str(exc),
            )
        except Exception:
            # Пометка ретрая вспомогательная: её отказ не должен подменять основное
            # предупреждение ниже, но обязан оставаться видимым в debug-логе.
            logger.debug(
                "garmin activity intervals retry marker failed for %s",
                provider_activity_id,
                exc_info=True,
            )
        _append_warning(
            warnings,
            f"⚠️ Структура активности {provider_activity_id} не загружена: {exc}",
        )


def _peak_body_battery(battery_values: list[Any]) -> float | None:
    # bodyBatteryValuesArray is [timestamp_ms, value] pairs sorted ascending by
    # time. The peak (usually hit soon after waking) approximates how
    # recovered the day started. The *last* point is just whatever the
    # battery read at sync time, so re-syncing the same date later in the
    # day (once the full array is available) silently overwrites a fresh
    # morning reading with a drained evening one -- that was the bug.
    values = [point[1] for point in battery_values if point and point[1] is not None]
    return max(values) if values else None


def _collect_hrv_data(
    client: Any,
    date_list: list[datetime],
    on_progress: SyncProgressCallback | None,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    hrv_data: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    batch_size = 5
    total_batches = max(1, len(date_list) // batch_size + (1 if len(date_list) % batch_size else 0))

    for batch_index, start_index in enumerate(range(0, len(date_list), batch_size), start=1):
        batch_dates = date_list[start_index:start_index + batch_size]

        for date_value in batch_dates:
            date_str = _db_date(date_value)

            hrv_day_data, hrv_error = _call_client_method(
                client,
                "get_hrv_data",
                date_value,
                warning_context=f"HRV {date_str}",
            )
            if hrv_error:
                _append_warning(warnings, f"⚠️ Garmin HRV {date_str}: {hrv_error.get('message')}")
            rmssd_value = None

            logger.debug("DEBUG HRV: Получены данные HRV для %s: %s", date_str, type(hrv_day_data))
            if hrv_day_data:
                logger.debug("DEBUG HRV: Структура данных: %s", hrv_day_data)

            rmssd_observed_at = None
            if isinstance(hrv_day_data, dict):
                hrv_summary = (
                    hrv_day_data["hrvSummary"]
                    if isinstance(hrv_day_data.get("hrvSummary"), dict)
                    else None
                )
                if hrv_summary is not None:
                    rmssd_value = hrv_summary.get("rmssd") or hrv_summary.get("lastNightAvg")
                elif "daily_rmssd" in hrv_day_data:
                    rmssd_value = hrv_day_data["daily_rmssd"]
                elif "rmssd" in hrv_day_data:
                    rmssd_value = hrv_day_data["rmssd"]
                # Дата измерения из payload (issue #557): календарная дата
                # athlete-local берётся как есть, GMT-таймстамп переводится в
                # таймзону атлета. Мусор -> None (фактор unverified).
                from utils.observation_provenance import observation_local_date

                source_payload = hrv_summary or hrv_day_data
                observed_at_sources: tuple[
                    tuple[str, Literal["utc", "athlete_local"]], ...
                ] = (
                    ("calendarDate", "athlete_local"),
                    ("startTimestampGMT", "utc"),
                    ("startTimestampLocal", "athlete_local"),
                    ("timestamp", "utc"),
                    ("date", "athlete_local"),
                )
                for field_name, source in observed_at_sources:
                    resolved = observation_local_date(source_payload.get(field_name), source=source)
                    if resolved is not None:
                        rmssd_observed_at = resolved.isoformat()
                        break

            stress_score = None
            stress_data, stress_error = _call_client_method(
                client,
                "get_stress_data",
                date_value,
                warning_context=f"stress {date_str}",
            )
            if stress_error:
                _append_warning(warnings, f"⚠️ Garmin stress {date_str}: {stress_error.get('message')}")
            logger.debug("DEBUG STRESS SYNC: Получены данные стресса для %s: %s", date_str, type(stress_data))
            if stress_data:
                logger.debug("DEBUG STRESS SYNC: Структура данных стресса: %s", stress_data)

            if isinstance(stress_data, dict):
                stress_score = stress_data.get("avgStressLevel") or stress_data.get("overallStressLevel")
            elif isinstance(stress_data, (int, float)):
                stress_score = stress_data

            recovery_score = None
            body_battery_data, body_battery_error = _call_client_method(
                client,
                "get_body_battery_data",
                date_value,
                warning_context=f"body battery {date_str}",
            )
            if body_battery_error:
                _append_warning(warnings, f"⚠️ Garmin Body Battery {date_str}: {body_battery_error.get('message')}")
            if body_battery_data and isinstance(body_battery_data, list) and len(body_battery_data) > 0:
                entry = body_battery_data[0]
                if "bodyBatteryValuesArray" in entry and entry["bodyBatteryValuesArray"]:
                    recovery_score = _peak_body_battery(entry["bodyBatteryValuesArray"])

            if rmssd_value is not None or stress_score is not None or recovery_score is not None:
                hrv_data[date_str] = {
                    "rmssd": rmssd_value,
                    "stress_score": stress_score,
                    "recovery_score": recovery_score,
                    "rmssd_observed_at": rmssd_observed_at,
                }

        progress = 70 + batch_index / total_batches * 10
        _emit_progress(
            on_progress,
            percent=min(int(progress), 80),
            message="💓 Загрузка HRV и данных восстановления...",
            step_text="Шаг 3/5: Загрузка HRV...",
        )

    return hrv_data, warnings


def _collect_phase1_daily_data(
    client: Any,
    dates_to_process: list[datetime],
) -> tuple[dict[str, dict[str, Any]], dict[str, dict[str, Any]], list[str]]:
    sleep_data: dict[str, dict[str, Any]] = {}
    daily_health_data: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []
    optional_signals = _OptionalSignalTracker()

    for date_value in dates_to_process:
        date_str = _db_date(date_value)

        try:
            sleep_raw, sleep_error = _call_client_method(
                client,
                "get_sleep_data",
                date_value,
                warning_context=f"sleep {date_str}",
            )
            if sleep_error:
                _append_warning(warnings, f"⚠️ Garmin sleep {date_str}: {sleep_error.get('message')}")
            logger.debug("DEBUG SYNC: Получены данные сна для %s: %s", date_str, type(sleep_raw))

            if sleep_raw:
                processed_sleep = Phase1DataProcessor.process_sleep_data(sleep_raw)
                logger.debug("DEBUG SYNC: Обработанные данные сна для %s: %s", date_str, processed_sleep)

                if processed_sleep:
                    date_key = processed_sleep.get("sleep_date") or date_str
                    sleep_data[date_key] = processed_sleep
        except Exception as exc:
            logger.debug("DEBUG SYNC: Ошибка обработки данных сна для %s: %s", date_str, exc)
            _append_warning(warnings, f"⚠️ Обработка сна {date_str}: {exc}")

        try:
            daily_summary, daily_summary_error = _call_client_method(
                client,
                "get_daily_summary",
                date_value,
                warning_context=f"daily summary {date_str}",
            )
            if daily_summary_error:
                _append_warning(warnings, f"⚠️ Garmin daily summary {date_str}: {daily_summary_error.get('message')}")
            resting_hr, resting_hr_error = _call_client_method(
                client,
                "get_resting_heart_rate",
                date_value,
                warning_context=f"resting HR {date_str}",
            )
            if resting_hr_error:
                _append_warning(warnings, f"⚠️ Garmin resting HR {date_str}: {resting_hr_error.get('message')}")

            respiration_data = _fetch_optional_daily_signal(
                client,
                "get_respiration_data",
                date_value,
                signal_key="respiration",
                warning_context=f"respiration {date_str}",
                tracker=optional_signals,
            )
            spo2_data = _fetch_optional_daily_signal(
                client,
                "get_spo2_data",
                date_value,
                signal_key="spo2",
                warning_context=f"SpO2 {date_str}",
                tracker=optional_signals,
            )
            skin_temperature_data = _fetch_optional_daily_signal(
                client,
                "get_skin_temperature_data",
                date_value,
                signal_key="skin_temperature",
                warning_context=f"skin temperature {date_str}",
                tracker=optional_signals,
            )

            if any([daily_summary, resting_hr, respiration_data, spo2_data, skin_temperature_data]):
                processed_health = Phase1DataProcessor.process_daily_health_data(
                    daily_summary,
                    resting_hr,
                    respiration_data=respiration_data,
                    spo2_data=spo2_data,
                    skin_temperature_data=skin_temperature_data,
                )
                if processed_health:
                    daily_health_data[date_str] = processed_health
        except Exception as exc:
            _append_warning(warnings, f"⚠️ Обработка ежедневного здоровья {date_str}: {exc}")

    _extend_warnings(warnings, optional_signals.summarize_warnings())

    return sleep_data, daily_health_data, warnings


def _collect_training_status_data(client: Any) -> tuple[dict[str, dict[str, Any]], list[str]]:
    training_status_data: dict[str, dict[str, Any]] = {}
    warnings: list[str] = []

    try:
        training_status, training_status_error = _call_client_method(
            client,
            "get_training_status",
            warning_context="training status",
        )
        if training_status_error:
            _append_warning(warnings, f"⚠️ Garmin training status: {training_status_error.get('message')}")
        vo2_data, vo2_error = _call_client_method(
            client,
            "get_vo2_max",
            warning_context="VO2 max",
        )
        if vo2_error:
            _append_warning(warnings, f"⚠️ Garmin VO2 max: {vo2_error.get('message')}")
        readiness_data, readiness_error = _call_client_method(
            client,
            "get_training_readiness",
            warning_context="training readiness",
        )
        if readiness_error:
            _append_warning(warnings, f"⚠️ Garmin readiness: {readiness_error.get('message')}")

        if training_status or vo2_data or readiness_data:
            processed_status = Phase1DataProcessor.process_training_status_data(
                training_status,
                vo2_data,
                readiness_data,
            )
            if processed_status:
                # Композитная строка (training status, VO2, load balance) относится
                # ко дню синка, а не к дате readiness: устаревший readiness в том
                # же payload переписал бы чужой день и не создал бы строку за
                # сегодня (review P1). Дату измерения несёт отдельная колонка
                # `training_readiness_observed_at`, по ней фактор и гейтится.
                try:
                    from utils.athlete_time import athlete_local_date

                    row_key = athlete_local_date().isoformat()
                except ValueError:
                    row_key = datetime.now().strftime("%Y-%m-%d")
                training_status_data[row_key] = processed_status
    except Exception as exc:
        _append_warning(warnings, f"⚠️ Обработка training status: {exc}")

    return training_status_data, warnings


def _build_sync_details(
    sleep_data: dict[str, dict[str, Any]],
    daily_health_data: dict[str, dict[str, Any]],
    training_status_data: dict[str, dict[str, Any]],
) -> list[str]:
    details: list[str] = []

    if len(sleep_data) == 0:
        details.append("😴 Данные сна: не найдены (возможно, недоступны в Garmin Connect)")
    if len(daily_health_data) == 0:
        details.append("🏃 Данные здоровья: не найдены")
    if len(training_status_data) == 0:
        details.append("🎯 Статус тренированности: не найден (возможно, требуется Premium подписка Garmin)")

    return details


def _build_success_messages(result: GarminSyncResult) -> list[str]:
    success_messages: list[str] = []

    if result.activity_result["new"] > 0:
        success_messages.append(f"🆕 {result.activity_result['new']} новых активностей")
    if result.activity_result["updated"] > 0:
        success_messages.append(f"🔄 {result.activity_result['updated']} активностей обновлено")
    if result.activity_result["skipped"] > 0:
        success_messages.append(f"⏭️ {result.activity_result['skipped']} активностей пропущено")

    if result.hrv_result["new"] > 0:
        success_messages.append(f"💓 {result.hrv_result['new']} новых HRV записей")
    if result.hrv_result["updated"] > 0:
        success_messages.append(f"💓 {result.hrv_result['updated']} HRV записей обновлено")

    if result.sleep_result["new"] > 0:
        success_messages.append(f"😴 {result.sleep_result['new']} новых записей сна")
    if result.sleep_result["updated"] > 0:
        success_messages.append(f"😴 {result.sleep_result['updated']} записей сна обновлено")

    if result.health_result["new"] > 0:
        success_messages.append(f"🏃 {result.health_result['new']} новых записей здоровья")
    if result.health_result["updated"] > 0:
        success_messages.append(f"🏃 {result.health_result['updated']} записей здоровья обновлено")

    if result.training_status_result["new"] > 0 or result.training_status_result["updated"] > 0:
        success_messages.append("🎯 Статус тренированности обновлён")

    return success_messages


__all__ = [
    "DEFAULT_SYNC_DAYS",
    "GarminSyncResult",
    "SyncProgressUpdate",
    "SyncWindow",
    "build_sync_status_payload",
    "resolve_sync_window",
    "sync_garmin_data",
]
