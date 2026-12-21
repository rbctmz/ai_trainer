"""Short-lived, source-bound Coach proposals isolated from durable draft history."""

from __future__ import annotations

from datetime import timedelta
import json
import sqlite3
from typing import Any, Callable
from uuid import uuid4

from data import swim_import_store as store
from data.swim_import_store import SwimImportError
from data.swim_program_store import _instant
from models.swim_import import SwimImportReparseConfirmRequest, SwimImportReparseRequest
from models.swim_program import canonical_json

_TTL = timedelta(minutes=30)


def _receipt(row: sqlite3.Row, *, private: bool = False) -> dict[str, Any]:
    if row["result_json"] is None:
        raise SwimImportError("reparse_pending")
    try:
        value = json.loads(row["result_json"])
        if (
            store._hash([row["command_hash"], row["user_message"], value]) != row["result_hash"]
            or value["import_id"] != row["import_id"]
            or value["revision"] != row["draft_revision"]
            or value["chat_id"] != row["chat_id"]
            or value["candidate_id"] != row["candidate_id"]
        ):
            raise ValueError("invalid proposal binding")
        if not private:
            value.pop("swim_rounds", None)
        return value
    except (ValueError, KeyError, TypeError) as exc:
        raise SwimImportError("corrupt", 503) from exc


def _history(
    conn: sqlite3.Connection, import_id: str, revision: int, chat_id: str,
) -> list[dict[str, str]]:
    rows = conn.execute(
        """SELECT * FROM swim_import_reparses WHERE import_id=? AND draft_revision=?
        AND chat_id=? ORDER BY rowid DESC LIMIT 8""",
        (import_id, revision, chat_id),
    ).fetchall()
    if not rows or rows[0]["candidate_id"] is not None:
        raise SwimImportError("stale_candidate")
    history = []
    for row in reversed(rows):
        result = _receipt(row, private=True)
        history.append({"role": "user", "content": row["user_message"]})
        history.append({"role": "assistant", "content": result["message"]})
    # Only the latest verified receipt in this conversation may supply state.
    if "swim_rounds" in result:
        history[-1]["swim_rounds"] = result["swim_rounds"]
    return history


def propose(
    db: Any,
    import_id: str,
    request: SwimImportReparseRequest,
    generate: Callable[[list[dict[str, str]]], dict[str, Any]],
) -> dict[str, Any]:
    """Reserve idempotently, release the writer for AI, then check the revision again."""
    request_id = str(request.request_id)
    digest = store._hash(request.model_dump(mode="json"))
    revision = request.expected_revision
    chat_id = str(request.chat_id or uuid4())
    with store._connection(db, write=True) as conn:
        draft = store._active(conn, import_id, revision)
        if draft["document"] is None:
            raise SwimImportError("not_parsed")
        now = _instant(None)
        conn.execute("DELETE FROM swim_import_reparses WHERE expires_at<=?", (now.isoformat(),))
        previous = conn.execute(
            "SELECT * FROM swim_import_reparses WHERE request_id=?", (request_id,),
        ).fetchone()
        if previous is not None:
            if previous["import_id"] != import_id or previous["command_hash"] != digest:
                raise SwimImportError("request_conflict")
            return _receipt(previous)
        history = _history(conn, import_id, revision, chat_id) if request.chat_id else []
        expires = (now + _TTL).isoformat()
        conn.execute(
            """INSERT INTO swim_import_reparses
            (request_id,command_hash,import_id,draft_revision,chat_id,user_message,expires_at)
            VALUES (?,?,?,?,?,?,?)""",
            (request_id, digest, import_id, revision, chat_id, request.message, expires),
        )
    # A reset/late response must not complete a different reservation.
    reservation = (request_id, import_id, chat_id, expires)
    pending = "request_id=? AND import_id=? AND chat_id=? AND expires_at=? AND result_json IS NULL"
    try:
        result = generate(history)
        candidate_id = str(uuid4()) if result["document"] is not None else None
        response = {
            "import_id": import_id, "revision": revision, "chat_id": chat_id,
            "candidate_id": candidate_id, **result,
        }
        with store._connection(db, write=True) as conn:
            store._active(conn, import_id, revision)
            if _instant(None).isoformat() >= expires:
                raise SwimImportError("reparse_expired", 410)
            updated = conn.execute(
                f"""UPDATE swim_import_reparses SET candidate_id=?, result_json=?, result_hash=?
                WHERE {pending}""",
                (candidate_id, canonical_json(response), store._hash([digest, request.message, response]),
                 *reservation),
            )
            if updated.rowcount != 1:
                raise SwimImportError("stale_candidate")
        response.pop("swim_rounds", None)
        return response
    except Exception:
        with store._connection(db, write=True) as conn:
            conn.execute(f"DELETE FROM swim_import_reparses WHERE {pending}", reservation)
        raise


def confirm(
    db: Any, import_id: str, request: SwimImportReparseConfirmRequest,
) -> dict[str, Any]:
    """Apply the exact displayed proposal once. No user-provided document is accepted."""
    with store._connection(db, write=True) as conn:
        replay = store._replay(conn, import_id, request, "user")
        if replay is not None:
            return replay
        current = store._active(conn, import_id, request.expected_revision)
        row = conn.execute(
            "SELECT * FROM swim_import_reparses WHERE candidate_id=?",
            (str(request.candidate_id),),
        ).fetchone()
        if row is None or row["import_id"] != import_id or row["draft_revision"] != current["revision"]:
            raise SwimImportError("stale_candidate")
        if _instant(None).isoformat() >= row["expires_at"]:
            raise SwimImportError("reparse_expired", 410)
        proposal = _receipt(row)
        return store._append(
            conn, import_id, current["revision"] + 1, request, "user", proposal["document"], [],
        )
