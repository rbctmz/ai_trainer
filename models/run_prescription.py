"""Run-only v1 prescriptions. Estimated duration never determines a stop."""

from __future__ import annotations

import hashlib
import json
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StrictInt,
    StrictStr,
    ValidationInfo,
    field_validator,
    model_validator,
)

MAX_SAFE_INTEGER = 2**53 - 1
Positive = Annotated[StrictInt, Field(gt=0, le=MAX_SAFE_INTEGER)]
BaseRevision = Annotated[StrictInt, Field(ge=0, lt=MAX_SAFE_INTEGER)]


def canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _label(value: str) -> str:
    if not value.strip() or value.splitlines() != [value] or "\x00" in value:
        raise ValueError("nonblank single-line label required")
    value.encode("utf-8")
    return value


Label = Annotated[StrictStr, AfterValidator(_label)]


class _Part(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True, hide_input_in_errors=True)


class TimeStop(_Part):
    kind: Literal["time"]
    value: Positive
    unit: Literal["s"]


class DistanceStop(_Part):
    kind: Literal["distance"]
    value: Positive
    unit: Literal["m"]


class PaceTarget(_Part):
    type: Literal["pace"]
    fast: Positive
    slow: Positive
    unit: Literal["seconds_per_km"]

    @field_validator("slow")
    @classmethod
    def ordered(cls, value: int, info: ValidationInfo) -> int:
        if value < info.data.get("fast", value):
            raise ValueError("slow must be at least fast")
        return value


class ProvidedEstimate(_Part):
    seconds: Positive
    source: Literal["provided"]


class RunStep(_Part):
    id: UUID
    name: Label
    segment_kind: Literal["warmup", "work", "recovery", "cooldown"]
    repeat_index: Positive | None
    stop: Annotated[TimeStop | DistanceStop, Field(discriminator="kind")]
    target: PaceTarget
    estimated_duration: ProvidedEstimate | None = None


class RunPrescriptionDocument(_Part):
    schema_version: Annotated[StrictInt, Field(ge=1, le=1)]
    id: UUID
    sport: Literal["run"]
    title: Label
    steps: Annotated[tuple[RunStep, ...], Field(min_length=1)]

    @model_validator(mode="after")
    def unique_steps(self) -> RunPrescriptionDocument:
        if len({step.id for step in self.steps}) != len(self.steps):
            raise ValueError("duplicate step id")
        return self

    def canonical(self) -> str:
        return canonical_json(self.model_dump(mode="json"))

    def fingerprint(self) -> str:
        return hashlib.sha256(self.canonical().encode("utf-8")).hexdigest()
