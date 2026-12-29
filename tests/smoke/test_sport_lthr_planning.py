"""Sport-specific immutable prescription evidence (#735)."""

from dataclasses import replace

import pytest

from models.workout_catalog import _CATALOG, _resolve_provenance, extract_zone_snapshot


pytestmark = pytest.mark.smoke


def _entry(bpm):
    return {
        "status": "valid",
        "bpm": bpm,
        "source": "intervals_icu",
        "observed_at": "2026-12-26 09:00:00",
    }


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
        return {
            "kind": "lthr",
            "value": value,
            "sport": sport,
            "source": f"athlete_profile.lthr_by_sport.{sport}",
            "profile_source": "intervals_icu",
            "observed_at": "2026-12-26 09:00:00",
            "fallback": False,
        }

    templates = [
        {
            "legs": [
                {"target_provenance": evidence("bike", 155)},
                {"target_provenance": evidence("run", 175)},
            ]
        }
    ]
    result = extract_zone_snapshot(templates)
    assert result["lthr_by_sport"]["bike"]["bpm"] == 155
    assert result["lthr_by_sport"]["run"]["bpm"] == 175
    templates.append({"target_provenance": evidence("run", 185)})
    assert extract_zone_snapshot(templates)["lthr_by_sport"]["run"]["status"] == "ambiguous"


def test_invalid_missing_and_pace_first():
    run = next(d for d in _CATALOG if d.template_key == "run_aerobic_endurance")
    for value in (True, "175", 0, 251, float("nan")):
        entry = _entry(value)
        result = _resolve_provenance(run, {"lthr_by_sport": {"run": entry}})
        assert result["kind"] == "relative_rpe"
        assert result["lthr_status"] == "invalid"
    result = _resolve_provenance(run, {"lthr_by_sport": {"bike": _entry(155)}})
    assert result["kind"] == "relative_rpe" and result["lthr_status"] == "missing"
    result = _resolve_provenance(
        run, {"threshold_pace": 300, "lthr_by_sport": {"run": _entry(175)}}
    )
    assert result["kind"] == "threshold_pace"


def test_recovery_rejects_mismatched_leg_and_keeps_legacy_values():
    evidence = {
        "kind": "lthr",
        "value": 175,
        "sport": "run",
        "source": "athlete_profile.lthr_by_sport.run",
        "profile_source": "intervals_icu",
        "observed_at": "2026-12-26 09:00:00",
    }
    result = extract_zone_snapshot(
        [
            {"legs": [{"sport": "bike", "target_provenance": evidence}]},
            {"target_provenance": {"kind": "ftp", "value": "240"}},
        ]
    )
    assert "lthr_by_sport" not in result
    assert result["ftp"] == 240


def test_sport_targets_use_their_own_input_and_preserve_equal_values():
    from models.workout_catalog import materialize_workout

    run = next(d for d in _CATALOG if d.template_key == "run_aerobic_endurance")
    bike = next(d for d in _CATALOG if d.template_key == "bike_aerobic_endurance")
    bike_hr = replace(bike, target_preference=("lthr", "relative_rpe"))
    swim = next(d for d in _CATALOG if d.sport == "swim")
    parameters = {"duration_minutes": 60, "target_tss": 50}

    def targets(template, zones):
        result = materialize_workout(template, parameters, zones)
        assert result["steps"] and result["materialization_status"] == "materialized"
        return [(s["target"]["low"], s["target"]["high"]) for s in result["steps"]]

    def by_sport(ride, running):
        slots = {"bike": _entry(ride), "run": _entry(running), "swim": _entry(145)}
        zones = {"ftp": 250, "lthr": ride, "lthr_by_sport": slots}
        return targets(run, zones), targets(bike_hr, zones), targets(bike, zones)

    base = by_sport(155, 175)
    changed_run = by_sport(155, 185)
    changed_bike = by_sport(160, 175)
    assert base[0][0] == (100, 128)
    assert changed_run[0] != base[0] and changed_run[1:] == base[1:]
    assert changed_bike[0] == base[0] and changed_bike[1] != base[1]
    assert changed_bike[2] == base[2]
    assert by_sport(165, 165)[0] == targets(run, {"lthr": 165})
    zones = {"lthr_by_sport": {"bike": _entry(155), "run": _entry(175), "swim": _entry(145)}}
    assert _resolve_provenance(bike, zones)["kind"] == "relative_rpe"
    assert _resolve_provenance(swim, zones)["kind"] == "relative_rpe"
    assert _resolve_provenance(swim, {**zones, "css": 100})["kind"] == "css"


