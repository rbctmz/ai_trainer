#!/usr/bin/env python3
"""Explicit operator cloud backup command; no implicit init, activation or cleanup."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

if __package__ in {None, ''}:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services import cloud_backups as cloud  # noqa: E402

STABLE_WAKE_SECONDS = 12
DARK_WAKE_POLL_SECONDS = 20
MAX_DEFERRAL_SECONDS = 24 * 3600


def _full_wake() -> bool | None:
    """Use IOPMrootDomain system capabilities, independent of display brightness."""
    try:
        result = subprocess.run(
            ['/usr/sbin/ioreg', '-r', '-n', 'IOPMrootDomain', '-d', '1', '-w', '120'],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=3, env=cloud.cloud_worker_environment())
        match = re.search(r'^\s*"System Capabilities" = (\d+)\s*$', result.stdout, re.MULTILINE)
        if result.returncode or not match:
            return None
        bits = int(match[1])
        # IOKit/pwr_mgt/IOPM.h: CPU = 1, Graphics = 2. DarkWake lacks Graphics.
        return bool(bits & 2) if bits & 1 else None
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


def _wait_for_wake() -> bool:
    """Coalesce calendar ticks before opening a worker, lock or staging directory."""
    start = cloud._attempt_clock()
    awake_since = None
    while True:
        awake = _full_wake()
        if awake is None:
            return True  # Unsupported macOS versions retain the ordinary bounded run.
        now = cloud._attempt_clock()
        if now - start >= MAX_DEFERRAL_SECONDS:
            return awake
        if not awake:
            awake_since = None
            time.sleep(DARK_WAKE_POLL_SECONDS)
            continue
        # Python uptime excludes sleep on Darwin. Two full-wake samples may
        # straddle a long sleep, so require a continuous awake interval too.
        uptime = time.monotonic()
        if awake_since is not None:
            elapsed, active = now - awake_since[0], uptime - awake_since[1]
            if active >= STABLE_WAKE_SECONDS and elapsed - active < 1:
                return True
        awake_since = now, uptime
        time.sleep(STABLE_WAKE_SECONDS)


def _run(config_path: str) -> dict:
    # The installed LaunchAgent invokes this CLI directly. Interactive CLI,
    # drill, status and non-Darwin callers never wait for desktop activity.
    if sys.platform == 'darwin' and os.getppid() == 1 and not cloud.cloud_context_disabled():
        try:
            enabled = cloud.load_config(config_path) is not None
        except cloud.CloudError:
            enabled = False  # Let the normal operator report the configuration error.
        if enabled and not _wait_for_wake():
            return cloud.read_cloud_status(config_path)
    return cloud.run_cloud_backup(config_path)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('status', 'run', 'drill'))
    parser.add_argument('--config', required=True, help='absolute private operator config path')
    args = parser.parse_args(argv)
    operation = {'status': cloud.read_cloud_status, 'run': _run, 'drill': cloud.run_cloud_drill}[args.action]
    result = operation(args.config)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 2 if result['state'] == 'degraded' or (args.action == 'drill' and result['drill_warning']) else 0


if __name__ == '__main__':
    raise SystemExit(main())
