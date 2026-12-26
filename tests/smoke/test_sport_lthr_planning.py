"""Sport-specific immutable prescription evidence (#735)."""
from dataclasses import replace

from models.workout_catalog import _CATALOG, _resolve_provenance, extract_zone_snapshot


def _entry(bpm):
    return {"status": "valid", "bpm": bpm, "source": "intervals_icu", "observed_at": "2026-12-26 09:00:00"}


def test_catalog_selects_own_sport_and_never_legacy_for_new_plan():
    run = next(d for d in _CATALOG if d.template_key == "run_aerobic_endurance")
    bike = replace(run, sport="bike", target_preference=("lthr", "relative_rpe"))
    zones = {"lthr": 155, "lthr_by_sport": {"bike": _entry(155), "run": _entry(175)}}
    assert _resolve_provenance(run, zones)["value"] == 175
    assert _resolve_provenance(bike, zones)["value"] == 155
    assert _resolve_provenance(run, zones)["source"] == "athlete_profile.lthr_by_sport.run"
    assert _resolve_provenance(run, {"lthr": 155, "lthr_by_sport": None})["kind"] == "relative_rpe"


def test_recovery_keeps_sports_and_rejects_conflict():
    def evidence(sport, value):
        return {"kind": "lthr", "value": value, "sport": sport, "source": f"athlete_profile.lthr_by_sport.{sport}", "profile_source": "intervals_icu", "observed_at": "2026-12-26 09:00:00", "fallback": False}
    templates = [{"legs": [{"target_provenance": evidence("bike", 155)}, {"target_provenance": evidence("run", 175)}]}]
    result = extract_zone_snapshot(templates)
    assert result["lthr_by_sport"]["bike"]["bpm"] == 155
    assert result["lthr_by_sport"]["run"]["bpm"] == 175
    templates.append({"target_provenance": evidence("run", 185)})
    assert extract_zone_snapshot(templates)["lthr_by_sport"]["run"]["status"] == "ambiguous"
