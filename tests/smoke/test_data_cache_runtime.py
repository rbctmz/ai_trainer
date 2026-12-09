from __future__ import annotations

import sqlite3
from datetime import date, timedelta

import pytest

from data.database import Database
from services import data_cache


pytestmark = pytest.mark.smoke


def _insert_activity(db_path: str, activity_id: str, day: date) -> None:
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO activities (
                activity_id, date, sport, duration_minutes, distance_km, tss
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            (activity_id, day.isoformat(), "running", 42.0, 10.0, 75.0),
        )


def test_load_activities_reads_only_the_requested_database_and_sees_updates(tmp_path):
    empty_db_path = str(tmp_path / "empty.db")
    filled_db_path = str(tmp_path / "filled.db")
    Database(empty_db_path)
    Database(filled_db_path)

    assert data_cache.load_activities(30, empty_db_path).empty
    assert data_cache.load_activities(30, filled_db_path).empty

    _insert_activity(filled_db_path, "activity-1", date.today())

    assert data_cache.load_activities(30, filled_db_path)["activity_id"].tolist() == ["activity-1"]
    assert data_cache.load_activities(30, empty_db_path).empty


def test_load_activities_between_includes_exact_endpoints(tmp_path):
    db_path = str(tmp_path / "activity.db")
    Database(db_path)
    first = date.today() - timedelta(days=2)
    last = first + timedelta(days=1)
    _insert_activity(db_path, "before", first - timedelta(days=1))
    _insert_activity(db_path, "first", first)
    _insert_activity(db_path, "last", last)
    _insert_activity(db_path, "after", last + timedelta(days=1))

    frame = data_cache.load_activities_between(first.isoformat(), last.isoformat(), db_path)
    assert set(frame["activity_id"]) == {"first", "last"}


@pytest.mark.parametrize("db_path", ["", " "])
def test_load_activities_refuses_empty_path_before_opening_database(db_path, monkeypatch):
    def unexpected_database(*args, **kwargs):
        pytest.fail("Database was constructed without a selected path")

    monkeypatch.setattr(data_cache, "Database", unexpected_database)
    with pytest.raises(ValueError, match="db_path"):
        data_cache.load_activities(30, db_path)
