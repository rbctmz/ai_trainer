"""Bounded snapshot worker, retention and durable pre-reset protection."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import time
import uuid

from config.database_paths import database_family, database_namespace_key
from services.sqlite_snapshot_core import SnapshotInspectionError, copy_sqlite, inspect_database

DEADLINE_SECONDS = 10.0
_ID = re.compile(r'^[0-9a-f]{32}$')
_RETIRED = re.compile(r'^\.retired-([0-9a-f]{32})-[0-9a-f]{32}$')


class SnapshotError(RuntimeError):
    """A stable reason suitable for API status, without paths or row values."""


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _instant(value: str) -> datetime:
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('timezone required')
    return parsed.astimezone(timezone.utc)


def _status(state: str, reason: str | None = None, previous: dict | None = None) -> dict:
    previous = previous or {}
    return {'state': state, 'reason_code': reason,
            'last_checked_at': _now().isoformat(),
            'last_snapshot_at': previous.get('last_snapshot_at'),
            'last_snapshot_id': previous.get('last_snapshot_id')}


def _json_bytes(value: dict) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(',', ':'), ensure_ascii=True).encode()


def _generation(fingerprint: dict) -> str:
    return hashlib.sha256(_json_bytes(fingerprint)).hexdigest()


def _hash(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open('rb') as file:
        for chunk in iter(lambda: file.read(1024*1024), b''):
            digest.update(chunk)
    return digest.hexdigest()


def _regular(path: Path) -> None:
    info = path.lstat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise SnapshotError('backup_identity_unknown')


def _database_file(path: Path) -> None:
    _regular(path)
    for member in database_family(path):
        if member.exists() or member.is_symlink():
            _regular(member)


def _private_directory(path: Path) -> bool:
    try:
        path.mkdir(mode=0o700)
        created = True
    except FileExistsError:
        created = False
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode):
        raise SnapshotError('backup_identity_unknown')
    if os.name == 'posix' and (info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077):
        raise SnapshotError('backup_identity_unknown')
    return created


def _source_namespace(source: Path) -> str:
    # Use the filesystem's actual entry spellings. Casefold/NFC would merge
    # distinct files on Linux; raw caller spelling would split native aliases.
    canonical = Path(source.anchor)
    for part in source.parts[1:]:
        target = canonical / part
        wanted = target.stat()
        with os.scandir(canonical) as entries:
            actual = next((entry.name for entry in entries
                           if entry.stat(follow_symlinks=False).st_ino == wanted.st_ino and
                           entry.stat(follow_symlinks=False).st_dev == wanted.st_dev), None)
        if actual is None:
            raise SnapshotError('backup_identity_unknown')
        canonical = canonical / actual
    return hashlib.sha256(os.path.normcase(str(canonical)).encode()).hexdigest()


def _paths(source: str | Path, root: str | Path) -> tuple[Path, Path, str]:
    source, root = Path(source), Path(root)
    if not source.is_absolute() or not root.is_absolute():
        raise SnapshotError('backup_identity_unknown')
    _database_file(source)
    # Reject linked endpoints and aliases through existing parents. The caller
    # supplies the canonical selected path, as the ordinary path resolver does.
    for path in (source, root):
        if any(parent.is_symlink() for parent in (path, *path.parents)):
            raise SnapshotError('backup_identity_unknown')
    source, root = source.resolve(strict=True), root.resolve()
    if any((parent / '.git').exists() or (parent / '.git').is_symlink() for parent in (root, *root.parents)):
        raise SnapshotError('backup_identity_unknown')
    if root == source or source.is_relative_to(root):
        raise SnapshotError('backup_identity_unknown')
    for member in database_family(source):
        if database_namespace_key(root) == database_namespace_key(member):
            raise SnapshotError('backup_identity_unknown')
    identity = _source_namespace(source)
    return source, root, identity


def _fsync_directory(path: Path) -> None:
    if os.name == 'nt':
        return  # Native Windows durability requires separate acceptance.
    descriptor = os.open(path, os.O_RDONLY | getattr(os, 'O_DIRECTORY', 0))
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write_json(path: Path, value: dict, *, replace: bool = False) -> None:
    if path.exists() or path.is_symlink():
        _regular(path)
        if not replace:
            raise SnapshotError('backup_identity_unknown')
    descriptor, raw = tempfile.mkstemp(prefix='.json-', dir=path.parent)
    temporary = Path(raw)
    try:
        with os.fdopen(descriptor, 'wb') as file:
            os.fchmod(file.fileno(), 0o600)
            file.write(_json_bytes(value))
            file.flush()
            os.fsync(file.fileno())
        if replace:
            os.replace(temporary, path)
        else:
            os.link(temporary, path)
        _fsync_directory(path.parent)
    finally:
        temporary.unlink(missing_ok=True)


@contextmanager
def namespace_lock(directory: Path, *, deadline: float | None = None):
    """OS-owned advisory lock, including independent callers/worker processes."""
    path = directory / 'lock'
    if path.exists() or path.is_symlink():
        _regular(path)
    descriptor = os.open(path, os.O_RDWR | os.O_CREAT | getattr(os, 'O_NOFOLLOW', 0), 0o600)
    try:
        _regular(path)
        if os.name == 'posix':
            import fcntl
            while True:
                try:
                    fcntl.flock(descriptor, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise SnapshotError('backup_busy')
                    time.sleep(.02)
        elif os.name == 'nt':
            import msvcrt
            if os.fstat(descriptor).st_size == 0:
                os.write(descriptor, b'0')
            while True:
                try:
                    os.lseek(descriptor, 0, os.SEEK_SET)
                    msvcrt.locking(descriptor, msvcrt.LK_NBLCK, 1)
                    break
                except OSError:
                    if deadline is not None and time.monotonic() >= deadline:
                        raise SnapshotError('backup_busy')
                    time.sleep(.02)
        else:
            raise SnapshotError('backup_identity_unknown')
        yield
    finally:
        os.close(descriptor)  # OS releases the lock on normal exit or kill.


def _read_json(path: Path) -> dict:
    _regular(path)
    value = json.loads(path.read_text())
    if not isinstance(value, dict):
        raise SnapshotError('backup_integrity_failed')
    return value


def _load_state(path: Path, *, has_history: bool) -> tuple[dict, dict, bool]:
    """Recover health separately from reset-pin certainty; never infer lost pins.

    Identity refusals still propagate. Only corrupt metadata content is repaired.
    The sticky unknown flag must prohibit pruning until explicit operator repair.
    """
    if not path.exists() and not path.is_symlink():
        return {}, {}, has_history
    try:
        old = _read_json(path)
    except (ValueError, UnicodeError):
        return {}, {}, True
    except SnapshotError as exc:
        if str(exc) != 'backup_integrity_failed':
            raise
        return {}, {}, True
    pins = old.get('reset_pins')
    unknown = old.get('reset_pins_unknown', False)
    if not isinstance(pins, dict):
        return old, {}, True
    try:
        valid = all(_ID.fullmatch(key) and _instant(value) for key, value in pins.items())
    except (ValueError, TypeError, AttributeError):
        valid = False
    return old, pins, unknown is not False or not valid


def _latest(directory: Path, namespace: str) -> tuple[dict | None, dict | None]:
    candidates = []
    for item in directory.iterdir():
        if not _ID.fullmatch(item.name):
            continue  # Do not adopt, delete or read unknown/temp artifacts.
        if item.is_symlink() or not item.is_dir():
            raise SnapshotError('backup_identity_unknown')
        try:
            manifest = _read_json(item / 'manifest.json')
            if manifest.get('version') != 1 or manifest.get('source_namespace') != namespace or manifest.get('snapshot_id') != item.name:
                continue
            candidates.append((manifest['created_at_utc'], item, manifest))
        except (OSError, ValueError, KeyError):
            continue
    for _, item, manifest in sorted(candidates, reverse=True):
        try:
            db = item / 'snapshot.db'
            _database_file(db)
            fingerprint = inspect_database(db)
            if _hash(db) != manifest['sha256'] or db.stat().st_size != manifest['size']:
                continue
            if _generation(fingerprint) != manifest['source_generation'] or fingerprint != manifest['fingerprint']:
                continue
            return manifest, fingerprint
        except (OSError, ValueError, KeyError, SnapshotInspectionError):
            continue
    return None, None


def _remove_retired(item: Path, namespace: str, keep: set[str]) -> None:
    """Resume an authorized discard; keep its original manifest until last.

    A kill can leave SQLite family members absent. It cannot erase the ownership
    manifest while data remains. Unknown/foreign directories stay untouched;
    an empty shell after the last unlink is harmless and is not adopted.
    """
    match = _RETIRED.fullmatch(item.name)
    if match is None:
        return
    _private_directory(item)
    path = item / 'manifest.json'
    if not path.exists() and not path.is_symlink():
        return  # Unknown or empty shell: never infer deletion ownership.
    manifest = _read_json(path)
    key = match[1]
    if (manifest.get('version') != 1 or manifest.get('source_namespace') != namespace or
            manifest.get('snapshot_id') != key or key in keep):
        return
    fingerprint = manifest['fingerprint']
    if (not isinstance(fingerprint, dict) or manifest.get('integrity_check') != 'ok' or
            _generation(fingerprint) != manifest['source_generation'] or
            not re.fullmatch('[0-9a-f]{64}', manifest['sha256'])):
        raise ValueError('invalid retired manifest')
    _instant(manifest['created_at_utc'])
    db = item / 'snapshot.db'
    family = database_family(db)
    allowed = {'manifest.json', *(member.name for member in family)}
    for member in item.iterdir():
        if member.name not in allowed:
            raise ValueError('unrecognized retired contents')
        _regular(member)
    if db.exists():
        if (_hash(db) != manifest['sha256'] or db.stat().st_size != manifest['size'] or
                inspect_database(db) != fingerprint):
            raise ValueError('corrupt retired snapshot')
    for member in family:
        if member.exists() or member.is_symlink():
            _regular(member)
            member.unlink()
    _fsync_directory(item)
    path.unlink()  # Last file: incomplete removal always retains its proof.
    item.rmdir()
    _fsync_directory(item.parent)


def _retain(directory: Path, namespace: str, latest: str, pins: dict,
            pins_unknown: bool, now: datetime) -> tuple[dict, str | None]:
    """Validate the whole owned catalog before deleting any obsolete copy.

    Health and maintenance are independent: failure here never invalidates the
    snapshot just verified. Unknown ownership/content/pins never grants deletion.
    """
    if pins_unknown:
        return pins, 'backup_reset_pins_unknown'
    try:
        active = {key: value for key, value in pins.items() if _instant(value) > now}
        candidates = []
        for item in directory.iterdir():
            if not _ID.fullmatch(item.name):
                continue
            if item.is_symlink() or not item.is_dir():
                raise SnapshotError('backup_identity_unknown')
            manifest = _read_json(item / 'manifest.json')
            if manifest.get('version') != 1 or manifest.get('source_namespace') != namespace:
                continue  # Foreign/unknown versions are never ours to delete.
            if manifest.get('snapshot_id') != item.name:
                raise ValueError('snapshot identity mismatch')
            db = item / 'snapshot.db'
            allowed = {member.name for member in database_family(db)} | {'manifest.json'}
            if not {p.name for p in item.iterdir()} <= allowed:
                raise ValueError('unrecognized snapshot contents')
            _database_file(db)
            fingerprint = inspect_database(db)
            if (manifest.get('integrity_check') != 'ok' or _hash(db) != manifest['sha256'] or
                    db.stat().st_size != manifest['size'] or fingerprint != manifest['fingerprint'] or
                    _generation(fingerprint) != manifest['source_generation']):
                raise ValueError('snapshot verification failed')
            candidates.append((_instant(manifest['created_at_utc']), item.name, item))
        if latest not in {key for _, key, _ in candidates}:
            raise ValueError('latest missing')
        daily, weekly = {}, {}
        for created, key, _ in sorted(candidates):
            daily[created.date()] = key
            weekly[created.isocalendar()[:2]] = key
        keep = {latest, *active, *list(daily.values())[-14:], *list(weekly.values())[-8:]}
        for item in directory.iterdir():
            if _RETIRED.fullmatch(item.name):
                _remove_retired(item, namespace, keep)
        for _, key, item in sorted(candidates):
            if key not in keep:
                # Atomically leave the active catalog before any unlink. Unique
                # names avoid adopting/clobbering even an old empty shell.
                retired = directory / f'.retired-{key}-{uuid.uuid4().hex}'
                _publish(item, retired)
                _remove_retired(retired, namespace, keep)
        return active, None
    except (OSError, ValueError, KeyError, TypeError, AttributeError, SnapshotError, SnapshotInspectionError):
        return pins, 'backup_retention_failed'


def _publish(temporary: Path, destination: Path) -> None:
    # O_EXCL directory reservation prevents replacement of even an empty foreign
    # directory. It has no manifest and is never a restore candidate. Only this
    # call's own empty reservation is replaced atomically under the OS lock.
    destination.mkdir(mode=0o700)
    info = destination.lstat()
    try:
        os.rename(temporary, destination)
        _fsync_directory(destination.parent)
    except BaseException:
        if destination.exists():
            current = destination.lstat()
            if (current.st_dev, current.st_ino) == (info.st_dev, info.st_ino):
                destination.rmdir()
        raise


def _prepare_root(root: Path) -> None:
    missing = []
    parent = root
    while not parent.exists():
        missing.append(parent)
        parent = parent.parent
    for path in reversed(missing):
        _private_directory(path)
    _private_directory(root)


def _run(source: str | Path, root: str | Path, temporary: Path | None = None, *,
         deadline: float | None = None, reason: str = 'check',
         on_verified: Callable[[dict], None] | None = None) -> dict:
    source, root, identity = _paths(source, root)
    _prepare_root(root)
    namespace = root / identity
    created = _private_directory(namespace)
    marker = namespace / 'namespace.json'
    expected = {'version': 1, 'source_namespace': identity}
    if created:
        _write_json(marker, expected)
    else:
        # A concurrent creator may be publishing its marker; never adopt an
        # existing empty/unknown directory merely because its name matches.
        limit = time.monotonic() + .5
        while not marker.exists() and time.monotonic() < limit:
            time.sleep(.01)
        if not marker.exists():
            raise SnapshotError('backup_identity_unknown')
    with namespace_lock(namespace, deadline=deadline):
        if _read_json(marker) != expected:
            raise SnapshotError('backup_identity_unknown')
        output = namespace / 'snapshots'
        _private_directory(output)
        state_path = namespace / 'status.json'
        previous, _ = _latest(output, identity)
        _, pins, pins_unknown = _load_state(state_path, has_history=any(
            _ID.fullmatch(item.name) or _RETIRED.fullmatch(item.name) for item in output.iterdir()))
        retention = {'reset_pins': pins, 'reset_pins_unknown': pins_unknown}
        known = {'last_snapshot_id': previous['snapshot_id'], 'last_snapshot_at': previous['created_at_utc']} if previous else {}
        if temporary is None:
            temporary = Path(tempfile.mkdtemp(prefix='.candidate-', dir=root))
        elif temporary.parent != root or temporary.is_symlink() or not temporary.is_dir():
            raise SnapshotError('backup_identity_unknown')
        try:
            target = temporary / 'snapshot.db'
            copy_sqlite(source, target)
            target.chmod(0o600)
            fingerprint = inspect_database(target)
            generation = _generation(fingerprint)
            if previous and previous['source_generation'] == generation:
                status = _status('ready', previous=known)
            else:
                snapshot_id = uuid.uuid4().hex
                created = _now().isoformat()
                manifest = {'version': 1, 'snapshot_id': snapshot_id,
                            'source_namespace': identity, 'source_generation': generation,
                            'created_at_utc': created, 'size': target.stat().st_size,
                            'sha256': _hash(target), 'fingerprint': fingerprint,
                            'integrity_check': 'ok'}
                with target.open('rb') as file:
                    os.fsync(file.fileno())
                _write_json(temporary / 'manifest.json', manifest)
                _fsync_directory(temporary)
                _publish(temporary, output / snapshot_id)
                status = _status('ready', previous={'last_snapshot_id': snapshot_id, 'last_snapshot_at': created})
            now = _now()
            if reason == 'pre_reset':
                key = status['last_snapshot_id']
                until = now + timedelta(days=14)
                try:
                    until = max(until, _instant(pins[key])) if key in pins else until
                except (ValueError, TypeError, AttributeError):
                    pins_unknown = True
                pins = {**pins, key: until.isoformat()}
            retention = {'reset_pins': pins, 'reset_pins_unknown': pins_unknown}
            maintenance = 'backup_reset_pins_unknown' if pins_unknown else 'backup_retention_failed'
            verified = {**status, 'reason_code': maintenance}
            try:
                # Keep the copy and any reset pin ready even if the worker dies during cleanup.
                _write_json(state_path, {**verified, **retention}, replace=True)
            except (OSError, ValueError, SnapshotError):
                return _status('degraded', 'backup_state_unwritable', status)
            if on_verified is not None:
                on_verified(verified)
            remaining, warning = _retain(output, identity, status['last_snapshot_id'], pins, pins_unknown, now)
            status = {**status, 'reason_code': warning}
            if warning != maintenance or remaining != pins:
                try:
                    _write_json(state_path, {**status, 'reset_pins': remaining,
                                            'reset_pins_unknown': pins_unknown}, replace=True)
                except (OSError, ValueError, SnapshotError):
                    return verified
            return status
        except (SnapshotInspectionError, sqlite3.Error, OSError) as exc:
            corrupt = isinstance(exc, SnapshotInspectionError) or getattr(exc, 'sqlite_errorcode', None) in {sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB}
            reason = 'backup_integrity_failed' if corrupt else 'backup_io_error'
            status = _status('degraded', reason, known)
            try:
                _write_json(state_path, {**status, **retention}, replace=True)
            except (OSError, ValueError, SnapshotError):
                pass  # Current response remains degraded even if status cannot persist.
            return status
        finally:
            if temporary.exists():
                shutil.rmtree(temporary)  # Only this call's freshly created candidate.


def _record_timeout(root: Path, namespace_id: str) -> dict:
    status = _status('degraded', 'backup_timeout')
    directory = root / namespace_id
    try:
        if not directory.is_dir() or directory.is_symlink():
            return status
        with namespace_lock(directory, deadline=time.monotonic() + .05):
            expected = {'version': 1, 'source_namespace': namespace_id}
            if _read_json(directory / 'namespace.json') != expected:
                return status
            path = directory / 'status.json'
            old, pins, pins_unknown = _load_state(path, has_history=True)
            retention = {'reset_pins': pins, 'reset_pins_unknown': pins_unknown}
            status = _status('degraded', 'backup_timeout', old)
            _write_json(path, {**status, **retention}, replace=True)
    except (OSError, ValueError, SnapshotError):
        pass  # The caller still receives degraded if persistence is unavailable.
    return status


def check_snapshot(database_path: str | Path, backup_root: str | Path, reason: str) -> dict:
    """One explicitly requested attempt; the worker bounds even SQLite C calls.

    A separate process is needed to stop integrity checks/Python sorting within
    the accepted deadline. No jobs are queued and no user runtime hook exists.
    """
    temporary = None
    identity = None
    try:
        source, root, namespace_id = _paths(database_path, backup_root)
        _prepare_root(root)
        temporary = Path(tempfile.mkdtemp(prefix='.attempt-', dir=root))
        info = temporary.lstat()
        identity = (info.st_dev, info.st_ino)
        payload = {'source': str(source), 'root': str(root), 'temporary': str(temporary),
                   'deadline': time.monotonic() + max(.01, DEADLINE_SECONDS - .1), 'reason': reason}
        with subprocess.Popen([sys.executable, '-m', __name__, '--worker'],
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL, text=True) as process:
            try:
                output, _ = process.communicate(json.dumps(payload), timeout=DEADLINE_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                output, _ = process.communicate()
                # Only this worker can acknowledge its durable ready receipt. A timeout
                # before that point must never reuse an earlier worker's ready status.
                checkpoint, newline, _ = output.partition('\n')
                if newline:
                    verified = json.loads(checkpoint)
                    if verified['state'] == 'ready':
                        return verified
                return _record_timeout(root, namespace_id)
            if process.returncode:
                return _status('degraded', 'backup_io_error')
            return json.loads(output.strip().rpartition('\n')[2])
    except SnapshotError as exc:
        return _status('degraded', str(exc))
    except (OSError, ValueError):
        return _status('degraded', 'backup_io_error')
    finally:
        if temporary is not None:
            try:
                info = temporary.lstat()
            except FileNotFoundError:
                pass  # The candidate was atomically published.
            except OSError:
                return _status('degraded', 'backup_identity_unknown')
            else:
                if not stat.S_ISDIR(info.st_mode) or (info.st_dev, info.st_ino) != identity:
                    return _status('degraded', 'backup_identity_unknown')
                try:
                    shutil.rmtree(temporary)
                except OSError:
                    return _status('degraded', 'backup_io_error')


def _main() -> None:
    if sys.argv[1:] != ['--worker']:
        raise SystemExit(2)
    try:
        request = json.load(sys.stdin)
        status = _run(request['source'], request['root'], Path(request['temporary']),
                      deadline=request['deadline'], reason=request.get('reason', 'check'),
                      on_verified=lambda result: print(json.dumps(result), flush=True))
    except SnapshotError as exc:
        status = _status('degraded', str(exc))
    except SnapshotInspectionError:
        status = _status('degraded', 'backup_integrity_failed')
    except (OSError, ValueError, KeyError):
        status = _status('degraded', 'backup_io_error')
    print(json.dumps(status))


if __name__ == '__main__':
    _main()


def read_snapshot_status(database_path: str | Path, backup_root: str | Path) -> dict:
    """Read only the last check receipt; never create artifacts or claim freshness."""
    empty = {'state': 'unknown', 'reason_code': None, 'last_checked_at': None,
             'last_snapshot_at': None, 'last_snapshot_id': None}
    try:
        _, root, identity = _paths(database_path, backup_root)
        directory = root / identity
        path = directory / 'status.json'
        if not directory.exists():
            return empty
        info = directory.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise SnapshotError('backup_identity_unknown')
        if _read_json(directory / 'namespace.json') != {'version': 1, 'source_namespace': identity}:
            raise SnapshotError('backup_identity_unknown')
        if not path.exists() and not path.is_symlink():
            return empty
        value = _read_json(path)
        if value.get('state') not in {'ready', 'degraded', 'unknown'}:
            raise ValueError
        allowed = {'backup_busy', 'backup_timeout', 'backup_io_error', 'backup_integrity_failed',
                   'backup_identity_unknown', 'backup_state_unwritable', 'backup_retention_failed',
                   'backup_reset_pins_unknown', None}
        if value.get('reason_code') not in allowed:
            raise ValueError
        for key in ('last_checked_at', 'last_snapshot_at'):
            if value.get(key) is not None:
                parsed = datetime.fromisoformat(value[key].replace('Z', '+00:00'))
                if parsed.tzinfo is None:
                    raise ValueError
        if value.get('last_snapshot_id') is not None and not _ID.fullmatch(value['last_snapshot_id']):
            raise ValueError
        if value['state'] == 'ready' and not all(value.get(key) for key in ('last_checked_at', 'last_snapshot_at', 'last_snapshot_id')):
            raise ValueError
        return {key: value.get(key) for key in empty}
    except (OSError, ValueError, TypeError, AttributeError, SnapshotError):
        return {**empty, 'state': 'degraded', 'reason_code': 'backup_state_unwritable'}
