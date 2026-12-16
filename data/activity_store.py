"""SQLite persistence for the activity-card cluster (TD-006, первый срез).

Extracted from ``data/database.py``: card tables DDL (tags, coach notes) and
the read/write methods for a single activity, its tags and its coach note live
here. ``Database`` keeps the same public methods as thin facades, so existing
importers keep working unchanged. Pattern: ``data/athlete_profile_store.py``.
"""
from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable


CleanValue = Callable[[Any], Any]

# Единый порядок колонок таблицы activities; Database реэкспортирует его как
# `_ACTIVITY_COLUMN_ORDER` для остальных (schema DDL, save/get activities).
ACTIVITY_COLUMN_ORDER = [
    'activity_id',
    'date',
    'started_at_utc',
    'sport',
    'duration_minutes',
    'moving_duration_minutes',
    'distance_km',
    'avg_hr',
    'max_hr',
    'avg_power',
    'max_power',
    'normalized_power',
    'elevation_gain',
    'calories',
    'training_effect',
    'anaerobic_effect',
    'activity_name',
    'description',
    'garmin_training_load',
    'source_tss',
    'moderate_intensity_minutes',
    'vigorous_intensity_minutes',
    'hr_time_in_zone_1_seconds',
    'hr_time_in_zone_2_seconds',
    'hr_time_in_zone_3_seconds',
    'hr_time_in_zone_4_seconds',
    'hr_time_in_zone_5_seconds',
    'tss_method',
    'tss',
    'tss_ftp_used',
    'tss_pace_used',
    # #887: 1 when the raw start carried a time component at write time,
    # 0 when date-only/missing, NULL on legacy rows written before the
    # column existed (provenance then falls back to stored heuristics).
    'started_at_proven',
]


