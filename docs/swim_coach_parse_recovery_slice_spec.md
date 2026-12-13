# Slice Spec: Swim Parse Recovery (#890)

Linked from `docs/swim_coach_parse_recovery_execplan.md`; maintained per `docs/templates/slice_spec_review_template.md`.

- Issue / PR: #890 / PR to be opened from `opencode/issue-890-swim-parse-recovery` (URL + head SHA recorded in PR body and final issue comment)
- Author / checker / merge owner: Author OpenCode (explicit user authorization 2026-12-13, isolated worktree); checker independent review round on PR; merge owner repo owner
- Date: 2026-12-13
- Candidate head SHA: see branch head at PR time

## Change Class

- Class: A — Full
- Rationale: issue #890 classifies Class A; touches provider integration boundary and a new cross-module diagnostic contract.
- Automatic escalation triggers checked: live-provider integration (read/write via swim draft tools, no new external write authority); no data migration, schema, identity, or persistence-semantics change; no new persistent state; new cross-module contract fields are additive/optional.
- Review budget used: 1 / 2 rounds (round 1 full-diff on `efb19cd`; next review scoped delta since `efb19cd`)
- Review trigger mode: manual
- Review acceptance head SHA: pending
- Review budget exception: N/A

## Scope

- Behavior that changes: swim parse failures distinguish truncated (explicit length-family finish), broken JSON, empty arguments, and schema errors, with specific texts and a continuation action; one bounded recovery re-parse after a revision readback; swim turns may use `SWIM_COACH_RESPONSE_MAX_TOKENS` (default 4096) instead of only the global cap.
- Files/modules in scope: `models/ai_providers.py`, `models/ai_coach_runtime.py`, `models/swim_coach_tools.py` (only if a test proves a needed readonly touch — currently none planned), `api/swim_coach_service.py`, `config/settings.py`, tests under `tests/smoke/`, this spec + ExecPlan.

## Non-goals

- Behavior deliberately unchanged: global `AI_RESPONSE_MAX_TOKENS`; ordinary Coach chat paths; workout schema and validation rules; pool-length clarification precedence; unverified-claim code; provider payment/failure texts; library save and device send (remain unavailable to coach tools).
- Deferred work and owner: splitting a parse across turns, raising caps beyond 4096, or per-model output-capability negotiation — follow-up issue only if post-merge evidence shows continued truncation at 4096.

## Definition of Done

- [x] Acceptance criteria observable in tests (RED matrix below).
- [x] Required tests/checks named and green: focused suites + issue smoke baseline + ruff on touched files.
- [x] Merge and cleanup owner assigned: repo owner merges; author removes worktree/branch after merge.

## Public Contracts

- API/SSE event contract (`api/swim_coach_contract.py`, `web/lib/types.ts`): changed compatibly — `code` was already `str | null`; new values are `swim_coach_parse_truncated|_invalid_json|_empty_arguments|_schema_error`. No extractor regeneration needed; verify `contract:extract -- --check` stays green because contract source is unchanged.
- Python provider/runtime contracts: changed compatibly — optional `finish_reason` outcome key, optional per-call `arguments_error`, optional keyword-only `max_tokens_override`; absent on happy paths.
- Database, TypeScript types, configuration: configuration adds env-overridable `SWIM_COACH_RESPONSE_MAX_TOKENS` (default 4096); DB and TS unchanged.

## Failure, Reset, Rollback, Idempotency

- Failure modes and safe result: broken JSON / truncation / empty / schema errors produce no mutation, revision unchanged, specific text; provider SDK errors keep existing safe codes; unknown write outcome still surfaces via revision readback (`swim_import_stale`).
- Retry/idempotency key and duplicate behavior: one recovery attempt per turn, only when no mutation occurred and readback revision equals expected; `request_id` + mutation key machinery unchanged; retry cannot double-apply because first attempt wrote nothing.
- Rollback procedure and proof: revert branch/merge commits; setting removal restores old caps; proven by focused tests on restored tree if exercised.
- [x] Does this add **new persistent state**? No — diagnostics are transient plus one safe log line.
- [x] Does **full reset** remove every row/artifact/cursor introduced here? N/A — none introduced.
- [x] Restart and partial-failure recovery are covered: recovery is in-turn only; restart keeps source draft intact at prior revision (existing readback tests).

## State Boundaries and Identity

- Source of truth and owner: draft store revision (`data/swim_import_store.py`) read via `get_draft`; swim service owns retry decision.
- Stable identity/provenance keys: `import_id`, `request_id`, draft `revision`; unchanged.
- Cursor/checkpoint lifecycle: N/A.
- Concurrency and stale-write behavior: recovery gated on actual revision equality; final readback can still overwrite code with `swim_import_stale`.

## Evidence Boundary Matrix

| Identity | Time/provenance | Evidence state | Fallback | Expected result / falsifier |
| --- | --- | --- | --- | --- |
| current draft revision == expected | same turn, before retry | broken JSON or length finish on parse/patch | one recovery call | complete parse revision+1; falsifier: provider called >2 times |
| current draft revision == expected | same turn | empty `{}` or schema-invalid JSON | no retry | specific failure text, revision unchanged; falsifier: provider called twice |
| revision moved externally | between attempt and recovery | any parse failure | no retry | no second provider call, stale outcome; falsifier: any recovery call recorded |
| clarification context missing only | first parse attempt | valid JSON, context errors only | existing clarification | pool-length question, code unchanged precedence; falsifier: specific parse code overriding clarification |

