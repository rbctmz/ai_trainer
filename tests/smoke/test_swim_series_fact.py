"""Authorial series and the clocks supported by ordered device evidence."""

import pytest

from models.swim_delivery import project_swim_delivery
from models.swim_program_documents import validate_program_document
from models.swim_series_fact import SwimObservation, compare_swim_series
from tests.smoke._swim_program_fixtures import example_program


def _plan(workout_id):
    return project_swim_delivery(validate_program_document(example_program()), workout_id)


def _observations(plan):
    actual = []
    for step in plan.steps:
        if step.distance_meters == 0:
            seconds = step.rest_seconds[0] if step.rest_seconds else 21
            actual.append(SwimObservation(0, 0, seconds, seconds))
            continue
        round_number = step.rounds[0].number if step.rounds else 1
        active_per_length = {"two.100a": 32, "two.100b": 31, "two.100c": 30}.get(
            step.node.id, 29 + round_number,
        )
        actual.extend(
            SwimObservation(25, active_per_length, None, active_per_length)
            for _ in range(step.distance_meters // 25)
        )
    return actual


@pytest.mark.parametrize(("workout", "metres"), [("one", 2200), ("two", 2000), ("three", 1900)])
def test_complete_reference_program_uses_sources_once(workout, metres):
    plan = _plan(workout)
    result = compare_swim_series(plan, _observations(plan))
    indices = [index for item in result.steps for index in item.observation_indices]

    assert result.matched_swims == result.planned_swims
    assert result.unassigned_observations == 0
    assert sum(step.distance_meters for step in plan.steps) == metres
    assert indices == list(range(len(indices)))


def test_compare_first_workout_within_each_round():
    plan = _plan("one")
    result = compare_swim_series(plan, _observations(plan))

    assert [(r.rounds[-1].number, r.pace_spread_seconds_per_100m) for r in result.rounds] == [
        (1, 0), (2, 0), (3, 0), (4, 0),
    ]
    swims = [match for match in result.steps if match.planned.node.id == "one.50"]
    assert [m.pace_seconds_per_100m for m in swims] == [120, 124, 128, 132]
    rest = next(m for m in result.steps if m.planned.node.id == "one.rest50")
    assert (rest.active_seconds, rest.rest_seconds, rest.elapsed_seconds) == (0, 50, 50)


def test_compare_second_workout_in_hundreds():
    plan = _plan("two")
    result = compare_swim_series(plan, _observations(plan))
    first_group = [m for m in result.steps if m.planned.rounds and m.planned.rounds[0].number == 1]
    assert [m.pace_seconds_per_100m for m in first_group] == [128, 124, 120, None]


def test_subjective_progression_and_breaths_remain_authored_data():
    plan = _plan("three")
    result = compare_swim_series(plan, _observations(plan))
    step = next(m for m in result.steps if m.planned.node.id == "three.rep")
    effort = step.planned.rounds[-1].effort
    assert (effort.start_percent, effort.end_percent) == (50, 90)
    assert step.pace_seconds_per_100m == 120
    rest = next(m for m in result.steps if m.planned.node.id == "three.breaths")
    assert rest.planned.rest_breaths == (3, 3)
    assert rest.planned.rest_seconds is None
    assert rest.rest_seconds == 21


def test_overlarge_lap_is_not_split_across_hundreds():
    plan = _plan("two")
    observations = _observations(plan)
    start = (300 + 300 + 400) // 25
    observations[start:start + 12] = [SwimObservation(300, 360, None, 360)]
    result = compare_swim_series(plan, observations)
    assert result.matched_swims == 3
    assert all(not m.observation_indices for m in result.steps[3:])
    assert result.rounds[0].pace_spread_seconds_per_100m is None


def test_missing_rest_preserves_next_movement_and_incomplete_clocks_stay_unknown():
    plan = _plan("one")
    actual = _observations(plan)
    rest_index = (500 + 300 + 100 + 50) // 25
    actual.pop(rest_index)
    actual[0] = SwimObservation(25, None, None, 30)
    result = compare_swim_series(plan, actual)

    assert result.matched_swims == result.planned_swims
    assert result.steps[0].active_seconds is None
    assert result.steps[0].elapsed_seconds == 20 * 30
    assert result.steps[0].pace_seconds_per_100m is None
    assert result.steps[4].rest_seconds is None
    assert result.steps[5].observation_indices[0] == rest_index


@pytest.mark.parametrize("distance", [None, 24, -25, float("nan"), float("inf")])
def test_unproven_distance_stops_alignment(distance):
    plan = _plan("one")
    actual = _observations(plan)
    actual[20] = SwimObservation(distance, 25, None, 25)
    result = compare_swim_series(plan, actual)
    assert result.matched_swims == 1
    assert result.steps[0].observation_indices == tuple(range(20))
    assert all(not m.observation_indices for m in result.steps[1:])


def test_garmin_native_steps_keep_partial_drill_from_consuming_later_rounds():
    from models.garmin_swim_delivery import project_garmin_swim
    from models.swim_series_fact import compare_garmin_series
    from tests.smoke._swim_program_fixtures import swim
    from tests.swim_delivery_fixtures import garmin_repeat_program

    from datetime import date

    raw = garmin_repeat_program()
    raw["workouts"][0]["steps"].insert(0, swim("warmup", 300, stroke="drill"))
    document = validate_program_document(raw)
    plan = project_swim_delivery(document, "one")
    spec = project_garmin_swim(document, "one", date(2026, 10, 17))
    actual = (
        SwimObservation(25, 575, None, 575),
        SwimObservation(25, 42, None, 42),
        SwimObservation(0, 0, 30, 30),
        SwimObservation(25, 43, None, 43),
        SwimObservation(25, 35, None, 35),
        SwimObservation(0, 0, 6, 6),
    )
    result = compare_garmin_series(plan, actual, spec["steps"], [0, 1, 2, 1, 4, None])

    assert (result.matched_swims, result.planned_swims, result.unassigned_observations) == (3, 4, 1)
    assert result.steps[0].observed_distance_meters == 25
    assert result.steps[0].elapsed_seconds == 575
    assert result.steps[0].pace_seconds_per_100m is None
    assert result.steps[2].rest_seconds == 30
    assert result.steps[-1].observation_indices == (4,)

    ambiguous = compare_garmin_series(plan, actual, spec["steps"], [0, 1, 1, 1, 4, None])
    assert ambiguous.matched_swims == 0
    assert ambiguous.unassigned_observations == len(actual)


@pytest.mark.parametrize("with_unindexed_cooldown", [False, True])
def test_garmin_preserves_confirmed_prefix_when_end_is_missing(with_unindexed_cooldown):
    from datetime import date

    from models.garmin_swim_delivery import project_garmin_swim
    from models.swim_series_fact import compare_garmin_series
    from tests.swim_delivery_fixtures import garmin_repeat_program

    document = validate_program_document(garmin_repeat_program())
    plan = project_swim_delivery(document, "one")
    spec = project_garmin_swim(document, "one", date(2026, 10, 17))
    observations = _observations(plan)
    indices = [0, 1, 0]
    if with_unindexed_cooldown:
        indices.append(None)
    result = compare_garmin_series(plan, observations[:len(indices)], spec["steps"], indices)

    assert result.matched_swims == 2
    assert [step.observation_indices for step in result.steps] == [(0,), (1,), (2,), ()]
    assert result.steps[1].rest_seconds == 30
    assert result.unassigned_observations == int(with_unindexed_cooldown)


def test_truncated_garmin_index_does_not_guess_between_adjacent_repeats():
    from datetime import date

    from models.garmin_swim_delivery import project_garmin_swim
    from models.swim_series_fact import compare_garmin_series
    from tests.smoke._swim_program_fixtures import swim
    from tests.swim_delivery_fixtures import garmin_repeat_program

    raw = garmin_repeat_program()
    steps = raw["workouts"][0]["steps"]
    steps[0]["last_rest"] = "unspecified"
    steps[0]["steps"].pop()
    steps.insert(0, swim("warmup", 25))
    document = validate_program_document(raw)
    plan = project_swim_delivery(document, "one")
    spec = project_garmin_swim(document, "one", date(2026, 10, 17))

    result = compare_garmin_series(plan, _observations(plan)[:2], spec["steps"], [0, 1])

    assert result.matched_swims == 1
    assert result.steps[0].observation_indices == (0,)
    assert all(not step.observation_indices for step in result.steps[1:])
    assert result.unassigned_observations == 1


@pytest.mark.parametrize(
    ("last_round", "cooldown", "expected_status", "expected_final_metres"),
    [("zero", True, "skipped", 100), ("zero", False, "unknown", None),
     ("absent", False, "unknown", None), ("different", True, None, 100),
     ("unindexed", True, None, 100)],
)
def test_garmin_flat_block_preserves_confirmed_swims_with_recorded_rounds(
    last_round, cooldown, expected_status, expected_final_metres,
):
    from models.swim_series_fact import compare_garmin_series
    from tests.swim_delivery_fixtures import GARMIN_SPLIT_ROUNDS_START, garmin_flat_rounds_program

    document = validate_program_document(garmin_flat_rounds_program())
    plan = project_swim_delivery(document, "one")
    native = [{"type": "main", "distance_meters": step.distance_meters} for step in plan.steps]
    data = list(GARMIN_SPLIT_ROUNDS_START)
    if last_round == "zero":
        data.extend([(4, 0), (5, 0), (6, 0)])
    elif last_round == "different":
        data.extend([(4, 125), (5, 75), (6, 25)])
    elif last_round == "unindexed":
        data.extend([(4, 0), (None, 0), (6, 0)])
    if cooldown:
        data.extend([(8, 100), (None, 0)])
    observations = [SwimObservation(m, m if m else None, None, m or 1) for _, m in data]

    result = compare_garmin_series(plan, observations, native, [index for index, _ in data])

    assert [step.observed_distance_meters for step in (result.steps[0], result.steps[1], result.steps[3])] == [
        400, 50, expected_final_metres,
    ]
    main = result.steps[2]
    if expected_status is None:
        assert main.recorded_rounds == ()
        return
    assert main.observed_distance_meters == 500
    assert [round_.status for round_ in main.recorded_rounds] == ["completed", "completed", expected_status]
    assert [step.observed_distance_meters for step in main.recorded_rounds[0].steps] == [150, 75, 25]
    assert main.recorded_rounds[2].steps == ()
    indices = [index for step in result.steps for index in step.observation_indices]
    assert len(indices) == len(set(indices))
    assert len(indices) == (9 if cooldown else 8)
    if expected_status == "skipped":
        assert result.unassigned_observations == 0


def test_garmin_rejects_negative_repeat_start():
    from models.swim_series_fact import compare_garmin_series
    from tests.swim_delivery_fixtures import garmin_flat_rounds_program

    document = validate_program_document(garmin_flat_rounds_program())
    plan = project_swim_delivery(document, "one")
    native = [{"type": "main", "distance_meters": step.distance_meters} for step in plan.steps]
    observations = [SwimObservation(metres, None, None, None) for metres in (400, 50, 0)]

    result = compare_garmin_series(plan, observations, native, [0, 1, -1])

    assert result.matched_swims == 0
    assert result.unassigned_observations == 3
