"""Contract smoke tests for api/routers/athlete_profile.py (issue #242).

Before this file, `GET /api/athlete-profile` had zero test coverage of any
kind -- not even a route-registration check. Covers:
(a) success response with key schema fields
(b) empty/degraded state without raising

Only param is `demo: bool`; there is no business-logic validation branch, so
a (c) 422 dimension does not apply to this router.
"""
from __future__ import annotations

from data.database import Database


def test_athlete_profile_route_is_registered():
    import importlib

    main = importlib.import_module("api.main")
    assert "/api/athlete-profile" in main.app.openapi()["paths"]


def test_athlete_profile_empty_envelope(tmp_path):
    from api.routers.athlete_profile import athlete_profile

    payload = athlete_profile(demo=False, db=Database(str(tmp_path / "e.db")))

    assert payload["has_data"] is False
    assert payload["profile"] is None
    assert payload["warnings"] == []
    assert payload["operational_state"]["status"] == "empty"
    assert payload["operational_state"]["empty"] is True
    assert payload["operational_state"]["demo"] is False


def test_athlete_profile_with_data(tmp_path):
    from api.routers.athlete_profile import athlete_profile

    db = Database(str(tmp_path / "a.db"))
    db.save_athlete_profile(
        {
            "ftp": 250.0,
            "weight_kg": 72.5,
            "lthr": 165.0,
            "threshold_pace_seconds_per_km": 300.0,
            "threshold_pace_source": "intervals_icu",
            "threshold_pace_synced_at": "2026-07-29 06:00:00",
            "swim_threshold_pace_seconds_per_100m": 120.0,
            "swim_threshold_pace_source": "intervals_icu",
            "swim_threshold_pace_synced_at": "2026-08-03 06:00:00",
            "source": "intervals_icu",
        }
    )

    payload = athlete_profile(demo=False, db=db)

    assert payload["has_data"] is True
    assert payload["profile"]["ftp"] == 250.0
    assert payload["profile"]["weight_kg"] == 72.5
    assert payload["profile"]["lthr"] == 165.0
    assert payload["profile"]["threshold_pace_seconds_per_km"] == 300.0
    assert payload["profile"]["threshold_pace_source"] == "intervals_icu"
    assert payload["profile"]["threshold_pace_synced_at"] == "2026-07-29 06:00:00"
    assert payload["profile"]["swim_threshold_pace_seconds_per_100m"] == 120.0
    assert payload["profile"]["swim_threshold_pace_source"] == "intervals_icu"
    assert payload["profile"]["swim_threshold_pace_synced_at"] == "2026-08-03 06:00:00"
    assert payload["profile"]["source"] == "intervals_icu"
    assert payload["profile"]["synced_at"] is not None
    assert payload["warnings"] == []
    assert payload["operational_state"]["status"] in {"ready", "stale"}
    assert payload["operational_state"]["empty"] is False
    assert payload["operational_state"]["latest_data_at"] == payload["profile"]["synced_at"]


def test_athlete_profile_returns_latest_snapshot_not_first(tmp_path):
    from api.routers.athlete_profile import athlete_profile

    db = Database(str(tmp_path / "b.db"))
    db.save_athlete_profile({"ftp": 200.0, "weight_kg": 75.0, "lthr": 160.0, "source": "intervals_icu"})
    db.save_athlete_profile({"ftp": 210.0, "weight_kg": 74.0, "lthr": 161.0, "source": "intervals_icu"})

    payload = athlete_profile(demo=False, db=db)

    assert payload["profile"]["ftp"] == 210.0


def test_effective_ftp_manual_and_profile_reset_preview(tmp_path):
    from api.routers.athlete_profile import athlete_profile

    db = Database(str(tmp_path / "manual.db"))
    db.record_manual_threshold("ftp", "bike", 255)
    db.save_athlete_profile({"ftp": 245, "lthr": 160, "source": "intervals_icu"})
    payload = athlete_profile(demo=False, db=db)
    ftp = payload["effective_thresholds"]["ftp"]
    assert ftp["manual_value"] == 255 and ftp["manual_at"]
    assert ftp["profile_value"] == payload["profile"]["ftp"] == 245
    assert ftp["profile_synced_at"] == payload["profile"]["synced_at"]
    assert ftp["tss"] == ftp["planning"] == {"value": 255, "source": "manual"}
    assert ftp["after_reset"]["tss"] == ftp["after_reset"]["planning"] == {
        "value": 245, "source": "profile"
    }


