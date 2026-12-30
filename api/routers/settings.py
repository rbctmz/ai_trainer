"""FastAPI contract for athlete settings and manual thresholds.

GET/PUT /api/settings/briefing — issue #235 briefing frequency (daily vs
conflicts-only /today rendering). Persisted via the generic user_settings
key/value table; demo isolation follows the same ``?demo=1`` -> isolated DB
routing as every other endpoint (api/deps.py::get_database).
"""

from __future__ import annotations

import json
from typing import Annotated, Any, Literal, TypeVar
import uuid

from fastapi import APIRouter, Depends, HTTPException, Path, Request
from pydantic import BaseModel, ConfigDict, Field

from api.briefing_settings import get_briefing_frequency, set_briefing_frequency
from api.deps import get_database
from api.lthr_estimates import apply_lthr_estimate, read_lthr_estimates
from api.thresholds import change_threshold, reject_threshold
from data.database import Database
from data.threshold_override_store import DISCIPLINES, FIELD_RANGES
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


class SetLthrThresholdRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: int = Field(
        strict=True, ge=FIELD_RANGES["lthr"][0], le=FIELD_RANGES["lthr"][1]
    )


class ApplyLthrEstimateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    token: str = Field(strict=True, min_length=64, max_length=64, pattern="^[0-9a-f]{64}$")


def _media_type(request: Request) -> str:
    return request.headers.get("content-type", "").split(";", 1)[0].strip().lower()


async def _request_body(request: Request) -> bytes:
    # Default FastAPI validation echoes submitted values in 422 responses.
    # Parse only in these routes so malformed JSON also gets a safe audit event.
    return await request.body()


def _threshold_body(model: type[BaseModel]) -> dict[str, Any]:
    return {
        "requestBody": {
            "required": True,
            "content": {"application/json": {"schema": model.model_json_schema()}},
        }
    }


def _single_field(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    # The normal JSON decoder silently keeps the last of duplicate keys.
    if len(pairs) != 1:
        raise ValueError("Expected one field")
    return dict(pairs)


_Payload = TypeVar("_Payload", bound=BaseModel)


def _threshold_payload(request: Request, body: bytes, model: type[_Payload]) -> _Payload | None:
    if _media_type(request) != "application/json":
        return None
    try:
        raw = json.loads(body.decode("utf-8"), object_pairs_hook=_single_field)
        return model.model_validate(raw)
    except (ValueError, RecursionError):
        return None


def _put_threshold(
    db: Database, request: Request, body: bytes, field: Literal["ftp", "lthr"], sport: str,
) -> dict[str, Any]:
    model = SetFtpThresholdRequest if field == "ftp" else SetLthrThresholdRequest
    payload = _threshold_payload(request, body, model)
    if sport not in DISCIPLINES or payload is None:
        reject_threshold(db, field, sport, "set")
        message = "Проверьте значение FTP." if field == "ftp" else "Проверьте дисциплину и порог ЧСС."
        raise HTTPException(422, message)
    return change_threshold(db, field, sport, value=payload.value)


def _reset_threshold(
    db: Database, request: Request, body: bytes, field: Literal["ftp", "lthr"], sport: str,
) -> dict[str, Any]:
    if sport not in DISCIPLINES or body or _media_type(request) not in {"", "application/json"}:
        reject_threshold(db, field, sport, "reset")
        if sport not in DISCIPLINES:
            raise HTTPException(422, "Проверьте дисциплину.")
        label = "FTP" if field == "ftp" else "порога ЧСС"
        raise HTTPException(422, f"Для сброса {label} не нужно передавать данные.")
    return change_threshold(db, field, sport, value=None)


@router.put("/thresholds/ftp", openapi_extra=_threshold_body(SetFtpThresholdRequest))
def put_ftp(
    request: Request,
    body: bytes = Depends(_request_body),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    return _put_threshold(db, request, body, "ftp", "bike")


@router.post("/thresholds/ftp/reset")
def reset_ftp(
    request: Request,
    body: bytes = Depends(_request_body),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    return _reset_threshold(db, request, body, "ftp", "bike")


# Document the closed set but validate in the handler for redacted errors.
LthrSport = Annotated[str, Path(json_schema_extra={"enum": list(DISCIPLINES)})]


@router.get("/thresholds/lthr/estimates")
def get_lthr_estimates(
    demo: bool = False,
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    return read_lthr_estimates(db, demo=demo)


@router.post(
    "/thresholds/lthr/{sport}/apply-estimate",
    openapi_extra=_threshold_body(ApplyLthrEstimateRequest),
)
def post_lthr_estimate(
    sport: LthrSport,
    request: Request,
    demo: bool = False,
    body: bytes = Depends(_request_body),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    payload = _threshold_payload(request, body, ApplyLthrEstimateRequest)
    if sport not in DISCIPLINES or payload is None:
        reject_threshold(db, "lthr", sport, "estimate")
        raise HTTPException(422, "Проверьте дисциплину и подтверждение оценки.")
    result = apply_lthr_estimate(db, sport, payload.token, demo=demo)
    if result is None:
        raise HTTPException(409, "Оценка устарела. Обновите данные и проверьте порог ещё раз.")
    return result


@router.put("/thresholds/lthr/{sport}", openapi_extra=_threshold_body(SetLthrThresholdRequest))
def put_lthr(
    sport: LthrSport,
    request: Request,
    body: bytes = Depends(_request_body),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    return _put_threshold(db, request, body, "lthr", sport)


@router.post("/thresholds/lthr/{sport}/reset")
def reset_lthr(
    sport: LthrSport,
    request: Request,
    body: bytes = Depends(_request_body),
    db: Database = Depends(get_database),
) -> dict[str, Any]:
    return _reset_threshold(db, request, body, "lthr", sport)


__all__ = [
    "router",
    "SetFtpThresholdRequest",
    "put_ftp",
    "reset_ftp",
    "SetLthrThresholdRequest",
    "ApplyLthrEstimateRequest",
    "get_lthr_estimates",
    "post_lthr_estimate",
    "put_lthr",
    "reset_lthr",
    "BriefingFrequencyRequest",
    "BriefingFrequencyResponse",
    "get_briefing_settings",
    "put_briefing_settings",
]
