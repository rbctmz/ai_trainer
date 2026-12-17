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
    db.save_athlete_profile({"ftp": 245, "lthr": 160, "source": "intervals_icu"})
    db.record_manual_threshold("ftp", "bike", 255)
    payload = athlete_profile(demo=False, db=db)
    ftp = payload["effective_thresholds"]["ftp"]
    assert ftp["manual_value"] == 255 and ftp["manual_at"]
    assert ftp["profile_value"] == 245 and ftp["profile_synced_at"]
    assert ftp["tss"] == ftp["planning"] == {"value": 255, "source": "manual"}
    assert ftp["after_reset"]["tss"] == ftp["after_reset"]["planning"] == {
        "value": 245, "source": "profile"
    }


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


def test_threshold_snapshot_reused_for_drift_and_lthr_is_legacy(tmp_path, monkeypatch):
    from api.routers import athlete_profile as router

    db = Database(str(tmp_path / "snapshot.db"))
    db.save_athlete_profile({"ftp": 245, "lthr": 160, "source": "intervals_icu"})
    db.record_manual_threshold("ftp", "bike", 255)
    db.record_manual_threshold("lthr", "run", 180)
    seen = []
    monkeypatch.setattr(router, "detect_threshold_drift", lambda db, *, contexts: seen.append(contexts) or [])
    monkeypatch.setattr(db, "get_athlete_profile", lambda: (_ for _ in ()).throw(AssertionError("second profile read")))
    monkeypatch.setattr(db, "get_manual_threshold_state", lambda *a: (_ for _ in ()).throw(AssertionError("second manual read")))
    payload = router.athlete_profile(demo=False, db=db)
    assert seen[0]["tss_value"] == payload["effective_thresholds"]["ftp"]["tss"]["value"] == 255
    assert payload["effective_thresholds"]["lthr"]["tss"] == {"value": 160, "source": "profile"}
    assert payload["effective_thresholds"]["lthr"]["planning"] == {"value": 160, "source": "profile"}
