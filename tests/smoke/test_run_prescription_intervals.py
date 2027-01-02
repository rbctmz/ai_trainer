"""Offline grammar checks for the restricted run artifact, without provider calls."""

import re

import pytest

from models.run_prescription import RunPrescriptionDocument
from tests.smoke._run_prescription_fixture import document

pytestmark = pytest.mark.smoke

EXPECTED = """Synthetic run
- Warmup 600s 6:00-7:00/km Pace
- Rep A 1000mtr 4:45-5:15/km Pace
- Recovery A 120s 6:00-7:00/km Pace
- Rep B 1000mtr 4:45-5:15/km Pace
- Recovery B 120s 6:00-7:00/km Pace
- Rep C 1000mtr 4:45-5:15/km Pace
- Cooldown 300s 6:00-7:00/km Pace"""


def parse_step(line):
    match = re.fullmatch(
        r"- ([a-zA-Z ]+) (\d+)(mtr|s) (\d+):([0-5]\d)-(\d+):([0-5]\d)/km Pace", line
    )
    assert match
    name, value, unit, fm, fs, sm, ss = match.groups()
    kind, unit = ("distance", "m") if unit == "mtr" else ("time", "s")
    return name, kind, int(value), unit, int(fm) * 60 + int(fs), int(sm) * 60 + int(ss)


@pytest.mark.parametrize("estimate", [270, 360, None])
def test_mixed_clock_artifact(estimate):
    from models.run_prescription_intervals import serialize_intervals

    doc = RunPrescriptionDocument.model_validate(document(estimate))
    artifact = serialize_intervals(doc)
    assert artifact == {
        "format": "intervals_workout_text_v1",
        "type": "Run",
        "description": EXPECTED,
        "fingerprint": doc.fingerprint(),
    }
    assert [parse_step(line) for line in artifact["description"].splitlines()[1:]] == [
        (s.name, s.stop.kind, s.stop.value, s.stop.unit, s.target.fast, s.target.slow)
        for s in doc.steps
    ]


def test_single_time_step_ignores_metadata_and_preserves_cue():
    from models.run_prescription_intervals import serialize_intervals

    payload = document()
    payload.update(title="Бег", steps=payload["steps"][:1])
    payload["steps"][0].update(
        name="Лёгкий бег", estimated_duration={"seconds": 1, "source": "provided"}
    )
    payload["steps"][0]["target"].update(fast=61, slow=61)
    doc = RunPrescriptionDocument.model_validate(payload)
    assert (
        serialize_intervals(doc)["description"]
        == "Бег\n- Лёгкий бег 600s 1:01-1:01/km Pace"
    )
