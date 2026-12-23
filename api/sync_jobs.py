"""In-process sync job lifecycle for the FastAPI web API.

Source-aware (slice-spec §5, gate M1-T7): the manager runs ONE sync job at a time
(single-flight across ALL providers — SQLite has a single writer), regardless of
``source``. A second ``start_or_get`` while a job runs returns a snapshot of the
RUNNING job with ``reused=True`` and does NOT start a second job and does NOT
change the running job's ``source``. ``source`` ('garmin' | 'intervals') is carried
through the snapshot and result so the UI and diagnostics know which provider
synced; an idle snapshot carries ``source=None`` (no provider has synced yet).
"""
from __future__ import annotations

from datetime import datetime
from threading import Lock, Thread
import uuid
from typing import Any, Callable, Protocol

from api import today_sync_policy
from api.operational_state import build_operational_state, latest_iso_from_database
from models.coach_decisions import NO_REVISIT_REQUIRED
from services.agent_log import (
    PROVIDER_AVAILABLE,
    SYNC_RETRY_REQUIRED,
    record_agent_decision,
    scope_for_sync_days,
)
from services.sync_contracts import SyncProgressUpdate
from services.snapshot_runtime import backup_operation, attach_sync_backup


class SyncRunner(Protocol):
    """Provider runner receiving the stable full identity of one sync job."""

    def __call__(
        self,
        on_progress: Callable[[SyncProgressUpdate], None],
        *,
        capture_run_id: str,
    ) -> dict[str, Any]: ...


