"""Threshold responses and manual FTP commands for the selected database."""

from __future__ import annotations

from contextlib import closing
import sqlite3
from typing import Any, Literal
from uuid import uuid4

from data.data_processor import resolve_threshold_contexts
from data.database import Database
from data.threshold_override_store import ThresholdOverrideStore
from models.coach_decisions import NO_REVISIT_REQUIRED
from services.agent_log import record_agent_decision
from services.snapshot_runtime import backup_boundary


def read_thresholds(
    db: Database,
    conn: sqlite3.Connection,
) -> tuple[dict[str, Any] | None, dict[str, Any], dict[str, Any]]:
    """Read the raw profile, drift inputs and API payload from one snapshot."""
    profile = db._get_athlete_profile(conn)
    manual = db._get_manual_threshold_state(conn, "ftp", "bike")
    ftp = resolve_threshold_contexts(db, "ftp", profile=profile, manual_state=manual)
    auto = resolve_threshold_contexts(db, "ftp", profile=profile, manual_state=None)
    lthr = resolve_threshold_contexts(db, "lthr", profile=profile, manual_state=None)

    def pair(context):
        return {
            key: {"value": context[f"{key}_value"], "source": context[f"{key}_source"]}
            for key in ("tss", "planning")
        }

    return (
        profile,
        ftp,
        {
            "ftp": {
                "manual_value": ftp["manual_value"],
                "manual_at": ftp["manual_at"],
                "profile_value": ftp["profile_value"],
                "profile_synced_at": (profile or {}).get("synced_at"),
                **pair(ftp),
                "after_reset": pair(auto),
            },
            # Actual load still uses the scalar. There is no single planning
            # LTHR across sports. The profile supplies the per-sport evidence.
            "lthr": {
                "tss": {"value": lthr["tss_value"], "source": lthr["tss_source"]},
                "planning": {"value": None, "source": None},
            },
        },
    )


def _audit(
    db: Database,
    action: str,
    outcome: str,
    *,
    transaction: sqlite3.Connection | None = None,
) -> None:
    # Never accept a threshold, request body or validation error as audit input.
    token = str(uuid4())
    reason = (
        "Установка FTP для велосипеда"
        if action == "set"
        else "Сброс FTP для велосипеда"
    )
    record_agent_decision(
        db,
        decision_type="Monitor",
        reason=reason,
        decision_event_id=f"settings_change:{token}",
        trigger="settings_change",
        trigger_source=f"settings:thresholds:ftp:bike:{action}:{token}",
        scope="plan",
        outcome=outcome,
        revisit_reason=NO_REVISIT_REQUIRED,
        transaction=transaction,
    )


def reject_ftp(db: Database, action: Literal["set", "reset"]) -> None:
    _audit(db, action, "rejected")


@backup_boundary("user_command")
def change_ftp(db: Database, *, value: int | None) -> dict[str, Any]:
    """Only the explicit reset route passes None. Commit before backup runs."""
    with closing(db._connect()) as conn, conn:
        conn.execute("BEGIN IMMEDIATE")
        journal = ThresholdOverrideStore(conn)
        if value is None:
            action = "reset"
            changed = journal.record_reset("ftp", "bike")
        else:
            action = "set"
            changed = journal.record_set("ftp", "bike", value)
        _, _, thresholds = read_thresholds(db, conn)
        _audit(db, action, "applied" if changed else "no_change", transaction=conn)
        return thresholds["ftp"]
