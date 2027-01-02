"""Run write boundaries. The caller supplies the public response codec."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from data import run_prescription_store as store
from services.snapshot_runtime import backup_operation

if TYPE_CHECKING:
    from data.database import Database


def create_preview(
    db: Database,
    payload: dict[str, Any],
    *,
    base_revision: int,
    validate_response: store.ValidateResponse,
    clock: store.Clock | None = None,
) -> dict[str, Any]:
    with backup_operation(db, "run_prescription_preview"):
        return store.create_preview(
            db, payload, base_revision=base_revision, validate_response=validate_response, clock=clock
        )


def confirm_preview(
    db: Database,
    preview_id: str,
    *,
    validate_response: store.ValidateResponse,
    clock: store.Clock | None = None,
) -> dict[str, Any]:
    with backup_operation(db, "run_prescription_confirm"):
        return store.confirm_preview(db, preview_id, validate_response=validate_response, clock=clock)
