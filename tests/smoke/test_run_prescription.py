"""Run v1 domain, exact JSON and typed envelopes (no HTTP)."""

import hashlib
import json

import pytest
from pydantic import ValidationError

from tests.smoke._run_prescription_fixture import ID, MAX, document

pytestmark = pytest.mark.smoke


def test_estimate_is_metadata():
    from models.run_prescription import RunPrescriptionDocument

    hashes = set()
    for seconds in (270, 360, None):
        payload = document(seconds)
        payload["title"] = "Бег"
        model = RunPrescriptionDocument.model_validate(payload)
        assert model.model_dump(mode="json") == payload
        expected = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
        assert model.fingerprint() == hashlib.sha256(expected.encode()).hexdigest()
        hashes.add(model.fingerprint())
        assert [step.stop.unit for step in model.steps] == list("smsmsms")
        assert [step.stop.value for step in model.steps] == [600, 1000, 120, 1000, 120, 1000, 300]
    assert len(hashes) == 3


def test_single_step_and_empty_steps():
    from models.run_prescription import RunPrescriptionDocument

    doc = document()
    doc["steps"] = doc["steps"][:1]
    expected = RunPrescriptionDocument.model_validate(doc)
    del doc["steps"][0]["estimated_duration"]
    assert RunPrescriptionDocument.model_validate(doc) == expected
    with pytest.raises(ValidationError):
        RunPrescriptionDocument.model_validate({**doc, "steps": []})


@pytest.mark.parametrize(
    "value", [True, False, 0, -1, 1.0, 285.4, "1", float("nan"), float("inf"), MAX + 1]
)
@pytest.mark.parametrize(
    "path", ["stop.value", "target.fast", "target.slow", "repeat_index", "estimated_duration.seconds"]
)
def test_strict_positive_fields(path, value):
    from models.run_prescription import RunPrescriptionDocument

    doc = document(270)
    step = doc["steps"][1]
    step["target"].update(fast=1, slow=MAX)
    parent = step
    *keys, field = path.split(".")
    for key in keys:
        parent = parent[key]
    parent[field] = MAX
    RunPrescriptionDocument.model_validate(doc)
    parent[field] = value
    with pytest.raises(ValidationError):
        RunPrescriptionDocument.model_validate(doc)


@pytest.mark.parametrize(
    "fields",
    [
        {"name": "  "},
        {"name": "x\ny"},
        {"name": "x\r"},
        {"name": "x\u2028y"},
        {"id": "bad"},
        {"id": document()["steps"][0]["id"]},
        {"duration_seconds": 300},
        {"stop": None},
        {"target": None},
        {"stop": {"kind": "distance", "unit": "km", "value": 1}},
        {"stop": {"kind": "time", "unit": "m", "value": 1}},
        {"stop": {"kind": "distance", "unit": "m", "value": 1, "seconds": 2}},
        {"target": {"type": "pace", "fast": 300, "slow": 290, "unit": "seconds_per_km"}},
        {"estimated_duration": {"seconds": 3, "source": "guess"}},
    ],
)
def test_bad_step(fields):
    from models.run_prescription import RunPrescriptionDocument

    doc = document()
    doc["steps"][1].update(fields)
    with pytest.raises(ValidationError):
        RunPrescriptionDocument.model_validate(doc)


def test_envelopes():
    from api.run_prescription_contract import (
        RunPrescriptionPreviewRequest,
        RunPrescriptionConfirmRequest,
    )

    for bad in (
        {"schema_version": True},
        {"schema_version": 1.0},
        {"sport": "swim"},
        {"title": ""},
        {"title": "a\nb"},
        {"db_path": "/x"},
    ):
        with pytest.raises(ValidationError):
            RunPrescriptionPreviewRequest(document={**document(), **bad}, base_revision=0)
    RunPrescriptionPreviewRequest(document=document(), base_revision=MAX - 1)
    for bad in (MAX, -1, False, 1.0, "0"):
        with pytest.raises(ValidationError):
            RunPrescriptionPreviewRequest(document=document(), base_revision=bad)
    RunPrescriptionConfirmRequest(preview_id=ID, confirm=True)
    for extra in ({"document": document()}, {"confirm": 1}, {"confirm": False}, {"confirm": "true"}):
        with pytest.raises(ValidationError):
            RunPrescriptionConfirmRequest(**{"preview_id": ID, "confirm": True, **extra})
