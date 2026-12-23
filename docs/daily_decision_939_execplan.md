# Daily decision alignment (#939)

This ExecPlan follows `.agent/PLANS.md`; the separate [slice spec](daily_decision_939_slice_spec.md) records the approved behavior and evidence matrix.

## Purpose / Big Picture

The athlete sees the existing training plan even before today’s measurements arrive. A valid proposal is reviewed on Today; Overview and Coach explain the same decision rather than issuing another training instruction. Real ambiguity or missing evidence still needs review. No automatic synchronization or plan change is introduced.

## Progress

- [x] (2026-12-23) Product owner approved plan visibility with stale recovery input and in-place proposal confirmation; automatic sync isolated as #944.
- [x] (2026-12-23) Baseline 8a6882f in isolated tracked checkout; RED expected absence incorrectly overrides review and sync (two failures), injury reason incorrectly data gap (one failure), protection controls pass.
- [x] (2026-12-23) Pure story distinguishes expected absence from action, preserves nonmutation gate and revision checks. API RED: Overview missing canonical story. Candidate adds readonly report/head/proposal projection and additive ref. Synthetic real plan/proposal with shared Today/Overview/Coach action passed; changed report and stale revision protect controls.
- [x] (2026-12-23) Final local verification: 348 targeted/extended smoke and contract tests passed; all 7 focused browser tests passed (1280/390 cross-surface included); Ruff, Node20 web lint/build, TS artifact check and diff check passed.
- [ ] Remote CI, independent checker, native review and owner decision; no rollout or merge.

## Surprises & Discoveries

Observed: `models/today_decision_story.py` only allowed `follow_plan` through the expected absence guard; `dashboard.py` appended contradictory independent advice. Inferred: the UI hid its own valid proposal because the final action was changed; verify using actual synthetic plan/DB and current gate. Verified by: 3 RED, then story suite 37 green, real synthetic API path, 95 focused tests on earlier candidate, and 82 Today/story tests after identity ref addition. Final verification (after exact head/rule/ref and Coach list filtering): 348 passed, seven E2E passed.

Observed: `run_recovery_replan_loop` writes decisions, proposal/forecast, and audit events. Inferred: invoking it on opening Overview would violate read-only behavior. Verified by: synthetic test forbids the loop/save and compares saved decisions/proposals before/after Overview. Read-only gate uses local conflict report and persisted head; head/proposal/checkpoint changes fail closed. No new mutation mechanism.

Observed: extended tests found a legacy nonquiet regression: an earlier pending card surviving a later silent report was exposed as reviewable without revision proof. Inferred: the original invariant is useful visibility, not unsafe acceptance. Verified by: retain nonquiet and inspect stale proposal without controls, normal real supersession test stays green; 348 final tests passed.

## Decision Log

- 2026-12-23 Owner: show original plan even when data are stale; recommend sync, no unqualified advice. Auto-sync planned separately (#944).
- 2026-12-23 Owner: actionable proposal reviewed directly on Today with existing explicit controls. Other surfaces share semantic action; review does not modify plan.
- 2026-12-23 Dot: retain upstream recovery rule authority; classify expected absence independent of action, preserve only non-mutation actions. Validate proposal checkpoint/evidence fingerprint/revision/rule, never trust checkpoint alone. Overview projects current durable evidence and does not publish; if a new conflict has not been evaluated by the writer, inspect rather than manufacture a proposal.
- 2026-12-23 Dot: diagnostic TSB/readiness context stays in Overview; independent imperative phrasing removed. Additive proposal reference for matching UI control to story. No new confirmation token; original mutation claim/DDA unchanged.

## Outcomes & Retrospective

Candidate complete locally: 348 extended tests, 7 E2E (final run 50.06s), Next production build and lint, Ruff, TS artifact check and diff check passed. E2E initial launch failed because the scratch HOME lacked the browser; explicit existing PLAYWRIGHT_BROWSERS_PATH resolved it without installing anything. Full CI, exact native-review head and live acceptance remain separate.

## Context and Orientation

`api/today_snapshot.py` composes Today and Coach through `build_today_decision_story_from_sources`; the latter fences reconciliation/checkpoint revisions. `api/recovery_replan_loop.py` writes a durable evaluation and may publish a proposal. `data/database.py` holds authoritative evidence heads. Overview reads report/head only, not the writer. `api/routers/dashboard.py` exposes story; `web/app/dashboard/page.tsx` renders its action early and links to Today. `web/app/today/page.tsx` uses existing ProposalCard and validates matching reference, no client-side domain rules.

## Plan of Work

Use RED tests before core changes; keep old protection tests and extend stale identity scenarios. Add read-only query with no schema change and share action resolver; recheck current proposal and state boundaries. Update diagnostic wording, UI reference/navigation, extracted TS contract. Run isolated API tests including current/changed report, E2E same action on desktop/mobile and no writes before confirmation, recovery evidence suite, lint/build and CI. Make PR for independent review on final SHA, human merge only.

## Concrete Steps and Validation

From clean isolated checkout with Python env and Node 20 on PATH:

    python scripts/run_isolated_tests.py tests/smoke/test_today_decision_story.py tests/smoke/test_api_today.py tests/smoke/test_api_dashboard.py tests/smoke/test_dashboard_tsb_zones.py tests/smoke/test_recovery_evidence_version.py tests/smoke/test_recovery_replan_loop.py -q
    python scripts/run_isolated_tests.py -m e2e tests/e2e/test_today_decision_story_ui.py tests/e2e/test_today_multisession_ui.py tests/e2e/test_web_stack_e2e.py -q
    npm --prefix web run contract:extract -- --check
    npm --prefix web run lint && npm --prefix web run build

Expect shared reference and action for identical evidence, stale reference/actual candidate still no controls, no new recovery decision/proposal rows on Overview, and both viewport paths navigable. Local fixture uses actual scratch plan/proposal with deterministic recovery measurements; no paid model calls. Check complete CI on final SHA and independent review before requesting merge.

## Idempotence and Recovery

No schema or new persistent state. Read path cannot create proposals. Existing DDA revalidation and duplicate safeguards unchanged. Revert tracked candidate to roll back; actual server remains untouched. Do not copy real DB, `.env`, or logs; isolate tests through scratch launcher. No local main reset or restart.

## Artifacts and Notes / ASR Traceability

ASR-REL-1/2, ASR-MOD-2 and ASR-PERF-1; see catalog and slice spec. Existing web-first ADRs; no new architecture store. CI and reviewer evidence in PR; manual product acceptance #792 remains separate.
