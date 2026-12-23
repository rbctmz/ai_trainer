# One daily decision across Today, Overview and Coach (#939)

- Issue: #939, parent #610, user acceptance #792; approved product decisions on 23 December 2026 in issue comments 7995883016 and 7996222894.
- Author: Dot; independent checker pending; merge owner: repository maintainer; base 8a6882f; acceptance head pending.
- Class A: recovery evidence and proposal-control boundary. Native review manual after stable CI, budget 0/2. No exception.

## Scope and contracts

For an upcoming planned session, no activity observed on the current evidence date with sufficient identity and no candidates/feedback/extra load is not an error. Preserve only read/review actions supplied by the existing gate: follow plan, review proposal, synchronize/check. Explicit current negative injury self-report prevents unqualified follow-plan or proposal-review action. Preserve malformed and genuinely ambiguous evidence guards. Original plan remains visible until explicit confirmation. #944 automatic sync, changed recovery thresholds, live activation, provider writes, new mutation routes or LLM generation are outside scope.

`TodayDecisionStory` gets additive optional `next_action.proposal_ref` (id, checkpoint_id, evidence_fingerprint, evidence_revision). This is provenance, **not** a confirmation token. The Overview `/api/dashboard/summary` adds the same readonly `decision_story` projected through the existing canonical gate/story; legacy `summary.next_action` retains its shape, derives its semantic action/reason from the story. `daily_outlook` becomes diagnostic context instead of a separate instruction; formulas unchanged. TypeScript interfaces/extracted artifact refreshed. SQLite adds a read-only evidence-head query, no schema, persistence, reset or lifecycle changes. UI uses shared ProposalCard, not duplicated mutation logic.

## State boundaries and evidence matrix

| Scenario | Expected action |
|---|---|
| No actionable plan | open_planning |
| Current sufficient expected no fact, gate follow_plan / sync_or_wait | retain gate; never claim completion or clearance |
| Same checkpoint, current fingerprint + revision + compatible rule and current pending proposal | review_proposal with precise reference, no plan change |
| Same fingerprint after a new revision, different checkpoint, changed report or incompatible rule | not reviewable; inspect evidence if conflict |
| Actual candidate, past unmatched, invalid/stale projection/duplicate parent | existing confirm-match/inspect guard |
| Explicit current injury self-report | inspect evidence; no actionable proposal control |
| Report data gap | sync_or_wait where session evidence permits; historical proposal cannot activate controls |
| Evidence/proposal or plan selection changes during Overview read | fail closed to inspect, do not publish stale action |
| Owner accepts/rejects | existing DDA/claim revalidates the evidence/version and checkpoint; no new writer |

Overview evaluates report from the same pure local builder, compares durable `recovery_evidence_heads` and linked decision, checks proposal identity and rechecks head/proposal/checkpoint after the story read. It does not call `run_recovery_replan_loop`; no provider/network or audit/forecast/proposal writes at this read surface. A valid proposal not yet published on the current evidence cannot be invented; direct user to Today. Today and Coach already own their existing recovery lifecycle. No reset migration; rollback by reverting PR, no DB edits. Cross-request agreement is only for the same selected date, plan/reconciliation/evidence revisions; transitions between observations can legitimately change the action.

## RED/GREEN matrix

| Acceptance | RED | Candidate evidence |
|---|---|---|
| Expected absent fact keeps upstream review/sync | two failures in test_today_decision_story | explicit whitelist; actual candidates, stale projection and mutation remain blocked |
| Injury guard applies before review | one failure | new conflicting-evidence fixture |
| Overview uses same current proposal as Today/Coach without writes | no decision_story in response | actual scratch DB proposal and plan projection, canonical Coach adapter, exact ref, forbidden loop/save, changed report + stale revision countertests |
| Diagnostic TSB not a competing imperative | old text combines `придерживайтесь плана` and `Снизьте интенсивность` | test_daily_outlook_is_diagnostic_not_a_second_training_decision |
| 1280/390 visible shared action and proposal reachable in Today | new E2E scenario | same synthetic payload with actual schema; no proposal POST before confirmation; mismatched ref hides card |
| Existing claim/readback/API contract | existing suites | targeted recovery evidence/transfer contract, TS extractor, build/lint, E2E; full CI pending |

ASR-REL-1, ASR-REL-2, ASR-MOD-2, ASR-PERF-1; ADR-0001/0011 web-first; existing #557, #610, #552 contracts. One bounded slice across source composition, read-only Overview and existing UI; no broad refactor. User accepts merge independently after CI and review. #792 remains open until actual daily use acceptance.

## Evidence bundle and findings

Current-head exact SHA, CI and independent review recorded in PR after commit. No live server or personal data touched; quality of free-form Coach LLM text not asserted (deterministic context is verified). Final local evidence: 348 extended smoke/contract tests, 7 browser tests, Ruff, Next lint/build, TS artifact and diff check green. Full CI and review pending in linked ExecPlan. Native review rounds 0; no major findings claimed until checker.