class SyncJobManager:
    """Small process-local sync job manager.

    This intentionally avoids external queues because the current product runs
    as a local single-user FastAPI process. The lock protects shared snapshots
    while a background thread performs the slow provider sync. The manager is
    provider-agnostic: ``source`` labels which provider a job targets and is
    surfaced additively (a running job of one source blocks a start of another —
    single-flight across all providers).
    """

    def __init__(self) -> None:
        self._lock = Lock()
        self._job: dict[str, Any] = self._idle_snapshot()

    def start_or_get(
        self,
        *,
        days: int | None,
        run_sync: SyncRunner,
        db: Any | None = None,
        demo: bool = False,
        source: str = "garmin",
        auto_today: bool = False,
        configured: bool = True,
    ) -> dict[str, Any]:
        if auto_today and days is not None:
            raise ValueError("Today auto sync is incremental only")
        with self._lock:
            policy = None
            if auto_today:
                policy = today_sync_policy.evaluate(db, source, configured=configured, demo=demo)
                if policy["decision"] not in {"due", "recent", "cooldown", "backoff"}:
                    return self._today_snapshot_locked(policy, db=db, demo=demo)
            if self._job.get("sync_state") == "running":
                # Single-flight across ALL providers: a second request (any source)
                # returns the RUNNING job's snapshot with reused=True — it does NOT
                # start a second job and does NOT change the running job's source.
                if policy is not None:
                    return self._today_snapshot_locked(policy, db=db, demo=demo)
                return self._public_snapshot_locked(db=db, demo=demo, reused=True)
            if policy is not None and policy["decision"] != "due":
                return self._today_snapshot_locked(policy, db=db, demo=demo)

            started_at = today_sync_policy.utc_now()
            receipt_started = False
            if db is not None and not demo:
                try:
                    today_sync_policy.record_started(db, source, started_at, repair=not auto_today)
                    receipt_started = True
                except Exception:
                    if policy is not None:
                        return self._today_snapshot_locked({**policy, "decision": "unavailable"}, db=db, demo=demo)

            job_id = str(uuid.uuid4())[:8]
            capture_run_id = str(uuid.uuid4())
            self._job = {
                "job_id": job_id,
                "sync_state": "running",
                "status": "running",
                "started_at": _now_iso(),
                "finished_at": None,
                "days": days,
                "source": source,
                "progress": {
                    "percent": 0,
                    "message": _source_message(source, "запущена"),
                    "step_text": None,
                    "stats_message": None,
                },
                "result": None,
                "error": None,
            }

            thread = Thread(
                target=self._run_job,
                args=(job_id, capture_run_id, run_sync, source, days, db, started_at if receipt_started else None),
                name=f"sync-{source}-{job_id}",
                daemon=True,
            )
            try:
                thread.start()
            except Exception:
                self._job = self._idle_snapshot()
                if policy is not None:
                    return self._today_snapshot_locked({**policy, "decision": "unavailable"}, db=db, demo=demo)
                raise
            if policy is not None:
                return {**self._public_snapshot_locked(db=db, demo=demo, reused=False),
                        "today_sync": {**policy, "decision": "running"}}
            return self._public_snapshot_locked(db=db, demo=demo, reused=False)

    def today_status(self, *, db: Any, source: str, configured: bool, demo: bool = False) -> dict[str, Any]:
        with self._lock:
            policy = today_sync_policy.evaluate(db, source, configured=configured, demo=demo)
            return self._today_snapshot_locked(policy, db=db, demo=demo)

    def set_today_enabled(self, *, db: Any, enabled: bool, source: str, configured: bool, demo: bool = False) -> dict[str, Any]:
        with self._lock:
            if not today_sync_policy.policy_disabled(db, demo=demo):
                db.set_user_setting(today_sync_policy.PREFERENCE_KEY, "1" if enabled else "0")
            policy = today_sync_policy.evaluate(db, source, configured=configured, demo=demo)
            return self._today_snapshot_locked(policy, db=db, demo=demo)

    def _today_snapshot_locked(self, policy: dict[str, Any], *, db: Any, demo: bool) -> dict[str, Any]:
        if policy["decision"] in {"due", "recent", "cooldown", "backoff", "manual_required"} and self._job.get("sync_state") == "running":
            return {**self._public_snapshot_locked(db=db, demo=demo, reused=True),
                    "today_sync": {**policy, "decision": "running"}}
        return {**self._idle_snapshot(), "today_sync": policy}

    def status(self, db: Any | None = None, demo: bool = False) -> dict[str, Any]:
        with self._lock:
            return self._public_snapshot_locked(db=db, demo=demo)

    def reset_for_tests(self) -> None:
        with self._lock:
            self._job = self._idle_snapshot()

    def _run_job(
        self,
        job_id: str,
        capture_run_id: str,
        run_sync: SyncRunner,
        source: str,
        days: int | None,
        db: Any | None,
        receipt_started_at: datetime | None,
    ) -> None:
        def on_progress(update: SyncProgressUpdate) -> None:
            with self._lock:
                if self._job.get("job_id") != job_id:
                    return
                self._job["progress"] = {
                    "percent": int(update.percent),
                    "message": update.message,
                    "step_text": update.step_text,
                    "stats_message": update.stats_message,
                }

        result = None
        error = None
        with backup_operation(db, "provider_sync", changed=True) as operation:
            try:
                result = run_sync(on_progress, capture_run_id=capture_run_id)
                capture = result.get("recovery_capture")
                if isinstance(capture, dict):
                    result["recovery_capture"] = {**capture, "job_id": job_id}
                sync_state = str(result.get("sync_state") or "succeeded")
            except Exception as exc:
                sync_state = "failed"
                error = {"message": str(exc)}
            self._record_provider_sync_decision(
                db=db, job_id=job_id, source=source, days=days, sync_state=sync_state,
            )
        # Terminal publication follows the snapshot, including the audit above.
        if result is not None:
            result = attach_sync_backup(result, operation.status)
            sync_state = str(result.get("sync_state") or sync_state)
        with self._lock:
            if self._job.get("job_id") != job_id:
                return
            if receipt_started_at is not None:
                try:
                    today_sync_policy.record_finished(db, source, receipt_started_at,
                                                     today_sync_policy.utc_now(), sync_state)
                except Exception:
                    # Persisted running receipt still throttles the next automatic attempt.
                    pass
            self._job.update({
                "sync_state": sync_state, "status": sync_state,
                "finished_at": _now_iso(), "result": result, "error": error,
                "backup": operation.status,
                "warning_codes": ["backup_failed"] if operation.status and operation.status["state"] == "degraded" else [],
                "progress": {
                    "percent": 100,
                    "message": (result or {}).get("title") or _source_message(source, "завершилась ошибкой" if error else "завершена"),
                    "step_text": None,
                    "stats_message": error["message"] if error else (result or {}).get("summary"),
                },
            })

    @staticmethod
    def _record_provider_sync_decision(
        *,
        db: Any | None,
        job_id: str,
        source: str,
        days: int | None,
        sync_state: str,
    ) -> None:
        """Record one terminal sync event without changing the sync result."""
        if db is None:
            return
        try:
            incomplete = sync_state in {"failed", "partial"}
            revisit_reason = (
                SYNC_RETRY_REQUIRED
                if sync_state == "partial"
                else PROVIDER_AVAILABLE
                if sync_state == "failed"
                else NO_REVISIT_REQUIRED
            )
            record_agent_decision(
                db,
                decision_type="Monitor",
                reason=f"Синхронизация {source}: {sync_state}.",
                decision_event_id=f"provider_sync:{source}:{job_id}",
                trigger="provider_sync",
                trigger_source=f"sync_job:{source}:{job_id}",
                scope=scope_for_sync_days(days),
                outcome="failed" if incomplete else "applied",
                revisit_reason=revisit_reason,
            )
        except Exception:
            # Sync success/failure is authoritative; an audit write outage must
            # not rewrite a completed provider result into a different state.
            return

    def _public_snapshot(self, db: Any | None = None, demo: bool = False, reused: bool = False) -> dict[str, Any]:
        with self._lock:
            return self._public_snapshot_locked(db=db, demo=demo, reused=reused)

    def _public_snapshot_locked(
        self,
        db: Any | None = None,
        demo: bool = False,
        reused: bool = False,
    ) -> dict[str, Any]:
        snapshot = dict(self._job)
        latest_data_at = latest_iso_from_database(db) if db is not None else None
        has_data = latest_data_at is not None
        sync_state = str(snapshot.get("sync_state") or "idle")
        error = snapshot.get("error")
        snapshot["reused"] = reused
        snapshot["latest_data_at"] = latest_data_at
        snapshot["operational_state"] = build_operational_state(
            db,
            demo=demo,
            has_data=has_data,
            latest_data_at=latest_data_at,
            sync_state=sync_state,
            error=error,
        )
        return snapshot

    @staticmethod
    def _idle_snapshot() -> dict[str, Any]:
        return {
            "job_id": None,
            "sync_state": "idle",
            "status": "idle",
            "started_at": None,
            "finished_at": None,
            "days": None,
            "source": None,  # no provider has synced yet (review P3: idle = None)
            "progress": None,
            "result": None,
            "error": None,
        }


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


# Provider label for generic progress/failure messages. Neither message is
# Garmin-specific anymore (review P6): the job manager is source-aware, so the
# thread name, the start message and the failure message all carry the actual
# provider. The label is pinned for both sources so the wording is stable.
_SOURCE_LABELS = {
    "garmin": "Garmin",
    "intervals": "Intervals.icu",
}


def _source_message(source: str, tail: str) -> str:
    """Generic sync message: ``"Синхронизация {label} {tail}"``. An unknown source
    falls back to a neutral word so the message is never empty."""
    label = _SOURCE_LABELS.get(source, "синхронизации")
    return f"Синхронизация {label} {tail}"


sync_job_manager = SyncJobManager()
