"""SQLite persistence for the manual threshold journal (#887, M1).

Append-only set/reset events for athlete-set FTP (and, reserved for the
post-#735 release, per-discipline LTHR). The journal lives apart from the
imported ``athlete_profile`` snapshot so a manual FTP edit never rewrites the
provenance of the other profile fields. Current state is derived from the
last event per ``(field, discipline)`` key ordered by ``(effective_at, id)``;
reset is an event too, never a delete (ADR-0006 pattern).
"""
from __future__ import annotations

import math
import sqlite3
from datetime import datetime
from typing import Any, Optional

# field -> (unit, disciplines). LTHR keys are reserved by the schema; the
# release-1 resolver ignores manual LTHR events (legacy scalar behavior).
FIELD_UNITS = {"ftp": "W", "lthr": "bpm"}
DISCIPLINES = ("bike", "run", "swim")


def create_manual_threshold_events_table(conn: sqlite3.Connection) -> None:
    """Create the append-only manual_threshold_events table if absent."""
    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS manual_threshold_events (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            field TEXT NOT NULL,
            discipline TEXT NOT NULL,
            action TEXT NOT NULL,
            value REAL,
            unit TEXT NOT NULL,
            effective_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
        '''
    )


def _validate_key(field: str, discipline: str) -> str:
    if field not in FIELD_UNITS:
        raise ValueError(f"unknown threshold field: {field!r}")
    if field == "ftp" and discipline != "bike":
        raise ValueError(f"ftp is bike-only, got discipline {discipline!r}")
    if discipline not in DISCIPLINES:
        raise ValueError(f"unknown discipline: {discipline!r}")
    return FIELD_UNITS[field]


def _validate_value(value: Any) -> float:
    if isinstance(value, bool):
        raise ValueError("threshold value must be a number")
    try:
        number = float(value)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"threshold value is not numeric: {value!r}") from exc
    if not math.isfinite(number) or number <= 0:
        raise ValueError(f"threshold value must be finite and positive: {value!r}")
    return number


class ThresholdOverrideStore:
    """Append/read access to manual_threshold_events on one connection."""

    def __init__(self, conn: sqlite3.Connection):
        self._conn = conn

    # -- reads ---------------------------------------------------------------

    def _rows(self, field: str, discipline: str) -> list[dict[str, Any]]:
        cursor = self._conn.cursor()
        cursor.execute(
            """
            SELECT id, field, discipline, action, value, unit, effective_at
            FROM manual_threshold_events
            WHERE field = ? AND discipline = ?
            ORDER BY effective_at ASC, id ASC
            """,
            (field, discipline),
        )
        return [
            {
                "id": row[0],
                "field": row[1],
                "discipline": row[2],
                "action": row[3],
                "value": row[4],
                "unit": row[5],
                "effective_at": row[6],
            }
            for row in cursor.fetchall()
        ]

    def current(self, field: str, discipline: str) -> Optional[dict[str, Any]]:
        rows = self._rows(field, discipline)
        return rows[-1] if rows else None

    def current_manual_value(self, field: str, discipline: str) -> Optional[float]:
        event = self.current(field, discipline)
        if event is None or event["action"] != "set":
            return None
        return float(event["value"])

    def manual_value_at(
        self, field: str, discipline: str, instant: Any
    ) -> Optional[float]:
        """Manual value in force at aware UTC ``instant`` (None if inactive).

        Event times are naive SQLite UTC stamps; both sides go through the
        shared ``parse_utc_instant`` so offsets never silently shift state.
        """
        from data.data_processor import parse_utc_instant

        at = instant if isinstance(instant, datetime) else parse_utc_instant(instant)
        if at is None:
            return None
        active: Optional[float] = None
        for event in self._rows(field, discipline):
            effective = parse_utc_instant(event["effective_at"])
            if effective is None or effective > at:
                continue
            active = (
                float(event["value"]) if event["action"] == "set" else None
            )
        return active

    def history(self, field: str, discipline: str) -> list[dict[str, Any]]:
        return self._rows(field, discipline)

    # -- writes (compare-and-append in one transaction, D11) ------------------

    def _transact(self, work) -> Any:
        began = False
        if not self._conn.in_transaction:
            self._conn.execute("BEGIN IMMEDIATE")
            began = True
        try:
            result = work()
            if began:
                self._conn.commit()
            return result
        except Exception:
            if began:
                self._conn.rollback()
            raise

    def record_set(self, field: str, discipline: str, value: Any) -> bool:
        """Append a set event unless the active manual value already equals it.

        Comparison is against the active *manual* value only: pinning the
        imported number is a real set (it gains manual priority afterwards).
        Returns True when a row was inserted.
        """
        unit = _validate_key(field, discipline)
        number = _validate_value(value)

        def work() -> bool:
            if self.current_manual_value(field, discipline) == number:
                return False
            self._conn.execute(
                "INSERT INTO manual_threshold_events "
                "(field, discipline, action, value, unit) VALUES (?, ?, 'set', ?, ?)",
                (field, discipline, number, unit),
            )
            return True

        return self._transact(work)

    def record_reset(self, field: str, discipline: str) -> bool:
        """Append a reset event unless no manual value is active."""
        _validate_key(field, discipline)

        def work() -> bool:
            if self.current_manual_value(field, discipline) is None:
                return False
            self._conn.execute(
                "INSERT INTO manual_threshold_events "
                "(field, discipline, action, value, unit) "
                "VALUES (?, ?, 'reset', NULL, ?)",
                (field, discipline, FIELD_UNITS[field]),
            )
            return True

        return self._transact(work)
