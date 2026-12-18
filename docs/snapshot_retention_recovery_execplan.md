# Recover slow snapshot retention

Maintain this plan under .agent/PLANS.md. See the [working specification](snapshot_retention_recovery_spec.md).

## Purpose / Big Picture

A healthy recent copy can coexist with a growing history. Allow the existing
timer and scheduled backup to finish validation without delaying a user write
beyond its existing ten-second limit.

## Progress

- [x] 2026-12-17 18:21Z. Reviewed #623 retention and #793 cloud timeout behavior.
- [x] 2026-12-17 18:24Z. Reproduced missing timer retry and added a bounded worker.
- [x] 2026-12-17 18:29Z. Checked concurrent change, reset, interruption, fake upload and 471 synthetic generations.
- [x] 2026-12-17 18:36Z. Consolidated targeted and contributor-safe regression results.

## Surprises & Discoveries

Observed — check_due skips same-day ready receipts even with a maintenance
warning. Inferred — the lifecycle timer never retries cleanup independently.
Verified by — test_timer_recovers_slow_retention_without_another_source_copy
failed before implementation on the unchanged backup_retention_failed reason.
The same-day retry now clears it while keeping the same check time and ID.

## Decision Log

2026-12-17, Codex. Reuse the existing worker, file identities and lock.
Keep verification evidence only in the worker's memory so a restart cannot
turn stale evidence into authority to prune.

2026-12-17, Codex. Validate immutable standalone files outside the lock.
This permits fresh backups during long scans. Reject nonempty journals and
WAL files. Compare directory and file identities, sizes and timestamps before
any retirement. Recheck the file set after each rename. Existing interrupted
retirements still require independent verification.

2026-12-17, Codex. The inline scan checks its one-second allowance between
files. The independent worker has fifteen minutes to accommodate hundreds
of large files and checks shutdown every half second. The scheduled cloud
command caps this further at its remaining time less a fifteen-second margin.

## Outcomes & Retrospective

The scale test started with 471 distinct synthetic generations over 33 days.
The recovery process retained 17 expected IDs with no unfinished retirements.
An invalidated scan needs a later quiet window. The timer may report a
maintenance warning until then.

## Context and Orientation

services/automatic_snapshots.py publishes a receipt (status.json) before
checking every owned artifact in _retain. The foreground parent stops its
child at ten seconds. services/snapshot_runtime.py owns the minute timer.
services/cloud_backups.py runs the separately scheduled export.

## Plan of Work and Milestones

First prove a timer tick leaves a warning untouched. Then run a bounded
maintenance worker without creating another snapshot. Record file identities under the lock
and validate each immutable copy outside the lock. Recheck the catalog, receipt and pins under the final
lock before retirement. Exercise the cloud path with fake transport.

## Concrete Steps and Validation

From the repository root with ai_trainer_env activated, run

    python scripts/run_isolated_tests.py -q tests/smoke/test_snapshot_retention.py tests/smoke/test_snapshot_runtime.py tests/smoke/test_cloud_backups.py
    python -m ruff check .
    python scripts/run_isolated_tests.py -q -m "not live and not debug and not e2e" tests/

Expect the new timer test to fail first and the final suites to pass.
The contributor-safe run during development passed 4,966 tests, skipped 17
and deselected 239. All 34 remaining cases passed on focused reruns. The
default Node binary failed to load libsimdjson and the sandbox refused HTTP
listeners on loopback. Node 20 ran the 27 JavaScript-dependent cases and
the isolated Garmin stub module passed all 51 tests with loopback available,
including the seven affected cases. Final focused run including the added
backlog and shutdown cases passed 170 tests. Ruff and git diff --check passed.
The broad run started before the two additional cases were added.

## Idempotence and Recovery

Retry on a later tick. Interrupted retired directories keep their ownership
manifest until the last unlink. Revert the candidate to stop the additional
retry. No database or status conversion is required.

## Artifacts, Interfaces and Dependencies

Use the Python standard library and existing subprocess boundary. No user
files, credentials or provider operations belong in automated tests.

Revision 2026-12-17. Recorded the unlocked scan and its race tests so future
changes preserve the same verification and exclusion guarantees.
