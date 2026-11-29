"""Compare authored pool steps with ordered observations from one source."""

from dataclasses import dataclass
from itertools import groupby
from math import inf
from typing import Mapping, Sequence

from models.swim_delivery import SwimDeliveryRound, SwimDeliveryStep, SwimDeliveryWorkout


@dataclass(frozen=True)
class SwimObservation:
    """Measurements available from one original interval, in metres and seconds."""

    distance_meters: float | None
    active_seconds: float | None
    rest_seconds: float | None
    elapsed_seconds: float | None


@dataclass(frozen=True)
class SwimStepFact:
    planned: SwimDeliveryStep
    observation_indices: tuple[int, ...] = ()
    active_seconds: float | None = None
    rest_seconds: float | None = None
    elapsed_seconds: float | None = None
    observed_distance_meters: float | None = None

    @property
    def pace_seconds_per_100m(self) -> float | None:
        if (not self.planned.distance_meters or not self.active_seconds
                or self.observed_distance_meters != self.planned.distance_meters):
            return None
        return round(self.active_seconds * 100 / self.planned.distance_meters, 1)


@dataclass(frozen=True)
class SwimRoundFact:
    rounds: tuple[SwimDeliveryRound, ...]
    pace_spread_seconds_per_100m: float | None


@dataclass(frozen=True)
class SwimSeriesFact:
    steps: tuple[SwimStepFact, ...]
    rounds: tuple[SwimRoundFact, ...]
    planned_swims: int
    matched_swims: int
    unassigned_observations: int


def _measurement(value: float | None) -> bool:
    return type(value) in (int, float) and 0 <= value < inf


def _observed(value: float | None, elapsed: float | None = None) -> float | None:
    if not _measurement(value):
        return None
    if _measurement(elapsed) and value > elapsed:
        return None
    return value


def _clock_sum(values: Sequence[float | None]) -> float | None:
    if any(not _measurement(value) for value in values):
        return None
    return sum(value for value in values if value is not None)


def _swim_end(
    actual: Sequence[SwimObservation], start: int, metres: int, pool: int,
) -> int | None:
    remaining = metres
    for index in range(start, len(actual)):
        distance = actual[index].distance_meters
        if not _measurement(distance) or not distance or distance % pool or distance > remaining:
            return None
        remaining -= distance
        if remaining == 0:
            return index + 1
    return None


def _match_step(
    step: SwimDeliveryStep, observations: Sequence[SwimObservation], start: int, end: int,
) -> SwimStepFact:
    matching = observations[start:end]
    elapsed = _clock_sum([row.elapsed_seconds for row in matching])
    active = _clock_sum([_observed(row.active_seconds, row.elapsed_seconds) for row in matching])
    rest = _clock_sum([_observed(row.rest_seconds, row.elapsed_seconds) for row in matching])
    distance = _clock_sum([row.distance_meters for row in matching])
    return SwimStepFact(step, tuple(range(start, end)), active, rest, elapsed, distance)


def _summarize_rounds(matches: Sequence[SwimStepFact]) -> tuple[SwimRoundFact, ...]:
    series: dict[tuple[tuple[str, int], ...], list[SwimStepFact]] = {}
    for match in matches:
        if match.planned.distance_meters:
            for depth in range(1, len(match.planned.rounds) + 1):
                key = tuple((part.group_id, part.number) for part in match.planned.rounds[:depth])
                series.setdefault(key, []).append(match)
    summaries = []
    for key, steps in series.items():
        paces = [pace for step in steps if (pace := step.pace_seconds_per_100m) is not None]
        spread = (round(max(paces) - min(paces), 1) if len(paces) == len(steps) > 1 else None)
        summaries.append(SwimRoundFact(steps[0].planned.rounds[:len(key)], spread))
    return tuple(summaries)


