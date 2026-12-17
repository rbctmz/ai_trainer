"""FastAPI contract for athlete settings and manual cycling FTP.

GET/PUT /api/settings/briefing — issue #235 briefing frequency (daily vs
conflicts-only /today rendering). Persisted via the generic user_settings
key/value table; demo isolation follows the same ``?demo=1`` -> isolated DB
routing as every other endpoint (api/deps.py::get_database).
"""

from __future__ import annotations

from typing import Any, Literal
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from api.briefing_settings import get_briefing_frequency, set_briefing_frequency
from api.deps import get_database
from api.thresholds import change_ftp, reject_ftp
from data.database import Database
from data.threshold_override_store import FIELD_RANGES
from models.coach_decisions import NO_REVISIT_REQUIRED
from services.agent_log import record_agent_decision

router = APIRouter(prefix="/api/settings", tags=["settings"])


class BriefingFrequencyRequest(BaseModel):
    frequency: Literal["daily", "conflicts_only"]


class BriefingFrequencyResponse(BaseModel):
    frequency: str


@router.get("/briefing")
def get_briefing_settings(
    db: Database = Depends(get_database),
) -> BriefingFrequencyResponse:
    return BriefingFrequencyResponse(frequency=get_briefing_frequency(db))


@router.put("/briefing")
def put_briefing_settings(
    payload: BriefingFrequencyRequest,
    db: Database = Depends(get_database),
) -> BriefingFrequencyResponse:
    previous = get_briefing_frequency(db)
    frequency = set_briefing_frequency(db, payload.frequency)
    event_token = str(uuid.uuid4())
    record_agent_decision(
        db,
        decision_type="Monitor",
        reason=f"Частота брифинга: {previous} → {frequency}.",
        decision_event_id=f"settings_change:{event_token}",
        trigger="settings_change",
        trigger_source=f"settings:briefing:{event_token}",
        scope="plan",
        outcome="no_change" if previous == frequency else "applied",
        revisit_reason=NO_REVISIT_REQUIRED,
    )
    return BriefingFrequencyResponse(frequency=frequency)


class SetFtpThresholdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int = Field(
        strict=True, ge=FIELD_RANGES["ftp"][0], le=FIELD_RANGES["ftp"][1]
    )


def _media_type(request: Request) -> str:
    return request.headers.get("content-type", "").split(";", 1)[0].strip().lower()


async def _request_body(request: Request) -> bytes:
    # Default FastAPI validation echoes submitted values in 422 responses.
    # Parse only in these routes so malformed JSON also gets a safe audit event.
    return await request.body()


@router.put(
    "/thresholds/ftp",
    openapi_extra={
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": SetFtpThresholdRequest.model_json_schema()
                }
            },
        }
    },
)
def put_ftp(
    request: Request,
    body: bytes = Depends(_request_body),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    try:
        payload = SetFtpThresholdRequest.model_validate_json(body)
    except ValidationError:
        payload = None
    if payload is None or _media_type(request) != "application/json":
        reject_ftp(db, "set")
        raise HTTPException(422, "Проверьте значение FTP.")
    return change_ftp(db, value=payload.value)


@router.post("/thresholds/ftp/reset")
def reset_ftp(
    request: Request,
    body: bytes = Depends(_request_body),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    if body or _media_type(request) not in {"", "application/json"}:
        reject_ftp(db, "reset")
        raise HTTPException(422, "Для сброса FTP не нужно передавать данные.")
    return change_ftp(db, value=None)


__all__ = [
    "router",
    "SetFtpThresholdRequest",
    "put_ftp",
    "reset_ftp",
    "BriefingFrequencyRequest",
    "BriefingFrequencyResponse",
    "get_briefing_settings",
    "put_briefing_settings",
]
