"""Local admission policy and durable source-check receipts for Today (#944).

A successful check is not a measurement: no freshness/readiness evidence is
fabricated here. Callers serialize admission and receipt updates with the
existing single-worker job manager's lock.
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
from typing import Any

from config.settings import Settings
from services.sync_cursor import bounded_cursor_date
from services.demo_mode import DATASET_ORIGIN_KEY, DATASET_ORIGIN_DEMO
from utils.athlete_time import athlete_local_date, athlete_zone

SUCCESS_COOLDOWN = timedelta(minutes=30)
FAILURE_COOLDOWN = timedelta(hours=2)
MAX_CURSOR_AGE_DAYS = 7
PREFERENCE_KEY = "today_auto_sync_enabled"
RECEIPT_PREFIX = "today_sync_receipt_v1:"
_DOMAINS = {"garmin": ("activities",), "intervals": ("activities", "wellness")}


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _timestamp(value: str | None) -> datetime | None:
    if value is None:
        return None
    result = datetime.fromisoformat(value)
    if result.tzinfo is None:
        raise ValueError("missing timestamp zone")
    return result.astimezone(timezone.utc)


def _receipt(db: Any, source: str) -> dict[str, Any]:
    value = db.get_user_setting(RECEIPT_PREFIX + source)
    if value is None:
        return {}
    result = json.loads(value)
    if not isinstance(result, dict) or result.get("state") not in {"running", "succeeded", "failed", "partial"}:
        raise ValueError("invalid sync receipt")
    started = _timestamp(result.get("started_at"))
    finished = _timestamp(result.get("finished_at"))
    success = _timestamp(result.get("last_success_at"))
    state = result["state"]
    if not started or (state == "running" and finished is not None) or (
        state != "running" and (not finished or finished < started)
    ):
        raise ValueError("invalid sync receipt chronology")
    if (state == "succeeded" and success != finished) or (
        state != "succeeded" and success and success > started
    ):
        raise ValueError("invalid sync receipt success")
    return result


def record_started(db: Any, source: str, now: datetime, *, repair: bool = False) -> None:
    try:
        previous = _receipt(db, source)
    except (ValueError, TypeError):
        if not repair:
            raise
        previous = {}
    success = _timestamp(previous.get("last_success_at"))
    if repair and success and success > now:
        previous = {}
    db.set_user_setting(RECEIPT_PREFIX + source, json.dumps({
        "state": "running", "started_at": now.isoformat(), "finished_at": None,
        "last_success_at": previous.get("last_success_at"),
    }))


def record_finished(db: Any, source: str, started_at: datetime, now: datetime, state: str) -> None:
    previous = _receipt(db, source)
    # Do not recreate a removed/reset receipt, or overwrite a later attempt.
    if previous.get("started_at") != started_at.isoformat() or previous.get("state") != "running":
        return
    state = state if state in {"succeeded", "failed", "partial"} else "failed"
    previous.update(state=state, finished_at=now.isoformat())
    if state == "succeeded":
        previous["last_success_at"] = now.isoformat()
    db.set_user_setting(RECEIPT_PREFIX + source, json.dumps(previous))


def policy_disabled(db: Any, *, demo: bool) -> bool:
    return demo or Settings.ACCEPTANCE_MODE or db.get_user_setting(DATASET_ORIGIN_KEY) == DATASET_ORIGIN_DEMO


def evaluate(db: Any, source: str, *, configured: bool, demo: bool = False, now: datetime | None = None) -> dict[str, Any]:
    """Return a credential-free, local-only decision; unknown state fails closed."""
    now = now or utc_now()
    result = {"decision": "unavailable", "enabled": False, "source": source,
              "last_success_at": None, "retry_at": None}
    try:
        if policy_disabled(db, demo=demo):
            return {**result, "decision": "disabled"}
        zone = athlete_zone()
        pref = db.get_user_setting(PREFERENCE_KEY, "1")
        if pref not in {"0", "1"}:
            return result
        result["enabled"] = pref == "1"
        if source not in _DOMAINS or not configured:
            return {**result, "decision": "unconfigured"}
        receipt = _receipt(db, source)
        last_success = _timestamp(receipt.get("last_success_at"))
        last_start = _timestamp(receipt.get("started_at"))
        last_finish = _timestamp(receipt.get("finished_at"))
        if any(value and value > now for value in (last_success, last_start, last_finish)):
            return result
        if last_success:
            result["last_success_at"] = last_success.astimezone(zone).isoformat(timespec="seconds")
        if not result["enabled"]:
            return {**result, "decision": "disabled"}
        # The current provider runners anchor their windows in server local time.
        # Check that boundary, separately from the athlete's calendar-day freshness.
        provider_day = now.astimezone().date()
        try:
            cursors = [bounded_cursor_date(db.get_sync_cursor(source, domain), day=provider_day, max_age_days=MAX_CURSOR_AGE_DAYS)
                       for domain in _DOMAINS[source]]
        except (ValueError, TypeError):
            return {**result, "decision": "manual_required"}
        if last_start:
            successful = receipt["state"] == "succeeded"
            anchor = last_finish or last_start
            retry_at = anchor + (SUCCESS_COOLDOWN if successful else FAILURE_COOLDOWN)
            if now < retry_at:
                current_day = athlete_local_date(now)
                checked_today = last_success and athlete_local_date(last_success) == current_day
                covered_today = all(cursor >= current_day for cursor in cursors)
                decision = "recent" if successful and checked_today and covered_today else (
                    "cooldown" if successful else "backoff"
                )
                return {**result, "decision": decision, "retry_at": retry_at.astimezone(zone).isoformat(timespec="seconds")}
        return {**result, "decision": "due"}
    except Exception:
        # Local metadata read failure must not cause another provider request.
        return result
