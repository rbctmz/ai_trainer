# Recovery after a slow local snapshot check

Follow-up to #623 and #793. Local candidate based on b909988, 2026-12-17.
Author Codex, independent checker pending, owner Greg. Class A for irreversible
retirement and concurrency. Manual review, zero of two rounds used. No exception.

## Scope and acceptance

Given a confirmed ready snapshot and a cleanup warning, when the lifecycle
timer fires on the same day, retry only retention with its own time limit.
The scheduled cloud command may also recover local retention after verified
upload within its remaining budget. A failure must leave the local warning
visible without spoiling a successful upload. Given a changed catalog, bad
manifest, uncertain pin or superseding receipt, abort before deleting.
Given an unchanged catalog, keep the same daily, weekly, latest and reset
union, preserve the original check time and clear only the maintenance warning.

## Contracts and non-goals

Existing API, TypeScript, CLI, SQLite, settings, manifest and receipt formats
are unchanged. No new persistent state, source writes, scheduling service,
manual backup management, cloud pruning or policy change. Full reset continues
to protect the verified pre-reset snapshot. Roll back by reverting the code.
Expired history already removed under the policy cannot be recreated.

## Evidence boundary and RED matrix

| Evidence | Gate | Check |
| --- | --- | --- |
| Current receipt, valid same-day history | latest survives, warning clears | timer recovery |
| Rebound file or newer receipt during scan | no stale deletion or status update | concurrent change |
| Broken snapshot, unknown pins | no deletion, keep warning | damaged catalog and existing reset tests |
| Maintenance timeout or interrupted unlink | bounded retry, retain ready and recover on next run | worker and restart tests |
| Cloud success, slow cleanup | protect receipt, no second upload | fake transport |

## Delivery and review

Use services/automatic_snapshots.py, services/snapshot_runtime.py and
services/cloud_backups.py with tests/smoke. ASR-REL-3, DEP-2 and SEC-1
use the existing private snapshot directory, advisory lock and path-free
status. No new ADR. The [execution plan](snapshot_retention_recovery_execplan.md)
tracks RED, GREEN and verification. Merge and post-merge cleanup remain with
the owner. No native review or CI requested yet. Local implementation checked. Merge requires independent review and CI.

## Evidence bundle

The first same-day timer test kept the warning. A new regression now spends
zero time on the inline scan and exercises actual recovery in a child process.
The 471-copy test checks the exact set of 17 IDs. Other cases replace files,
change pins or publish a competing receipt during verification. Timeout and
shutdown under contention preserve the existing warning. Subsequent recovery
retains a pinned snapshot and ignores a manual file. The mock cloud cases
cover available and exhausted time after a verified export.

On 2026-12-17, 170 focused cases passed including the snapshot, retention,
runtime, cloud, status API and extractor tests. Ruff and git diff --check
passed. No external review rounds or merge. A transient warning can appear
until the next maintenance pass. Repeated changes during a scan defer cleanup
until a stable interval. No automated test used a personal store.
