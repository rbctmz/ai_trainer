"""Transactional SQLite storage for standalone run prescriptions."""

from __future__ import annotations

from contextlib import contextmanager, suppress
from datetime import datetime, timedelta, timezone
from hashlib import sha256
import sqlite3
from typing import TYPE_CHECKING, Any, Callable, Iterator
from uuid import UUID, uuid4

from pydantic import TypeAdapter

from models.run_prescription import (
    BaseRevision,
    MAX_SAFE_INTEGER,
    Positive,
    RunPrescriptionDocument,
    canonical_json,
)
from services import snapshot_runtime

if TYPE_CHECKING:
    from data.database import Database

Clock = Callable[[], datetime]
ValidateResponse = Callable[[dict[str, Any]], None]
_TTL = timedelta(hours=24)
_BASE = TypeAdapter(BaseRevision)
_REVISION = TypeAdapter(Positive)
_ID = TypeAdapter(UUID)


class RunPrescriptionError(ValueError):
    def __init__(self, reason: str, status: int, *, operation: str | None = None):
        self.code = f"run_prescription_{reason}"
        self.status = status
        self.operation = operation
        super().__init__(self.code)


def initialize(conn: sqlite3.Connection) -> None:
    """Add the two run tables inside the caller's initialization boundary."""
    conn.execute("""CREATE TABLE IF NOT EXISTS run_prescription_previews (
        preview_id TEXT PRIMARY KEY NOT NULL, prescription_id TEXT NOT NULL,
        base_revision INTEGER NOT NULL CHECK(typeof(base_revision)='integer' AND base_revision>=0),
        document_json TEXT NOT NULL, fingerprint TEXT NOT NULL, preview_digest TEXT NOT NULL,
        created_at TEXT NOT NULL, expires_at TEXT NOT NULL,
        applied_revision INTEGER, applied_at TEXT,
        CHECK ((applied_revision IS NULL AND applied_at IS NULL) OR
               (typeof(applied_revision)='integer' AND applied_revision>0 AND applied_at IS NOT NULL))
    )""")
    conn.execute("""CREATE TABLE IF NOT EXISTS run_prescription_versions (
        prescription_id TEXT NOT NULL,
        revision INTEGER NOT NULL CHECK(typeof(revision)='integer' AND revision>0),
        preview_id TEXT NOT NULL UNIQUE, document_json TEXT NOT NULL,
        fingerprint TEXT NOT NULL, confirmed_at TEXT NOT NULL,
        PRIMARY KEY(prescription_id, revision)
    )""")
    conn.execute("""CREATE INDEX IF NOT EXISTS run_prescription_pending_expiry
        ON run_prescription_previews(expires_at,preview_id) WHERE applied_revision IS NULL""")


@contextmanager
def _transaction(db: Database, operation: str | None = None) -> Iterator[sqlite3.Connection]:
    """Use a fresh connection. Only actual mutations commit and mark the store."""
    try:
        conn = db._connect()
    except sqlite3.Error as exc:
        raise RunPrescriptionError("storage_unavailable", 503) from exc
    committed = False
    completed = False
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("BEGIN IMMEDIATE" if operation else "BEGIN")
        yield conn
        if operation and conn.total_changes:
            try:
                conn.commit()
            except Exception as exc:
                raise RunPrescriptionError("commit_outcome_unknown", 503, operation=operation) from exc
            committed = True
        completed = True
    except sqlite3.Error as exc:
        raise RunPrescriptionError("storage_unavailable", 503) from exc
    finally:
        # Cleanup must not hide an earlier error or imply that a commit was undone.
        if not completed:
            with suppress(sqlite3.Error):
                if conn.in_transaction:
                    conn.rollback()
        try:
            conn.close()
        except Exception as exc:
            if committed:
                raise RunPrescriptionError("commit_outcome_unknown", 503, operation=operation) from exc
            if completed:
                raise RunPrescriptionError("storage_unavailable", 503) from exc
        finally:
            if committed:
                snapshot_runtime.mark_committed(db)


def _now(clock: Clock | None) -> datetime:
    instant = clock() if clock is not None else datetime.now(timezone.utc)
    if instant.utcoffset() is None:
        raise ValueError("timezone-aware clock required")
    return instant.astimezone(timezone.utc)


def _timestamp(instant: datetime) -> str:
    # Fixed width keeps SQLite text order identical to instant order.
    return instant.isoformat(timespec="microseconds")


