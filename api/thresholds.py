"""Threshold responses and manual FTP and LTHR commands for the selected database."""

from __future__ import annotations

from contextlib import closing
import sqlite3
from typing import Any, Literal
from uuid import uuid4

from data.data_processor import resolve_legacy_lthr, resolve_threshold_contexts
from data.database import Database
from data.threshold_override_store import DISCIPLINES, ThresholdOverrideStore
from models.coach_decisions import NO_REVISIT_REQUIRED
from services.agent_log import record_agent_decision
from services.snapshot_runtime import backup_boundary


def _contexts(resolved: dict[str, Any]) -> dict[str, Any]:
    return {
        name: {"value": resolved[f"{name}_value"], "source": resolved[f"{name}_source"]}
        for name in ("tss", "planning")
    }


def _read_threshold(
    db: Database,
    conn: sqlite3.Connection,
    profile: dict[str, Any] | None,
    field: Literal["ftp", "lthr"],
    sport: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Read one key and preview reset against the same imported snapshot."""
    manual = db._get_manual_threshold_state(conn, field, sport)
    resolved = resolve_threshold_contexts(
        db, field, sport, profile=profile, manual_state=manual
    )
    auto = resolved if manual is None else resolve_threshold_contexts(
        db, field, sport, profile=profile, manual_state=None
    )
    result = {
        "manual_value": resolved["manual_value"],
        "manual_at": resolved["manual_at"],
        "profile_value": resolved["profile_value"],
        "profile_synced_at": (profile or {}).get("synced_at"),
        **_contexts(resolved),
        "after_reset": _contexts(auto),
    }
    if field == "lthr":
        result.update(
            profile_status=resolved["profile_status"],
            planning_usage="run_fallback" if sport == "run" else "not_used",
        )
    return resolved, result


def read_thresholds(
    db: Database,
    conn: sqlite3.Connection,
) -> tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any]]:
    """Read the raw profile, drift inputs and API payload from one snapshot."""
    profile = db._get_athlete_profile(conn)
    ftp, ftp_payload = _read_threshold(db, conn, profile, "ftp", "bike")
    return (
        profile,
        ftp,
        {
            "ftp": ftp_payload,
            # Compatibility for clients which cannot distinguish disciplines.
            "lthr": {
                "tss": resolve_legacy_lthr(profile),
                "planning": {"value": None, "source": None},
            },
            "lthr_by_sport": {
                sport: _read_threshold(db, conn, profile, "lthr", sport)[1]
                for sport in DISCIPLINES
            },
        },
    )


ThresholdAction = Literal["set", "reset", "estimate"]


def _audit(
    db: Database,
    field: Literal["ftp", "lthr"],
    sport: str,
    action: ThresholdAction,
    outcome: str,
    *,
    transaction: sqlite3.Connection | None = None,
) -> None:
    # Never include the request body, raw path parameter or validation errors.
    token = str(uuid4())
    sport = sport if sport in DISCIPLINES else "unknown"
    names = {"bike": "велосипеда", "run": "бега", "swim": "плавания", "unknown": "неизвестной дисциплины"}
    command = {"set": "Установка", "reset": "Сброс", "estimate": "Принятие оценки"}[action]
    label = "FTP" if field == "ftp" else "порога ЧСС"
    record_agent_decision(
        db,
        decision_type="Monitor",
        reason=f"{command} {label} для {names[sport]}",
        decision_event_id=f"settings_change:{token}",
        trigger="settings_change",
        trigger_source=f"settings:thresholds:{field}:{sport}:{action}:{token}",
        scope="plan",
        outcome=outcome,
        revisit_reason=NO_REVISIT_REQUIRED,
        transaction=transaction,
    )


def reject_threshold(
    db: Database,
    field: Literal["ftp", "lthr"],
    sport: str,
    action: ThresholdAction,
    *,
    transaction: sqlite3.Connection | None = None,
) -> None:
    _audit(db, field, sport, action, "rejected", transaction=transaction)


def change_threshold_in_transaction(
    db: Database,
    conn: sqlite3.Connection,
    field: Literal["ftp", "lthr"],
    sport: str,
    *,
    value: int | None,
    from_estimate: bool = False,
) -> dict[str, Any]:
    """Append and audit a decision under the caller's write lock."""
    journal = ThresholdOverrideStore(conn)
    action: ThresholdAction
    if value is None:
        action = "reset"
        changed = journal.record_reset(field, sport)
    else:
        action = "estimate" if from_estimate else "set"
        changed = journal.record_set(field, sport, value)
    _, result = _read_threshold(db, conn, db._get_athlete_profile(conn), field, sport)
    _audit(db, field, sport, action, "applied" if changed else "no_change", transaction=conn)
    return result


@backup_boundary("user_command")
def change_threshold(
    db: Database, field: Literal["ftp", "lthr"], sport: str, *, value: int | None
) -> dict[str, Any]:
    """Only explicit reset routes pass None. Commit before backup runs."""
    with closing(db._connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        return change_threshold_in_transaction(db, conn, field, sport, value=value)