def compare_swim_series(
    planned: SwimDeliveryWorkout, observations: Sequence[SwimObservation],
) -> SwimSeriesFact:
    """Align exact metres in order and leave the uncertain suffix unassigned."""
    cursor = 0
    stopped = False
    matches = []
    for step in planned.steps:
        end = None
        if not stopped and cursor < len(observations):
            if step.distance_meters:
                end = _swim_end(observations, cursor, step.distance_meters, planned.pool_length_meters)
                stopped = end is None
            else:
                row = observations[cursor]
                if type(row.distance_meters) in (int, float) and row.distance_meters == 0:
                    if _measurement(row.rest_seconds) and not row.active_seconds:
                        end = cursor + 1
                    else:
                        stopped = True
                elif not _measurement(row.distance_meters):
                    stopped = True
        if end is None:
            matches.append(SwimStepFact(step))
        else:
            matches.append(_match_step(step, observations, cursor, end))
            cursor = end

    return _series_fact(matches, len(observations) - cursor)


def _series_fact(matches: list[SwimStepFact], unassigned: int) -> SwimSeriesFact:
    swims = [match for match in matches if match.planned.distance_meters]
    return SwimSeriesFact(
        tuple(matches), _summarize_rounds(matches), len(swims),
        sum(match.observed_distance_meters == match.planned.distance_meters for match in swims),
        unassigned,
    )


def _garmin_indices(native_steps: Sequence[Mapping]) -> list[int]:
    """Garmin indexes the FIT exercise steps; a repeat marker follows its children."""
    result = []
    index = 0
    for step in native_steps:
        if step["type"] == "repeat":
            count = len(step["steps"])
            children = list(range(index, index + count))
            result.extend(children * (step["repetitions"] - 1))
            result.extend(children[:-1] if step["skip_last_rest"] else children)
            index += count + 1
        else:
            result.append(index)
            index += 1
    return result


def compare_garmin_series(
    planned: SwimDeliveryWorkout, observations: Sequence[SwimObservation],
    native_steps: Sequence[Mapping], lap_indices: Sequence[int | None],
) -> SwimSeriesFact:
    """Use proven native step boundaries and leave the unindexed suffix unresolved."""
    expected = _garmin_indices(native_steps)
    indices = list(lap_indices)
    while indices and indices[-1] is None:
        indices.pop()
    groups = [(key, len(list(group))) for key, group in groupby(indices)]
    if (len(observations) != len(lap_indices) or len(expected) != len(planned.steps)
            or [key for key, _ in groups] != expected[:len(groups)]):
        return _series_fact([SwimStepFact(step) for step in planned.steps], len(observations))

    # An adjacent native repeat can have the same index as the last recorded
    # group. Its lengths alone cannot tell how many repetitions ran.
    if groups and len(groups) < len(expected) and groups[-1][0] == expected[len(groups)]:
        groups.pop()

    cursor = 0
    matches = []
    for step, (_, size) in zip(planned.steps[:len(groups)], groups, strict=True):
        actual = observations[cursor:cursor + size]
        if step.distance_meters and all(
            _measurement(row.distance_meters) and row.distance_meters > 0
            and row.distance_meters % planned.pool_length_meters == 0 for row in actual
        ):
            matches.append(_match_step(step, observations, cursor, cursor + size))
        elif not step.distance_meters and all(row.rest_seconds is not None for row in actual):
            matches.append(_match_step(step, observations, cursor, cursor + size))
        else:
            matches.append(SwimStepFact(step))
        cursor += size
    matches.extend(SwimStepFact(step) for step in planned.steps[len(groups):])
    unassigned = len(observations) - sum(len(match.observation_indices) for match in matches)
    return _series_fact(matches, unassigned)


def swim_observations(
    rows: list, *, source: str,
) -> tuple[SwimObservation, ...]:
    """Keep only separate, source-observed clocks for this comparison."""
    observations = []
    for raw in rows:
        row = raw if isinstance(raw, Mapping) else {}
        active_key = "recorded_moving_time" if source == "garmin" else "moving_time"
        elapsed_key = "recorded_elapsed_time" if source == "garmin" else "elapsed_time"
        distance = _observed(row.get("distance_meters"))
        elapsed = _observed(row.get(elapsed_key))
        active = _observed(row.get(active_key), elapsed)
        rest = None
        if distance == 0 and (active == 0 or (
            row.get("intensity_type") == "rest" and row.get(active_key) is None
        )):
            rest = elapsed
        observations.append(SwimObservation(distance, active, rest, elapsed))
    return tuple(observations)