def test_brick_run_uses_run_threshold_and_bike_ftp():
    from models.workout_catalog import materialize_brick_session

    zones = {"ftp": 200, "lthr_by_sport": {"bike": _entry(155), "run": _entry(175)}}
    brick = materialize_brick_session(
        phase="Build",
        target_tss=90,
        parts={"bike": 60, "run": 30},
        estimated_duration_minutes=120,
        goal_type="triathlon",
        zone_snapshot=zones,
    )
    assert brick["legs"][0]["target_provenance"]["kind"] == "ftp"
    assert brick["legs"][1]["target_provenance"]["sport"] == "run"
    assert brick["legs"][1]["target_provenance"]["value"] == 175


def test_restores_run_from_secondary_session_in_saved_day():
    run = next(d for d in _CATALOG if d.template_key == "run_aerobic_endurance")
    zones = {"lthr_by_sport": {"run": _entry(175)}}
    evidence = _resolve_provenance(run, zones)
    day = {
        "sport": "bike",
        "sessions": [
            {"sport": "bike"},
            {"sport": "run", "target_provenance": evidence},
        ],
    }
    assert extract_zone_snapshot([day]) == zones


def test_unusable_sport_provenance_is_not_a_heart_rate_target():
    run = next(d for d in _CATALOG if d.template_key == "run_aerobic_endurance")
    for bad in [{"bpm": 10**1000}, {"observed_at": "yesterday"}, {"source": " "}]:
        zones = {"lthr": 155, "lthr_by_sport": {"run": {**_entry(175), **bad}}}
        proof = _resolve_provenance(run, zones)
        assert proof["kind"] == "relative_rpe"
        assert proof["lthr_status"] == "invalid"


def test_only_changed_run_targets_replace_session_identity():
    from datetime import datetime
    from models.session_identity import ensure_session_identities
    from models.workout_catalog import materialize_session_template

    def build(run, previous=None):
        slots = {"bike": _entry(155), "run": _entry(run)}
        dates = [datetime(2026, 10, 19), datetime(2026, 10, 20)]
        daily, templates = [], []
        for day, sport in zip(dates, ("bike", "run")):
            prescription = materialize_session_template(
                phase="Base",
                sport=sport,
                session_role="easy",
                target_tss=50,
                estimated_duration_minutes=60,
                goal_type="triathlon",
                zone_snapshot={"ftp": 250, "lthr_by_sport": slots},
            )
            assert prescription["materialization_status"] == "materialized"
            assert prescription["target_provenance"]["kind"] == (
                "ftp" if sport == "bike" else "lthr"
            )
            tss = prescription["parameter_snapshot"]["target_tss"]
            daily.append((day, tss, {sport: tss}))
            templates.append({**prescription, "sport": sport})
        return ensure_session_identities(
            {"daily_plan": daily, "session_templates": templates}, previous_goal_plan=previous
        )

    prior = build(175)
    changed = build(185, prior)
    before_bike, before_run = prior["session_templates"]
    after_bike, after_run = changed["session_templates"]
    assert before_bike == after_bike
    assert before_run["session_id"] != after_run["session_id"]
    assert after_run["replaces_session_id"] == before_run["session_id"]
    assert before_run["prescription_fingerprint"] != after_run["prescription_fingerprint"]
    assert after_run["target_provenance"]["value"] == 185
