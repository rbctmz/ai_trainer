"""Provider-independent source/draft operations; callers supply a trusted actor."""

from typing import Any, Callable
from data import swim_import_reparse, swim_import_store as store
from models.swim_import import (
    CaptureSource, ParseDraft, PatchDraft, PrepareDraft, SwimImportLifecycleRequest,
    SwimImportReparseRequest, SwimImportReparseConfirmRequest,
)


def capture_source(db: Any, request: CaptureSource) -> dict[str, Any]:
    return store.capture(db, request)


def parse_draft(
    db: Any, import_id: str, request: ParseDraft, *, actor: store.Actor, series_answer: str | dict[str, str] = "",
) -> dict[str, Any]:
    return store.parse(db, import_id, request, actor=actor, series_answer=series_answer)


def patch_draft(
    db: Any, import_id: str, request: PatchDraft, *, actor: store.Actor
) -> dict[str, Any]:
    return store.patch(db, import_id, request, actor=actor)


def prepare_preview(db: Any, import_id: str, request: PrepareDraft) -> dict[str, Any]:
    return store.prepare(db, import_id, request)


def change_state(db: Any, import_id: str, request: SwimImportLifecycleRequest) -> dict[str, Any]:
    return store.transition(db, import_id, request)


def reparse_draft(
    db: Any, import_id: str, request: SwimImportReparseRequest,
    generate: Callable[[list[dict[str, str]]], dict[str, Any]],
) -> dict[str, Any]:
    return swim_import_reparse.propose(db, import_id, request, generate)


def confirm_reparse(
    db: Any, import_id: str, request: SwimImportReparseConfirmRequest,
) -> dict[str, Any]:
    return swim_import_reparse.confirm(db, import_id, request)