def create_activity_card_tables(conn: sqlite3.Connection) -> None:
    """Create the activity-card cluster tables if they do not exist."""
    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS activity_tags (
            activity_id TEXT NOT NULL,
            tag TEXT NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (activity_id, tag)
        )
        '''
    )

    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS activity_coach_notes (
            activity_id TEXT PRIMARY KEY,
            body TEXT NOT NULL,
            source TEXT NOT NULL DEFAULT 'coach',
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        '''
    )

    # #390: компактный кэш структуры интервалов из Intervals.icu (одна строка на
    # активность). Полные стримы сюда не пишем — только репетиции/группы.
    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS activity_intervals (
            activity_id TEXT PRIMARY KEY,
            intervals_json TEXT NOT NULL,
            fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        '''
    )

    # #382: компактный кэш power curve (пиковая мощность на ключевых
    # длительностях). Полные стримы/кривые на 135 точек сюда не пишем — только
    # headline-пики 5s/1min/5min/20min/60min + мета.
    conn.execute(
        '''
        CREATE TABLE IF NOT EXISTS activity_power_curves (
            activity_id TEXT PRIMARY KEY,
            curve_json TEXT NOT NULL,
            fetched_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        )
        '''
    )


class ActivityStore:
    """SQLite persistence for the activity-card cluster.

    Operates over a caller-owned connection and the same scalar cleaner the
    Database uses; transaction ownership (commit/close) stays with the caller.
    """

    def __init__(self, conn: sqlite3.Connection, clean_value: CleanValue):
        self._conn = conn
        self._clean_value = clean_value

    def get_activity(self, activity_id: str) -> dict[str, Any] | None:
        columns = list(ACTIVITY_COLUMN_ORDER)
        row = self._conn.execute(
            f"SELECT {', '.join(columns)} FROM activities WHERE activity_id = ?",
            (str(activity_id),),
        ).fetchone()
        if row is None:
            return None
        return dict(zip(columns, row))

    def get_activity_tags(self, activity_id: str) -> list[str]:
        rows = self._conn.execute(
            "SELECT tag FROM activity_tags WHERE activity_id = ? ORDER BY tag",
            (str(activity_id),),
        ).fetchall()
        return [row[0] for row in rows]

    def add_activity_tag(self, activity_id: str, tag: str) -> None:
        tag = str(tag or "").strip().lower()
        if not tag:
            raise ValueError("tag must be a non-empty string")
        self._conn.execute(
            "INSERT OR IGNORE INTO activity_tags (activity_id, tag) VALUES (?, ?)",
            (str(activity_id), tag),
        )

    def remove_activity_tag(self, activity_id: str, tag: str) -> None:
        self._conn.execute(
            "DELETE FROM activity_tags WHERE activity_id = ? AND tag = ?",
            (str(activity_id), str(tag or "").strip().lower()),
        )

    def get_all_activity_tags(self) -> dict[str, list[str]]:
        rows = self._conn.execute(
            "SELECT activity_id, tag FROM activity_tags ORDER BY tag"
        ).fetchall()
        tags_by_activity: dict[str, list[str]] = {}
        for activity_id, tag in rows:
            tags_by_activity.setdefault(activity_id, []).append(tag)
        return tags_by_activity

    def get_activity_coach_notes(self, activity_id: str) -> str | None:
        row = self._conn.execute(
            "SELECT body FROM activity_coach_notes WHERE activity_id = ?",
            (str(activity_id),),
        ).fetchone()
        return row[0] if row else None

    def save_activity_coach_notes(
        self, activity_id: str, body: str, source: str = "coach"
    ) -> None:
        body = str(body or "").strip()
        self._conn.execute(
            """
            INSERT INTO activity_coach_notes (activity_id, body, source, updated_at)
            VALUES (?, ?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(activity_id) DO UPDATE SET
                body = excluded.body,
                source = excluded.source,
                updated_at = CURRENT_TIMESTAMP
            """,
            (str(activity_id), body, str(source or "coach")),
        )

    def get_all_activity_coach_notes(self) -> dict[str, str]:
        rows = self._conn.execute(
            "SELECT activity_id, body FROM activity_coach_notes"
        ).fetchall()
        return {activity_id: body for activity_id, body in rows}

    def save_activity_intervals(
        self, activity_id: str, intervals: dict[str, Any]
    ) -> None:
        self._conn.execute(
            """
            INSERT INTO activity_intervals (activity_id, intervals_json, fetched_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(activity_id) DO UPDATE SET
                intervals_json = excluded.intervals_json,
                fetched_at = CURRENT_TIMESTAMP
            """,
            (str(activity_id), json.dumps(intervals, ensure_ascii=False)),
        )

    def get_activity_intervals(self, activity_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT intervals_json FROM activity_intervals WHERE activity_id = ?",
            (str(activity_id),),
        ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    def get_activity_interval_retries(self) -> list[dict[str, Any]]:
        """Return persisted optional-enrichment retries from the compact cache."""
        rows = self._conn.execute(
            """
            SELECT activity_id, intervals_json
            FROM activity_intervals
            WHERE intervals_json LIKE '%"garmin_retry"%'
            """
        ).fetchall()
        pending: list[dict[str, Any]] = []
        for activity_id, raw_payload in rows:
            try:
                payload = json.loads(raw_payload)
            except (TypeError, ValueError):
                continue
            retry = payload.get("garmin_retry") if isinstance(payload, dict) else None
            if not isinstance(retry, dict):
                continue
            provider_activity_id = str(
                retry.get("provider_activity_id") or ""
            ).strip()
            if provider_activity_id:
                pending.append(
                    {
                        "canonical_activity_id": str(activity_id),
                        "provider_activity_id": provider_activity_id,
                    }
                )
        return pending

    def save_activity_power_curve(
        self, activity_id: str, curve: dict[str, Any]
    ) -> None:
        # payload is already normalized/controlled, so clean_value (sanitising
        # free-form user input) is intentionally not applied here — see #390
        # review note P3 on activity_intervals for the same rationale.
        self._conn.execute(
            """
            INSERT INTO activity_power_curves (activity_id, curve_json, fetched_at)
            VALUES (?, ?, CURRENT_TIMESTAMP)
            ON CONFLICT(activity_id) DO UPDATE SET
                curve_json = excluded.curve_json,
                fetched_at = CURRENT_TIMESTAMP
            """,
            (str(activity_id), json.dumps(curve, ensure_ascii=False)),
        )

    def get_activity_power_curve(self, activity_id: str) -> dict[str, Any] | None:
        row = self._conn.execute(
            "SELECT curve_json FROM activity_power_curves WHERE activity_id = ?",
            (str(activity_id),),
        ).fetchone()
        if row is None:
            return None
        try:
            payload = json.loads(row[0])
        except (TypeError, ValueError):
            return None
        return payload if isinstance(payload, dict) else None

    def get_intervals_provider_activity_id(
        self, canonical_activity_id: str
    ) -> str | None:
        """Resolve the Intervals.icu provider id for a canonical activity (#390).

        The Intervals id lives in ``activity_provider_links`` (provider
        ``'intervals'``). Garmin-only activities have no such link, but may still
        have locally cached Garmin laps in ``activity_intervals``.
        """
        from data.activity_manual_links import preferred_intervals_id

        selected = preferred_intervals_id(self._conn, str(canonical_activity_id))
        if selected:
            return selected
        row = self._conn.execute(
            "SELECT provider_activity_id FROM activity_provider_links "
            "WHERE canonical_activity_id = ? AND provider = 'intervals' LIMIT 1",
            (str(canonical_activity_id),),
        ).fetchone()
        return row[0] if row else None


__all__ = [
    "ACTIVITY_COLUMN_ORDER",
    "ActivityStore",
    "create_activity_card_tables",
]
