"""Storage observations are optional, local to the configured cloud repository."""
import json
import subprocess

from api.backup_contract import CloudBackupStatus
from services import cloud_backups as cloud
from services import cloud_backup_transport as transport
from tests.smoke.test_cloud_backups import FakeTransport, fixture_config, run, selection


def test_storage_threshold_and_last_good_measurement(tmp_path):
    path, data, source, root = fixture_config(tmp_path)
    fake = FakeTransport(tmp_path / 'remote')
    selected = selection(source, root)
    assert cloud.read_cloud_status(path, selection=selected)['storage_usage'] is None
    for size, warning in [(4_999_999_999, False), (5_000_000_000, True), (5_500_000_000, True)]:
        fake.storage_bytes = lambda: size
        result = run(path, source, root, fake)
        assert result['state'] == 'ready'
        usage = CloudBackupStatus.model_validate(result).storage_usage
        assert usage.bytes_used == size and usage.warning is warning
        assert cloud._instant(usage.measured_at) >= cloud._instant(result['last_verified_at'])
    assert fake.calls.count('backup') == 1

    def timeout():
        raise subprocess.TimeoutExpired('synthetic', 1)

    fake.storage_bytes = timeout
    retried = run(path, source, root, fake)
    assert retried['state'] == 'ready'
    assert retried['storage_usage'] == usage.model_dump()
    assert cloud.read_cloud_status(path, selection=selected, demo=True)['storage_usage'] is None
    data['repository_url'] += '/other'
    path.write_text(json.dumps(data))
    assert cloud.read_cloud_status(path, selection=selected)['storage_usage'] is None


def test_invalid_cache_does_not_affect_health(tmp_path):
    path, _, source, root = fixture_config(tmp_path)
    fake = FakeTransport(tmp_path / 'remote')
    fake.storage_bytes = lambda: 10
    assert run(path, source, root, fake)['storage_usage']['bytes_used'] == 10
    cache = cloud.load_config(path).usage_path
    assert cache.stat().st_mode & 0o077 == 0
    sample = json.loads(cache.read_text())
    for bad in ({'bytes_used': True}, {'measured_at': '2999-01-01T00:00:00Z'}, {'bytes_used': -1}):
        cache.write_text(json.dumps({**sample, **bad}))
        result = cloud.read_cloud_status(path, selection=selection(source, root))
        assert result['state'] == 'ready' and result['storage_usage'] is None


def test_s3_size_is_scoped_paginated_and_bounded(tmp_path, monkeypatch):
    path, _, _, _ = fixture_config(tmp_path)
    monkeypatch.setattr(transport, '_credentials', lambda _: ('key', 'secret', 'password'))
    monkeypatch.setattr(transport.ResticTransport, '_command', lambda *a, **k: 'restic 0.19.1')
    client = transport.ResticTransport(cloud.load_config(path), tmp_path, cloud._attempt_clock() + 60)
    calls = []

    def listing(args, **kwargs):
        calls.append(args)
        assert args[args.index('s3api') + 1] == 'list-objects-v2'
        assert args[args.index('--prefix') + 1] == 'test-only/'
        assert args[args.index('--query') + 1] == 'Contents[].Size'
        assert '--no-paginate' not in args and '--max-items' not in args
        assert 'RESTIC_PASSWORD' not in kwargs['env'] and 'secret' not in args
        assert 0 < kwargs['timeout'] <= 15
        return subprocess.CompletedProcess(args, code, output)

    monkeypatch.setattr(subprocess, 'run', listing)
    code, output = 0, json.dumps([1] * 1001 + [5_000_000_000])
    assert client.storage_bytes() == 5_000_001_001
    for code, output in [(1, '[10]'), (0, '[]'), (0, '[10, false]'), (0, 'null'), (0, '[10,-1]')]:
        assert client.storage_bytes() is None
    client.deadline = cloud._attempt_clock() + 5
    assert client.storage_bytes() is None
    assert len(calls) == 6
