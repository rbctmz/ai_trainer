"""SQLite persistence for the manual threshold journal (#887, M1).

Append-only set/reset events for athlete-set FTP and per-discipline LTHR.
The journal lives apart from the
imported ``athlete_profile`` snapshot so a manual FTP edit never rewrites the
provenance of the other profile fields. Current state is derived from the
last event per ``(field, discipline)`` key ordered by ``(effective_at, id)``;
reset is an event too, never a delete (ADR-0006 pattern).
"""
from __future__ import annotations

from bisect import bisect_right
import sqlite3
from typing import Any, Optional

FIELD_UNITS = {"ftp": "W", "lthr": "bpm"}
DISCIPLINES = ("bike", "run", "swim")
# Manual input ranges are strict schema-level guards (D10): a tiny positive
# float would overflow the TSS division on the next database open, so the
# journal must refuse anything but an in-range integer before INSERT.
FIELD_RANGES = {"ftp": (1, 1000), "lthr": (1, 250)}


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
    # Error messages name the restriction only, never the submitted input.
    if field not in FIELD_UNITS:
        raise ValueError("unknown threshold field")
    if field == "ftp" and discipline != "bike":
        raise ValueError("ftp threshold is bike-only")
    if discipline not in DISCIPLINES:
        raise ValueError("unknown discipline")
    return FIELD_UNITS[field]


def _validate_value(field: str, value: Any) -> float:
    low, high = FIELD_RANGES[field]
    if type(value) is not int or not (low <= value <= high):
        raise ValueError(
            f"manual threshold must be an integer in {low}..{high}"
        )
    return float(value)


class ManualThresholdTimeline:
    """One ordered journal snapshot for a batch or a database repair pass."""

    def __init__(self, events: list[dict[str, Any]]) -> None:
        from data.data_processor import parse_utc_instant

        # The store orders equal timestamps by event id. A stable sort also
        # handles older timestamp strings with explicit UTC offsets.
        changes = []
        for event in events:
            at = parse_utc_instant(event["effective_at"])
            if at is not None and at == at:
                value = float(event["value"]) if event["action"] == "set" else None
                changes.append((at, value))
        changes.sort(key=lambda pair: pair[0])
        self._times = [at for at, _ in changes]
        self._values = [value for _, value in changes]

    def value_at(self, instant: Any) -> Optional[float]:
        """Include a set at the instant and exclude a reset at the instant."""
        from data.data_processor import parse_utc_instant

        at = parse_utc_instant(instant)
        if at is None or at != at:  # pandas.NaT
            return None
        index = bisect_right(self._times, at)
        return self._values[index - 1] if index else None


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
        return [self._event(row) for row in cursor.fetchall()]

    @staticmethod
    def _event(row) -> dict[str, Any]:
        return {
            "id": row[0], "field": row[1], "discipline": row[2],
            "action": row[3], "value": row[4], "unit": row[5], "effective_at": row[6],
        }

    def current(self, field: str, discipline: str) -> Optional[dict[str, Any]]:
        row = self._conn.execute(
            """
            SELECT id, field, discipline, action, value, unit, effective_at
            FROM manual_threshold_events
            WHERE field = ? AND discipline = ?
            ORDER BY effective_at DESC, id DESC
            LIMIT 1
            """,
            (field, discipline),
        ).fetchone()
        return self._event(row) if row is not None else None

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
        return ManualThresholdTimeline(self._rows(field, discipline)).value_at(instant)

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
        number = _validate_value(field, value)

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
