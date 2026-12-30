"""Local, canonical inputs for history-based LTHR estimates (#953)."""
from __future__ import annotations

from datetime import date
import json
import sqlite3

from data.threshold_override_store import DISCIPLINES
from utils.product_semantics import normalize_sport_key


def read_lthr_efforts(
    conn: sqlite3.Connection, first: date, last: date,
) -> dict[str, list[dict]]:
    """Read summaries, cached laps and attributed effort on the caller's snapshot.

    Find the latest revision *before* filtering tombstones or incomplete feedback.
    An athlete's rating for a bundle cannot stand in for one of its activities.
    Never join provider payloads (a canonical activity may have several links).
    """
    cursor = conn.cursor()
    cursor.row_factory = sqlite3.Row
    cursor.execute(
        """
        WITH latest AS (
            SELECT target_key, MAX(revision) AS revision
            FROM session_feedback GROUP BY target_key
        ), ratings AS (
            SELECT CASE WHEN json_valid(actual_activity_ids_json)
                        THEN actual_activity_ids_json ELSE '[]' END AS ids,
                   session_rpe_1_10 AS score
            FROM session_feedback JOIN latest USING (target_key, revision)
            WHERE status = 'active' AND completion_status = 'completed'
              AND source = 'user_web'
        ), unambiguous AS (
            SELECT json_extract(ids, '$[0]') AS activity_id, MAX(score) AS rpe
            FROM ratings
            WHERE json_array_length(ids) = 1 AND json_type(ids, '$[0]') = 'text'
            GROUP BY activity_id HAVING COUNT(*) = 1
        )
        SELECT a.activity_id, a.date, a.sport, a.duration_minutes, a.moving_duration_minutes,
               a.avg_hr, a.max_hr, a.avg_power, a.distance_km, f.rpe, i.intervals_json
        FROM activities AS a
        LEFT JOIN activity_intervals AS i ON i.activity_id = a.activity_id
        LEFT JOIN unambiguous AS f ON f.activity_id = a.activity_id
        WHERE a.date BETWEEN ? AND ?
          AND NOT EXISTS (
              SELECT 1 FROM activity_provider_links AS link
              WHERE link.canonical_activity_id = a.activity_id AND link.match_status = 'ambiguous'
          )
        """,
        (first.isoformat(), last.isoformat()),
    )
    result: dict[str, list[dict]] = {sport: [] for sport in DISCIPLINES}
    for record in cursor:
        sport = normalize_sport_key(record["sport"])
        if sport not in result:
            continue
        row = dict(record)
        raw = row.pop("intervals_json")
        try:
            laps = json.loads(raw) if raw else None
        except (ValueError, TypeError, RecursionError):
            laps = None
        row["intervals"] = laps if isinstance(laps, dict) else None
        result[sport].append(row)
    return result