def _parse(text: str) -> datetime:
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo != timezone.utc or _timestamp(parsed) != text:
        raise ValueError("invalid stored UTC timestamp")
    return parsed


_FROZEN = (
    "preview_id",
    "prescription_id",
    "base_revision",
    "document_json",
    "fingerprint",
    "created_at",
    "expires_at",
)


def _digest(row: sqlite3.Row | dict[str, Any]) -> str:
    payload = {"protocol": 1, **{key: row[key] for key in _FROZEN}}
    return sha256(canonical_json(payload).encode("utf-8")).hexdigest()


def _validated(row: sqlite3.Row) -> RunPrescriptionDocument:
    """Check the frozen preview and its marker before interpreting its state."""
    try:
        doc = RunPrescriptionDocument.model_validate_json(row["document_json"])
        base = _BASE.validate_python(row["base_revision"])
        token = UUID(row["preview_id"])
        created, expiry = _parse(row["created_at"]), _parse(row["expires_at"])
        revision, applied = row["applied_revision"], row["applied_at"]
        if (
            token.version != 4
            or str(token) != row["preview_id"]
            or str(doc.id) != row["prescription_id"]
            or doc.canonical() != row["document_json"]
            or doc.fingerprint() != row["fingerprint"]
            or _digest(row) != row["preview_digest"]
            or expiry != created + _TTL
            or (revision is None) != (applied is None)
        ):
            raise ValueError("invalid preview")
        if revision is not None and (revision != base + 1 or _parse(applied) >= expiry):
            raise ValueError("invalid receipt")
        return doc
    except (ValueError, TypeError, OverflowError, AttributeError) as exc:
        raise RunPrescriptionError("corrupt", 503) from exc


def _read_version(conn: sqlite3.Connection, key: str, revision: int) -> dict[str, Any]:
    version = conn.execute(
        """SELECT * FROM run_prescription_versions
        WHERE prescription_id=? AND revision=?""",
        (key, revision),
    ).fetchone()
    receipts = conn.execute(
        """SELECT * FROM run_prescription_previews
        WHERE prescription_id=? AND applied_revision=? LIMIT 2""",
        (key, revision),
    ).fetchall()
    if not version and not receipts:
        raise RunPrescriptionError("not_found", 404)
    if not version or len(receipts) != 1:
        raise RunPrescriptionError("corrupt", 503)
    receipt = receipts[0]
    doc = _validated(receipt)
    if (
        any(version[k] != receipt[k] for k in ("preview_id", "document_json", "fingerprint"))
        or version["confirmed_at"] != receipt["applied_at"]
    ):
        raise RunPrescriptionError("corrupt", 503)
    return {
        "id": key,
        "revision": revision,
        "preview_id": receipt["preview_id"],
        "document": doc.model_dump(mode="json"),
        "fingerprint": receipt["fingerprint"],
        "confirmed_at": receipt["applied_at"],
    }


def _head(conn: sqlite3.Connection, key: str) -> int:
    # A missing latest version must not free a number still held by a receipt.
    head = conn.execute(
        """SELECT COALESCE(MAX(revision),0)
        FROM run_prescription_versions WHERE prescription_id=?""",
        (key,),
    ).fetchone()[0]
    # Validate each marker before MAX can hide zero or a bad older revision.
    applied, invalid = conn.execute(
        """SELECT COALESCE(MAX(applied_revision),0),
        MAX((applied_revision IS NULL) != (applied_at IS NULL)
            OR (applied_revision IS NOT NULL AND
                (typeof(applied_revision) != 'integer' OR applied_revision NOT BETWEEN 1 AND ?)))
        FROM run_prescription_previews WHERE prescription_id=?""",
        (MAX_SAFE_INTEGER, key),
    ).fetchone()
    if invalid or head != applied or not 0 <= head <= MAX_SAFE_INTEGER:
        raise RunPrescriptionError("corrupt", 503)
    if head:
        _read_version(conn, key, head)
    return head


def _read_preview(conn: sqlite3.Connection, token: str) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM run_prescription_previews WHERE preview_id=?", (token,)).fetchone()
    linked = conn.execute(
        """SELECT prescription_id, revision FROM run_prescription_versions
        WHERE preview_id=?""",
        (token,),
    ).fetchone()
    if row is None:
        if linked:
            raise RunPrescriptionError("corrupt", 503)
        raise RunPrescriptionError("not_found", 404)
    _validated(row)
    if linked is None:
        if row["applied_revision"] is not None:
            raise RunPrescriptionError("corrupt", 503)
    elif tuple(linked) != (row["prescription_id"], row["applied_revision"]):
        raise RunPrescriptionError("corrupt", 503)
    return row