## RED Matrix

| Acceptance criterion / invariant | RED test or probe | Expected failure | GREEN evidence |
| --- | --- | --- | --- |
| Distinguish truncated / broken / empty / schema; preserve safe reason + finish_reason; no raw payload leakage | Stub-SDK adapter tests (chat + Responses + Anthropic) and in-memory probe | `{}` with no marker, finish reason dropped | `arguments_error`/`finish_reason` present only when earned; canaries absent from outputs/logs |
| Full week restored after pool-length clarification; 3 workouts, nested repeats, breaths+seconds rests, one new revision | API tests: stub DeepSeek truncates once then completes (parse button); dialogue variant answers clarification then recovers | generic failure, revision 0 | revision 1, 3 workouts on fresh readback, exactly one applied parse |
| Prevent/correct incomplete long-program answer; cost bounded | Same tests assert swim cap on outbound request and provider call count ≤2 per turn | outbound uses only global 1800; no correction path | outbound swim cap applied; at most one extra call, only on broken arguments |
| Failure honesty: specific reason + action; no limit claim without explicit finish; no empty-draft scavenger text on no-change | API tests: double truncation, broken-without-length, empty, schema | generic `swim_coach_tool_failed` text for all | four specific texts/codes; limit wording only with length finish; source-saved + action present |
| Revision safety: no partial doc, no duplicates, no blind retry | API test with external revision bump between attempts; existing mutation-limit tests | retry would call provider despite moved revision | no retry call; stale outcome; revision counts unchanged |
| Compatibility: clarifications, provider errors, other adapter consumers | Issue smoke baseline + touched suites | baseline green before change (characterization) | same suites green after, except documented schema-code expectation update |

## ASR / ADR Traceability

- ASRs affected from `docs/architecture/asr_catalog.md`: reliability of provider-boundary handling and safe failure reporting for swim coach turns; no new ASR proposed.
- ADRs reused or required: none new; additive diagnostics at existing adapter boundary.
- Tactic and trade-off: fail-closed classification at the service layer, bounded single retry, swim-scoped cap instead of global change.
- New architecture boundary discovered during review: pending review.

## Delivery Slices

1. Adapter diagnostics (RED→GREEN): stub-SDK tests, shared parse helper, `finish_reason` preservation, `max_tokens_override` in adapters.
2. Runtime propagation (RED→GREEN): entry enrichment + conditional override forwarding + safe log line.
3. Swim service recovery and texts (RED→GREEN): classifier, settings cap, guarded single retry, four codes/texts/actions.
4. Evidence and delivery: full focused run, ruff, plan outcomes, push, PR with `Closes #890`.

## Evidence Bundle

- Head SHA: recorded in PR
- Changed invariants: see RED matrix
- Focused and broad tests: adapter/runtime/tools suites 129 passed; `test_api_swim_coach.py` 39 passed (1 skipped, missing local `web/node_modules`); full `tests/smoke` 4828 passed, 37 skipped, 1 failed — `test_coach_load_metrics_window.py::test_performance_metrics_exclude_activities_after_athlete_day` passes standalone and as a file (4 passed), recorded as an unrelated flaky full-suite outlier; `ruff check .` clean. All commands via `scripts/run_isolated_tests.py` with the repo venv.
- CI checks/reruns/flakes: pending PR CI; the one full-suite failure above is the known flake to watch
- Lifecycle/probe evidence: pre/post probe transcripts in ExecPlan Artifacts
- Changed contracts: additive optional fields + new code strings; no TS/DB change
- Unresolved review-thread count: 0 at submission
- Residual risks and follow-ups: provider models rejecting 4096 (mitigated by env setting + existing provider-error path); real incident root cause remains length-plausible but unproven

## Review Findings

| Severity | Evidence and falsifier | Gate | Owner/status |
| --- | --- | --- | --- |
| P2 (Codex round 1) | Broken `patch_swim_import` on an existing draft entered recovery with parse-only required tools; corrected patch rejected as `unexpected_tool`. Reproduced by new RED test `test_dialogue_recovers_broken_patch_on_an_existing_draft`. | Blocking until fixed | fixed-in `c0235e4fa56b7a022fba01bdddf4916b4186614d` |
| P2 (Codex round 1) | Responses `status=incomplete` forwarded without `incomplete_details.reason`; `content_filter` incomplete classified as confirmed token exhaustion. Reproduced by RED tests (adapter mapping + swim `incomplete` classifier case). | Blocking until fixed | fixed-in `c0235e4fa56b7a022fba01bdddf4916b4186614d` |

## Native Review Rounds

| Round | Reviewed head SHA | Trigger | Findings disposition | Stop / exception decision |
| 1 | `efb19cd98fb846519beb36f954b4c961748d3507` | manual (`@codex review`) | 2×P2, both reproduced RED and fixed-in `c0235e4fa56b7a022fba01bdddf4916b4186614d`; focused suites green after fix | continue — scoped delta review since `efb19cd` only (budget 2 full rounds max; this delta counts within round 2) |

## Final Verdict

- Verdict: pending delivery
- Blocking findings remaining: none known
- Review rounds used: 0
- Accepted risk or follow-up issue: none accepted yet
- Merge owner final gate: repo owner
- Post-merge sync/branch/worktree/progress cleanup: author removes worktree + branch after merge confirmation
