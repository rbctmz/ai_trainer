"""Typed run envelopes and pure precommit checks. No route registration."""

from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, field_validator

from models.run_prescription import BaseRevision, Positive, RunPrescriptionDocument


class _Envelope(BaseModel):
    model_config = ConfigDict(extra="forbid", hide_input_in_errors=True)


class RunPrescriptionPreviewRequest(_Envelope):
    document: RunPrescriptionDocument
    base_revision: BaseRevision


class RunPrescriptionConfirmRequest(_Envelope):
    preview_id: UUID
    confirm: Literal[True]

    @field_validator("confirm", mode="before")
    @classmethod
    def explicit_confirmation(cls, value: Any) -> bool:
        if value is not True:
            raise ValueError("explicit confirmation required")
        return True


class _Response(_Envelope):
    document: RunPrescriptionDocument
    preview_id: UUID
    fingerprint: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]

    @classmethod
    def validate_response(cls, result: dict[str, Any]) -> None:
        cls.model_validate(result).model_dump_json()


class RunPrescriptionPreviewResponse(_Response):
    base_revision: BaseRevision
    expires_at: AwareDatetime


class RunPrescriptionVersion(_Response):
    id: UUID
    revision: Positive
    confirmed_at: AwareDatetime


class RunPrescriptionIntervals(_Envelope):
    format: Literal["intervals_workout_text_v1"]
    type: Literal["Run"]
    description: str
    fingerprint: Annotated[str, Field(pattern=r"^[a-f0-9]{64}$")]