_EXPIRED = """applied_revision IS NULL AND applied_at IS NULL AND expires_at <= ?
    AND NOT EXISTS (SELECT 1 FROM run_prescription_versions v
                    WHERE v.preview_id=run_prescription_previews.preview_id)"""


def _cleanup_expired_pending(conn: sqlite3.Connection, now: str) -> None:
    rows = conn.execute(
        f"""SELECT * FROM run_prescription_previews WHERE {_EXPIRED}
        ORDER BY expires_at, preview_id LIMIT 100""",
        (now,),
    ).fetchall()
    for row in rows:
        _validated(row)
    conn.executemany(
        f"DELETE FROM run_prescription_previews WHERE {_EXPIRED} AND preview_id=?",
        [(now, row["preview_id"]) for row in rows],
    )


def _checked(result: dict[str, Any], validate_response: ValidateResponse) -> dict[str, Any]:
    try:
        validate_response(result)
    except Exception as exc:
        raise RunPrescriptionError("response_invalid", 500) from exc
    return result


def create_preview(
    db: Database,
    payload: dict[str, Any],
    *,
    base_revision: int,
    validate_response: ValidateResponse,
    clock: Clock | None = None,
) -> dict[str, Any]:
    doc = RunPrescriptionDocument.model_validate(payload)
    base = _BASE.validate_python(base_revision)
    key = str(doc.id)
    with _transaction(db, "preview") as conn:
        now = _now(clock)
        if _head(conn, key) != base:
            raise RunPrescriptionError("stale", 409)
        _cleanup_expired_pending(conn, _timestamp(now))
        row = {
            "preview_id": str(uuid4()),
            "prescription_id": key,
            "base_revision": base,
            "document_json": doc.canonical(),
            "fingerprint": doc.fingerprint(),
            "created_at": _timestamp(now),
            "expires_at": _timestamp(now + _TTL),
        }
        row["preview_digest"] = _digest(row)
        inserted = conn.execute(
            """INSERT INTO run_prescription_previews
            (preview_id,prescription_id,base_revision,document_json,fingerprint,created_at,
             expires_at,preview_digest) VALUES (:preview_id,:prescription_id,:base_revision,
             :document_json,:fingerprint,:created_at,:expires_at,:preview_digest)""",
            row,
        )
        if inserted.rowcount != 1:
            raise RunPrescriptionError("storage_unavailable", 503)
        return _checked(
            {
                "preview_id": row["preview_id"],
                "base_revision": base,
                "document": doc.model_dump(mode="json"),
                "fingerprint": row["fingerprint"],
                "expires_at": row["expires_at"],
            },
            validate_response,
        )


def confirm_preview(
    db: Database, preview_id: str, *, validate_response: ValidateResponse, clock: Clock | None = None
) -> dict[str, Any]:
    token = str(_ID.validate_python(preview_id))
    with _transaction(db, "confirm") as conn:
        row = _read_preview(conn, token)
        key = row["prescription_id"]
        revision = row["applied_revision"]
        if revision is None:
            head = _head(conn, key)
            now = _now(clock)
            if now >= _parse(row["expires_at"]):
                raise RunPrescriptionError("preview_expired", 409)
            if head != row["base_revision"]:
                raise RunPrescriptionError("stale", 409)
            revision = head + 1
            timestamp = _timestamp(now)
            inserted = conn.execute(
                """INSERT INTO run_prescription_versions
                (prescription_id,revision,preview_id,document_json,fingerprint,confirmed_at)
                VALUES (?,?,?,?,?,?)""",
                (key, revision, token, row["document_json"], row["fingerprint"], timestamp),
            )
            updated = conn.execute(
                """UPDATE run_prescription_previews SET applied_revision=?,applied_at=?
                WHERE preview_id=? AND applied_revision IS NULL AND applied_at IS NULL""",
                (revision, timestamp, token),
            )
            if inserted.rowcount != 1 or updated.rowcount != 1:
                raise RunPrescriptionError("storage_unavailable", 503)
        return _checked(_read_version(conn, key, revision), validate_response)


def get_version(db: Database, prescription_id: str, *, revision: int) -> dict[str, Any]:
    key = str(_ID.validate_python(prescription_id))
    number = _REVISION.validate_python(revision)
    with _transaction(db) as conn:
        return _read_version(conn, key, number)
