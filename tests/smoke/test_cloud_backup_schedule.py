"""Simulate launchd wakes without changing host power, reading credentials or using S3."""
import json
from types import SimpleNamespace

import pytest

from scripts import cloud_backup as cli
from services import cloud_backups as cloud
from tests.smoke.test_cloud_backups import fixture_config


@pytest.mark.parametrize('bits,expected', [(15, True), (3, True), (9, False), (1, False), (0, None)])
def test_graphics_capability_is_not_display_or_lid_state(monkeypatch, bits, expected):
    def probe(args, **kwargs):
        assert args[0] == '/usr/sbin/ioreg' and 'IOPMrootDomain' in args
        assert kwargs['timeout'] <= 3
        return SimpleNamespace(returncode=0, stdout=f'      "System Capabilities" = {bits}\n')

    monkeypatch.setattr(cli.subprocess, 'run', probe)
    assert cli._full_wake() is expected


def launch(monkeypatch, config, *, parent=1, platform='darwin'):
    monkeypatch.setattr(cli, 'sys', SimpleNamespace(platform=platform))
    monkeypatch.setattr(cli, 'os', SimpleNamespace(getppid=lambda: parent))
    return cli.main(['run', '--config', str(config)])


def test_dark_wakes_coalesce_and_sleep_resets_stability_window(monkeypatch, tmp_path, capsys):
    config, _, _, _ = fixture_config(tmp_path)
    before = list(config.parent.iterdir())
    # One ordinary wake cut short by sleep, nine dark wakes, then a full wake.
    probes = iter([True] + [False] * 9 + [True, True])
    elapsed, uptime, attempts = [0], [0], []

    def advance(seconds):
        assert list(config.parent.iterdir()) == before
        uptime[0] += seconds
        elapsed[0] += seconds + (3600 if uptime[0] == seconds else 0)

    def transfer(path):
        attempts.append(path)
        assert next(probes, None) is None
        return cloud._public('ready')

    monkeypatch.setattr(cli, '_full_wake', lambda: next(probes))
    monkeypatch.setattr(cli, 'time', SimpleNamespace(sleep=advance, monotonic=lambda: uptime[0]))
    monkeypatch.setattr(cloud, '_attempt_clock', lambda: elapsed[0])
    monkeypatch.setattr(cloud, 'run_cloud_backup', transfer)
    assert launch(monkeypatch, config) == 0
    assert attempts == [str(config)]
    assert json.loads(capsys.readouterr().out)['state'] == 'ready'


def test_long_sleep_between_full_wake_samples_requires_new_window(monkeypatch):
    waits, elapsed, uptime = [], [0], [0]

    def advance(seconds):
        waits.append(seconds)
        uptime[0] += seconds
        elapsed[0] += seconds + (3500 if len(waits) == 1 else 0)

    monkeypatch.setattr(cli, '_full_wake', lambda: True)
    monkeypatch.setattr(cli, 'time', SimpleNamespace(sleep=advance, monotonic=lambda: uptime[0]))
    monkeypatch.setattr(cloud, '_attempt_clock', lambda: elapsed[0])
    assert cli._wait_for_wake()
    assert len(waits) == 2


def test_dark_wake_limit_preserves_old_status_and_never_starts_worker(monkeypatch, tmp_path, capsys):
    config, _, _, _ = fixture_config(tmp_path)
    elapsed = [0]
    monkeypatch.setattr(cli, '_full_wake', lambda: False)
    monkeypatch.setattr(cli, 'time', SimpleNamespace(sleep=lambda _: elapsed.__setitem__(0, 90000)))
    monkeypatch.setattr(cloud, '_attempt_clock', lambda: elapsed[0])
    monkeypatch.setattr(cloud, 'run_cloud_backup', lambda _: pytest.fail('must not start worker'))
    monkeypatch.setattr(cloud, 'read_cloud_status', lambda _: cloud._public('degraded', 'cloud_auth_failed'))
    assert launch(monkeypatch, config) == 2
    assert json.loads(capsys.readouterr().out)['reason_code'] == 'cloud_auth_failed'
    assert list(config.parent.iterdir()) == [config]


@pytest.mark.parametrize('platform,parent', [('darwin', 123), ('linux', 1)])
def test_manual_and_non_mac_runs_are_immediate(monkeypatch, tmp_path, platform, parent):
    config, _, _, _ = fixture_config(tmp_path)
    monkeypatch.setattr(cli, '_full_wake', lambda: pytest.fail('unscheduled'))
    monkeypatch.setattr(cloud, 'run_cloud_backup', lambda _: cloud._public('degraded', 'cloud_timeout'))
    assert launch(monkeypatch, config, parent=parent, platform=platform) == 2


def test_disabled_and_acceptance_never_probe_power(monkeypatch, tmp_path):
    monkeypatch.setattr(cli, '_full_wake', lambda: pytest.fail('disabled'))
    assert launch(monkeypatch, tmp_path / 'missing') == 0
    monkeypatch.setenv('ACCEPTANCE_MODE', '1')
    monkeypatch.setattr(cloud, 'load_config', lambda _: pytest.fail('acceptance'))
    assert launch(monkeypatch, tmp_path / 'missing') == 0


def test_unknown_capabilities_fall_back_to_bounded_attempt(monkeypatch, tmp_path):
    config, _, _, _ = fixture_config(tmp_path)
    monkeypatch.setattr(cli.subprocess, 'run', lambda *a, **k: SimpleNamespace(returncode=0, stdout=''))
    monkeypatch.setattr(cloud, 'run_cloud_backup', lambda _: cloud._public('ready'))
    assert launch(monkeypatch, config) == 0


def test_wait_does_not_authorize_transfer_after_opt_out(monkeypatch, tmp_path):
    config, _, _, _ = fixture_config(tmp_path)

    def disable_before_wake():
        config.write_text(json.dumps({'version': 1, 'enabled': False}))
        return True

    monkeypatch.setattr(cli, '_wait_for_wake', disable_before_wake)
    monkeypatch.setattr(cloud.subprocess, 'Popen', lambda *a, **k: pytest.fail('worker started'))
    assert launch(monkeypatch, config) == 0
    assert list(config.parent.iterdir()) == [config]


def test_timeout_reading_power_does_not_overwrite_backup_result(monkeypatch, tmp_path):
    config, _, _, _ = fixture_config(tmp_path)

    def timed_out(*args, **kwargs):
        raise cli.subprocess.TimeoutExpired('ioreg', 3)

    monkeypatch.setattr(cli.subprocess, 'run', timed_out)
    monkeypatch.setattr(cloud, 'run_cloud_backup', lambda _: cloud._public('degraded', 'cloud_auth_failed'))
    assert launch(monkeypatch, config) == 2
