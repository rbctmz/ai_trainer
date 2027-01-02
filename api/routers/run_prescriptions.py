"""Selected-store run prescriptions. No scheduling or provider delivery."""

import json
import sqlite3
from typing import Annotated, Any, Awaitable, Callable
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Path, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import AfterValidator

from api.deps import get_database
from api.run_prescription_contract import (
    RunPrescriptionConfirmRequest,
    RunPrescriptionIntervals,
    RunPrescriptionPreviewRequest,
    RunPrescriptionPreviewResponse,
    RunPrescriptionVersion,
)
from data import run_prescription_store as store
from data.database import Database
from models.run_prescription import MAX_SAFE_INTEGER, RunPrescriptionDocument
from models.run_prescription_intervals import (
    RunLabelNotSerializable,
    serialize_intervals,
)
from services import run_prescriptions


def _bounded_integer(token: str) -> object:
    # Avoid Python's integer digit limit before DTO validation. A non-JSON
    # sentinel cannot pass as a string, nullable field or valid number.
    if len(token) > len(str(MAX_SAFE_INTEGER)):
        return object()
    return int(token)


class _RunRequest(Request):
    async def json(self) -> Any:
        return json.loads(await self.body(), parse_int=_bounded_integer)


def _field(error: dict[str, Any]) -> dict[str, str]:
    # Only schema paths and indices are public. Extra keys and decoder offsets
    # are supplied by the caller, as are Pydantic's input, message and context.
    source, *parts = error["loc"]
    code = error["type"]
    if code in ("extra_forbidden", "json_invalid"):
        parts = parts[:-1]
    if parts[-1:] == ["stop"] and code.startswith("union_tag_"):
        parts.append("kind")
    if "stop" in parts:
        pos = parts.index("stop") + 1
        if parts[pos : pos + 1] in (["distance"], ["time"]):
            parts.pop(pos)
    return {"path": ".".join(map(str, parts)) or source, "code": code}


class RunRoute(APIRoute):
    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def safe(request: Request) -> Response:
            try:
                if request.query_params.keys() - {"demo"}:
                    raise HTTPException(
                        422,
                        detail={
                            "code": "run_prescription_invalid_request",
                            "fields": [{"path": "query", "code": "extra_forbidden"}],
                        },
                    )
                if request.method == "POST":
                    request = _RunRequest(request.scope, request.receive)
                return await handle(request)
            except RequestValidationError as exc:
                raise HTTPException(
                    422,
                    detail={
                        "code": "run_prescription_invalid_request",
                        "fields": [_field(e) for e in exc.errors()],
                    },
                ) from exc
            except store.RunPrescriptionError as exc:
                detail = {"code": exc.code}
                if exc.operation:
                    detail["operation"] = exc.operation
                raise HTTPException(exc.status, detail=detail) from exc
            except RunLabelNotSerializable as exc:
                raise HTTPException(
                    422, detail={"code": "run_label_not_serializable"}
                ) from exc
            except sqlite3.Error as exc:
                # The selected database may fail to initialize before entering the store.
                raise HTTPException(
                    503, detail={"code": "run_prescription_storage_unavailable"}
                ) from exc

        return safe


router = APIRouter(
    prefix="/api/run-prescriptions", tags=["run-prescriptions"], route_class=RunRoute
)
SelectedDatabase = Annotated[Database, Depends(get_database)]


@router.post("/preview", response_model=RunPrescriptionPreviewResponse)
def preview(
    request: RunPrescriptionPreviewRequest, db: SelectedDatabase
) -> dict[str, Any]:
    return run_prescriptions.create_preview(
        db,
        request.document.model_dump(mode="json"),
        base_revision=request.base_revision,
        validate_response=RunPrescriptionPreviewResponse.validate_response,
    )


@router.post("/confirm", response_model=RunPrescriptionVersion)
def confirm(
    request: RunPrescriptionConfirmRequest, db: SelectedDatabase
) -> dict[str, Any]:
    return run_prescriptions.confirm_preview(
        db,
        str(request.preview_id),
        validate_response=RunPrescriptionVersion.validate_response,
    )


def _safe_revision(value: str) -> str:
    if int(value) > MAX_SAFE_INTEGER:
        raise ValueError("revision out of range")
    return value


Revision = Annotated[
    str,
    Path(pattern=r"^[1-9][0-9]*$", max_length=len(str(MAX_SAFE_INTEGER))),
    AfterValidator(_safe_revision),
]


def _version(id: UUID, revision: Revision, db: SelectedDatabase) -> dict[str, Any]:
    return store.get_version(db, str(id), revision=int(revision))


Version = Annotated[dict[str, Any], Depends(_version)]


@router.get("/{id}/versions/{revision}", response_model=RunPrescriptionVersion)
def read_version(version: Version) -> dict[str, Any]:
    return version


@router.get(
    "/{id}/versions/{revision}/intervals", response_model=RunPrescriptionIntervals
)
def intervals(version: Version) -> dict[str, str]:
    return serialize_intervals(
        RunPrescriptionDocument.model_validate(version["document"])
    )
