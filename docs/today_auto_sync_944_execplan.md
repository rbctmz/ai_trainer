# ExecPlan: #944 background Today refresh

Goal: the athlete sees today's plan immediately and does not have to press Sync on ordinary morning entry. [Slice spec](today_auto_sync_944_slice_spec.md) is the authoritative behavior.

## Progress
- [x] Inspect job lifecycle, cursors, existing control, local Today read, settings and deployment topology; issue and owner authorization confirmed.
- [x] RED policy/API: GET policy initially 404; implemented serialized admission, receipts and opt-out; 11 dedicated smoke cases pass.
- [x] RED browser: missing “Обновляем данные…” on clean UI; integrated one entry check, existing job control and refresh; checked mobile and desktop.
- [x] Final local 342 smoke/API/contracts/performance, lint/Ruff/build and contract extraction; 25 E2E including 7 new, repeated 7 new on final code with screenshot evidence.
- [ ] Remote CI, independent gate and owner merge.

## Surprises & Discoveries
Observed: a clean cursor is a date window, not a time of successful check; same-day late uploads are supported by overlap. Garmin empty store can choose full mode and Intervals missing cursor bootstraps 90 days. Verified by `services/sync.py`, `services/sync_cursor.py`, `services/wellness_ingest.py`, `data/database.py`. Inferred: last check needs independent persisted receipt, initial sync and long gap must remain manual. Existing manager is a single-flight process-local lock; Docker uses one worker.

## Decision Log
2026-12-23: use existing /api/sync runner with server admission, 30 min success / 2 h backoff, 7-day maximum cursor age, no auto bootstrap. Store two small receipts and opt-out in existing user_settings (full reset already deletes). Keep Today getter provider-free; no client inference of freshness. Reuse shared UI and SWR invalidation; no automatic retries during mounted page. User approved implementation; final acceptance/merge separate.

## Milestones / validation
In isolated checkout use `python -m pytest tests/smoke/test_today_auto_sync.py tests/smoke/test_sync_job_api.py tests/smoke/test_m1_sync_source_api.py` and focused existing contracts; E2E `python -m pytest -m e2e tests/e2e/test_today_auto_sync.py tests/e2e/test_today_post_sync_feedback.py`; `npm --prefix web run lint && npm --prefix web run build && npm --prefix web run contract:extract -- --check`; Ruff/diff check. Keep ASR-PERF-1, PERF-3, REL-2, REL-3, MOD-2, MOD-3 and SEC-1. All tests must use scratch DB and stubs, no real provider. At merge owner approval, rollback via revert, not live DB modification.

## Outcomes & Retrospective
Candidate implements opt-out, provider-owned 30-minute/2-hour admission and bounded cursor validation again at actual provider readers. Existing manual full/incremental flows and capture/readiness contracts remain unchanged; authenticated background Garmin rejects MFA prompt. Verified 342 local targeted tests and all seven new E2E (25 total in regression browser run before final local receipt/guard hardening); lint, build, Ruff and extraction passed. Synthetic screenshots inspected: [mobile running](design/evidence/issue-944/today-390-succeeded-running.png), [mobile success](design/evidence/issue-944/today-390-succeeded-terminal.png), [desktop partial](design/evidence/issue-944/today-1280-partial-terminal.png), [mobile failure](design/evidence/issue-944/today-390-failed-terminal.png). No real device/provider calls or personal data; UI screenshots show scratch plan. Live acceptance, true provider freshness and end-user click KPI remain pending after owner-authorized deployment. Single-process topology is explicit; multi-worker sync not introduced.

During E2E the opt-out checkbox first waited for asynchronous PUT and Playwright's immediate check failed. The controlled preference now reflects pending input optimistically, restores previous value on failure, and uses the persisted readback; test waits for saving to complete before reload.