def test_preview_matches_reset_and_reads_leave_journal_unchanged(tmp_path):
    from api.routers.athlete_profile import athlete_profile

    db = Database(str(tmp_path / "reset.db"))
    db.record_manual_threshold("ftp", "bike", 255)
    db.save_athlete_profile({"ftp": 245.5, "source": "intervals_icu"})
    before = db.get_manual_threshold_history("ftp", "bike")
    preview = athlete_profile(db=db)["effective_thresholds"]["ftp"]["after_reset"]
    assert db.get_manual_threshold_history("ftp", "bike") == before

    db.reset_manual_threshold("ftp", "bike")
    cleared = athlete_profile(db=db)["effective_thresholds"]["ftp"]
    assert cleared["manual_value"] is cleared["manual_at"] is None
    assert preview == cleared["after_reset"] == {key: cleared[key] for key in ("tss", "planning")}
    assert cleared["tss"] == cleared["planning"] == {"value": 245.5, "source": "profile"}


def test_effective_ftp_reset_preview_without_profile(tmp_path, monkeypatch):
    from api.routers.athlete_profile import athlete_profile
    from config.settings import Settings

    db = Database(str(tmp_path / "empty-manual.db"))
    db.record_manual_threshold("ftp", "bike", 255)
    for value, explicit, source in ((220, True, "env"), (250, False, "builtin_default")):
        monkeypatch.setattr(Settings, "USER_FTP", value)
        monkeypatch.setattr(Settings, "USER_FTP_EXPLICIT", explicit)
        payload = athlete_profile(demo=False, db=db)
        assert payload["has_data"] is False
        ftp = payload["effective_thresholds"]["ftp"]
        assert ftp["tss"] == ftp["planning"] == {"value": 255, "source": "manual"}
        assert ftp["after_reset"]["tss"] == {"value": value, "source": source}
        assert ftp["after_reset"]["planning"] == {"value": None, "source": None}


def test_threshold_snapshot_is_consistent_during_wal_write(tmp_path, monkeypatch):
    from api.routers import athlete_profile as router

    db = Database(str(tmp_path / "snapshot.db"))
    # A second lookup of the current FTP would report the concurrent value.
    monkeypatch.setattr(db, "get_activities_between", lambda *_: [{"tss_ftp_used": 200}])
    db.save_athlete_profile({"ftp": 245, "lthr": 160, "source": "intervals_icu"})
    db.record_manual_threshold("ftp", "bike", 255)
    db.record_manual_threshold("lthr", "bike", 180)
    original = db._get_athlete_profile
    written = False

    def concurrent_write(conn):
        nonlocal written
        profile = original(conn)
        if not written:
            written = True
            db.save_athlete_profile({"ftp": 215, "lthr": 165, "source": "intervals_icu"})
            db.record_manual_threshold("ftp", "bike", 280)
        return profile

    monkeypatch.setattr(db, "_get_athlete_profile", concurrent_write)
    first = router.athlete_profile(demo=False, db=db)
    ftp = first["effective_thresholds"]["ftp"]
    assert first["warnings"][0]["source_value"] == 255
    assert first["profile"]["ftp"] == ftp["profile_value"] == 245
    assert ftp["tss"] == ftp["planning"] == {"value": 255, "source": "manual"}
    assert ftp["after_reset"]["tss"] == {"value": 245, "source": "profile"}
    assert first["effective_thresholds"]["lthr"]["tss"] == {"value": 160, "source": "profile"}
    second = router.athlete_profile(demo=False, db=db)
    assert second["warnings"][0]["source_value"] == 280
    assert second["profile"]["ftp"] == 215
    assert second["effective_thresholds"]["ftp"]["tss"] == {"value": 280, "source": "manual"}
