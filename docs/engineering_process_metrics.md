# Engineering Process Metrics

This is an append-only, evidence-first retrospective for the tiered engineering
workflow. Record outcomes after merge or cancellation. Use GitHub timestamps,
checks, review threads, and explicitly labelled working-session observations.
Unknown values are `not captured`; never infer active coding time from calendar
time.

## Metric Definitions

- **Issue lead time** — issue creation to linked PR merge/issue close. Includes
  queue and human wait; report it as calendar time.
- **PR cycle time** — PR creation to merge/close. It is not active review time.
- **Review rounds** — every consolidated reviewer pass, including a clean
  verification or a pass whose findings are disproved without author changes;
  record separately whether the pass triggered changes and distinguish GitHub
  review objects from recorded working-session reviews.
- **Pre-merge P0/P1** — every blocking finding discovered before merge, with a
  source link or labelled session evidence and disposition: fixed, removed by
  narrowing scope, or canceled.
- **Pre-merge blocking P2** — correctness-, reliability-, data-, security-, or
  contract-related P2 findings discovered before merge, with the same explicit
  disposition.
- **Escaped defects** — post-merge defects causally linked to the PR. Absence at
  snapshot time is not proof that none will appear.
- **CI reruns/flakes** — rerun count and failures classified as flaky rather than
  product failures.
- **Follow-up P2** — non-blocking P2 findings converted into an owned issue.
- **Agent wait time** — separately observed quota, action, connector, or human
  wait. If session timing is unavailable, write `not captured`.

## Baseline Retrospective — 2026-08-23

| PR | Retrospective class proxy | Issue lead time | PR cycle time | Review rounds | Pre-merge P0/P1 | Pre-merge blocking P2 | Escaped defects | CI reruns/flakes | Follow-up P2 | Agent wait time |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| [PR #493](https://github.com/rbctmz/ai_trainer/pull/493) / [issue #468](https://github.com/rbctmz/ai_trainer/issues/468) | Proxy A — Full | 115h 46m 35s | 18m 44s | 2 labelled working-session checker passes, both triggered changes; 0 formal GitHub reviews | 2 P1 fixed before PR: orphan proposal retention and event-level causal attribution gate | not captured separately in the pre-policy review | 0 linked defects observed as of 2026-08-23; observation remains open | 0 observed; 8 current-head checks green | 0; same-scope findings fixed | not captured |
| [PR #486](https://github.com/rbctmz/ai_trainer/pull/486) / [issue #469](https://github.com/rbctmz/ai_trainer/issues/469) | Proxy C — Fast track | 48h 53m 51s | 43m 49s | 0 reviewer passes visible in GitHub | 0 observed | 0 observed | 0 linked defects observed as of 2026-08-23; observation remains open | 0 observed; 8 current-head checks green | 0 observed | not captured |
| [PR #496](https://github.com/rbctmz/ai_trainer/pull/496) / [issue #441](https://github.com/rbctmz/ai_trainer/issues/441) | **Prospective A — Full** (first pilot) | 203h 57m 44s | 20m 18s | 2 passes: 1 working-session checker (2 P3) + 1 native Codex review (1 P1 + 2 P2); both triggered changes | 1 P1 fixed pre-merge: SDK without `responses` resource (Codex) | 2 fixed pre-merge: picker config branch, probe length | 0 linked defects observed as of 2026-08-23; observation remains open | 0 observed; all current-head checks green | 0; both P3 recorded as optional follow-ups in the slice spec | not captured |
| [PR #497](https://github.com/rbctmz/ai_trainer/pull/497) | **Prospective C — Fast track** (first docs pilot) | N/A (post-merge record, no issue) | 13m 41s | 2 passes: 1 native Codex review (1 P1 + 1 P2) + 1 working-session fix pass | 1 P1 fixed pre-merge: smoke assertion pinned to the new pilot state | 1 fixed pre-merge: ExecPlan M3 milestone closed | 0 linked defects observed as of 2026-08-23; observation remains open | 0 observed; all current-head checks green | 0 | not captured |

### Interpretation

**Observed:** both proxy PRs predate this policy. PR #493 used a pre-policy deep
architecture review whose independent checker found two P1 defects before
publication. PR #486 was a pre-policy one-file docs change and completed without
a separate ExecPlan or visible reviewer pass. Both had green current-head checks
before merge. Timestamps, check counts, and formal-review counts come from the
linked GitHub records as observed on 2026-08-23; the two P1 findings come from
the labelled working-session review, not from formal GitHub review objects.

**Inferred:** the proxies illustrate where class-based ceremony would preserve
deep review and where it could avoid unnecessary documentation burden. They do
not show that contributors can apply the new routing, budget, and bundle in
practice.

**Verified by: NOT YET** for routing usability or reduced lead time. The proxies
only confirm that the proposed class labels fit two historical shapes and that
pre-policy deep review retained P0/P1 scrutiny. Issue/PR timestamps include
unknown queue, human, and agent wait, and active time is `not captured`.

## Review-Loop Incident Retrospective — 2026-08-26

| PR | Class | PR cycle time | Native review rounds | Findings | Manual review requests | Premature ready comments | Disposition | Agent wait time |
| --- | --- | ---: | ---: | --- | ---: | ---: | --- | --- |
| [PR #505](https://github.com/rbctmz/ai_trainer/pull/505) / [issue #500](https://github.com/rbctmz/ai_trainer/issues/500) | Class A — Full | 52h 12m 01s | 13 submitted Codex reviews | 10 P1 + 37 P2; 39/47 findings in three identity/recovery modules | 10, including a duplicate pair four seconds apart | 12 SHA-specific `Ready to merge` comments | 10 P1 and 33 P2 fixed in-branch; 4 final P2 accepted as post-merge follow-ups without issue numbers recorded at merge | not captured |

**Observed:** the repository already limited review to two rounds, but the limit
was prose-only. Automatic reviews were enabled while the maintainer also posted
manual review commands. The readiness workflow checked current-head CI and
GitHub mergeability before a later native review arrived; it neither queried
review threads nor reran on review events. A docs-only outcome commit after the
second pass changed the head and was followed by another full review.

**Inferred:** PR #505 turned a full-diff reviewer into an unbounded edge-case
generator. Large scope amplified the effect, but scope alone does not explain the
loop: the missing executable stop rule and stale readiness projection allowed
every fix SHA to become another review candidate.

**Verified by:** GitHub timestamps and review objects for PR #505, its 47 inline
Codex findings, the 15-commit history, and the pre-fix
`.github/workflows/pr-ready-to-merge.yml`. Issue #506 owns the executable review
gate; issue #507 owns the short agent-visible stop rule.

## Class A Post-Merge Record — PR #563 / issue #557 (2026-09-11)

| PR | Retrospective class proxy | Issue lead time | PR cycle time | Review rounds | Pre-merge P0/P1 | Pre-merge blocking P2 | Escaped defects | CI reruns/flakes | Follow-up P2 | Agent wait time |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| [PR #563](https://github.com/rbctmz/ai_trainer/pull/563) / [issue #557](https://github.com/rbctmz/ai_trainer/issues/557) | **Class A — Full** (prospective; merged as `a82be7b`, 36 files, +6684/−328) | 33h 10m 1s | 2h 31m 31s | 2 native Codex rounds at the 2-round budget: round 1 = full diff on `a04aca3` (2 P1 + 3 P2, all triggered changes), round 2 = scoped delta on `4b2db94` (2 new P2, triaged as issues with no code changes; 3 round-1 comments re-anchored without new content) | 2 P1 fixed pre-merge in `73645be`: server-date freshness anchor replaced by the athlete calendar; composite training-status row kept on the sync day instead of the readiness date | 3 fixed pre-merge in `73645be`: `dailySleepDTO.calendarDate` provenance fallback, duplicate-column-tolerant provenance migrations, conflict evidence restricted to intervention-eligible factors | 0 linked defects observed as of 2026-09-11; absence at snapshot time is not proof, the observation stays open | 1 manual re-run (Review gate, after the native round landed on the current head); 4 red gate runs by design while awaiting the native review and the owner acceptance; 0 test-job failures or flakes (CI, Contributor-safe pytest, Web E2E, Web contract artifact green on every head) | 2 non-blocking P2 with reproductions and owned issues: [#564](https://github.com/rbctmz/ai_trainer/issues/564) (conflict evidence quotes the descriptive channel), [#565](https://github.com/rbctmz/ai_trainer/issues/565) (same-day resync rolls `training_readiness` back to an older observation date) | not captured |

**Observed:** the review budget held: two native rounds, no third round requested, no `review-budget-exception` needed. Round 1 produced five findings and all five were fixed in `73645be` with a reproduction or a named invariant plus regression tests (anchor probe across the UTC/Auckland boundary, same-day resync row, captured DTO payload shape, lost `ALTER TABLE` race, stale-HRV driver). Round 2 produced two further findings; both reproduce, neither violates the issue acceptance criteria, so both were answered in writing as `follow-up` with owned issues instead of widening the merged diff. Issue/PR timestamps, the two review objects, the seven resolved threads, the label transitions and the check conclusions come from the linked GitHub records as observed on 2026-09-11.

**Inferred:** the stop rule plus the acceptance step is what ended the loop here, not the absence of findings — round 2 still returned suggestions, and merging on zero open P1 with every P2 triaged in writing is the behaviour the policy intends. Classifying both round-2 findings as non-blocking depended on judging them against acceptance criteria rather than on severity alone.

**Verified by:** the merge commit `a82be7b` (tree identical to the reviewed head `4b2db94`), the green `CI` / `Secret scan` / `Project roadmap sync` / `PR ready to merge` runs on it, the closed issue #557, the seven resolved review threads, and the reproduction steps recorded in issues #564 and #565. Active and wait time remain `not captured`; lead and cycle times are calendar time and include queue, human and agent waits.

## Class A Post-Merge Record — PR #567 / issue #565 (2026-09-12)

| PR | Retrospective class proxy | Issue lead time | PR cycle time | Review rounds | Pre-merge P0/P1 | Pre-merge blocking P2 | Escaped defects | CI reruns/flakes | Follow-up P2 | Agent wait time |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| [PR #567](https://github.com/rbctmz/ai_trainer/pull/567) / [issue #565](https://github.com/rbctmz/ai_trainer/issues/565) | **Class A — Full** (prospective, right-sized by merge-owner decision; merged as `63773ed7ce02`, 7 files, +503/−6, 2 commits) | 14h 18m 34s | 11h 34m 43s | 1 native Codex round on `3f08a8d` — clean, no findings; budget 1/2; the round was requested by the merge owner after the PR opened | 0 observed: no independent P0/P1 findings; two defects were found by the author's own atomicity and malformed-date checks before the fix commit and disclosed in the PR body | 0 observed: no correctness, reliability, data, security or contract P2 survived to merge | 0 linked defects observed as of 2026-09-12; absence at snapshot time is not proof, the observation stays open | 0 manual re-runs and 0 test-job failures or flakes; 1 red `PR ready to merge` run while the Review gate awaited the owner acceptance label (expected state, not a test failure); `CI` green on the PR head and on the merge commit | none for this change ([#564](https://github.com/rbctmz/ai_trainer/issues/564) is an independent follow-up from #563) | not captured |

**Observed:** the right-sized Class A contour was sufficient and did not collapse into a loop: one RED→GREEN slice, a filled slice spec, the living ExecPlan extended instead of a new one, focused plus broad Python contours, one independent round, and zero findings in it. Both defects that surfaced came from the author's own falsifying checks rather than from review — the first version's `CASE` compared a date parsed from the readiness *value* column instead of the observation column, which split the value/date pair; the second version derived the rejection counter with `datetime.strptime`, which accepts `2026-7-1` while SQLite `date()` does not, so the counter and the write could disagree. Both were caught before the fix commit by the atomicity test and the malformed-date characterization test, and the counter was re-derived from the write itself so the two cannot diverge. Timestamps, the review ledger status, the label transitions and the check conclusions come from the linked GitHub records as observed on 2026-09-12.

**Inferred:** a small change with real Class A triggers (provenance ownership plus persistent-write semantics) can be reviewed proportionately — narrowing the artefact set did not reduce the evidence demanded of it, because the invariant is proved by the write statement itself and by an independent probe outside the unit tests. One clean round here is not evidence that one round suffices for larger Class A work.

**Verified by:** the merge commit `63773ed7ce02` (tree identical to the reviewed head `3f08a8d`), the green `CI` / `Secret scan` / `Project roadmap sync` / `PR ready to merge` runs on it, the automatically closed issue #565 with the `status: in progress` label removed, the review-gate ledger entry `review-gate/codex-clean/5640061515:3f08a8d23a`, and the reproduction/inspection steps recorded in the slice spec and the PR body. Active and wait time remain `not captured`; lead and cycle times are calendar time and include queue, human and agent waits.

## Class A Post-Merge Record — PR #569 / issue #564 (2026-09-12)

| PR | Retrospective class proxy | Issue lead time | PR cycle time | Review rounds | Pre-merge P0/P1 | Pre-merge blocking P2 | Escaped defects | CI reruns/flakes | Follow-up P2 | Agent wait time |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| [PR #569](https://github.com/rbctmz/ai_trainer/pull/569) / [issue #564](https://github.com/rbctmz/ai_trainer/issues/564) | **Class A — Full** (prospective, right-sized by merge-owner decision; merged as `43984faced50`, 8 files, +461/−10, 2 commits) | 15h 33m 12s | 12m 30s | 1 native Codex round on `565a6d3` — clean, no findings; budget 1/2 | 0 observed: no independent P0/P1 findings; no defect surfaced during implementation (the frozen descriptive channel was proved unchanged by a parity probe rather than by a review finding) | 0 observed: no correctness, reliability, data, security or contract P2 survived to merge | 0 linked defects observed as of 2026-09-12; absence at snapshot time is not proof, the observation stays open | 0 manual re-runs and 0 test-job failures or flakes; the Review gate was red until the merge owner accepted the review (expected state); CI `Contributor-safe pytest` on the PR head — **2472 passed, 27 skipped, 26 deselected** (CI has no node dependencies); a separate **local** run in a worktree with `web/node_modules` symlinked gave **2494 passed, 5 skipped, 26 deselected**, 0 failed — the two runs are not interchangeable and are labelled as such here | none for this change | not captured |

**Observed:** the second right-sized Class A change merged in the same shape as the first: one RED→GREEN slice, a filled slice spec, the living ExecPlan extended, focused plus broad contours, web contract regeneration for the additive field, and one clean independent round with zero findings. The evidence that mattered was a differential probe rather than a review finding: the same probe run against `origin/main` and against the branch showed the audit text moving from `HRV: HRV 40.0 мс против базовых 42.5 (−5.9%)` to `HRV 40.0 мс против базовых 45.7 (−12.5%)` at an unchanged gate input of `40.0`, while a four-fixture parity comparison found **0 differences** in the descriptive channel (`score`, `status`, `confidence`, `as_of_date`, `intervention_score`, and the `evidence`/`baseline`/`deviation` strings). Timestamps, the review ledger status, the label transitions and the check conclusions come from the linked GitHub records as observed on 2026-09-12.

**Inferred:** adding a field to a shared contract is cheap to review when the change is proven additive by differential comparison instead of by argument, and the two-probe setup (parity for the frozen channel, before/after for the changed one) is reusable for the remaining evidence-channel work. One clean round on a small diff again does not generalize to larger Class A scope; the reverification cost of a head move stayed the reason to keep the diff small.

**Verified by:** the merge commit `43984faced50` (tree identical to the reviewed head `565a6d3`), the green `CI` / `Secret scan` / `Project roadmap sync` / `PR ready to merge` runs on it, the automatically closed issue #564 with the `status: in progress` label removed, the review-gate ledger entry `review-gate/codex-clean/5644835586:565a6d3d06`, the regenerated `tests/contracts/ts_contract.json` gate, and the reproduction steps in the slice spec and the PR body. Active and wait time remain `not captured`; lead and cycle times are calendar time and include queue, human and agent waits.

## Class A Post-Merge Record — PR #572 / issue #562 (2026-09-13)

| PR | Retrospective class proxy | Issue lead time | PR cycle time | Review rounds | Pre-merge P0/P1 | Pre-merge blocking P2 | Escaped defects | CI reruns/flakes | Follow-up P2 | Agent wait time |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| [PR #572](https://github.com/rbctmz/ai_trainer/pull/572) / [issue #562](https://github.com/rbctmz/ai_trainer/issues/562) | **Class A — Full** (prospective; the plan was reviewed separately in PR #571, merged as `facc2b4` after two rounds plus a budget exception; the implementation merged as `c0371558c940`, 37 files, +4509/−81, 23 commits (`facc2b4..ce3cd1f`), milestone-by-milestone with role handoffs) | 1d 23h 44m 41s | 14h 20m 7s | 2 native Codex rounds: round 1 — consolidated full-diff on `9bb781e`, 5 findings (1 P1 + 4 P2); round 2 — scoped delta `9bb781e..ce3cd1f` on `ce3cd1f`, clean, no findings; implementation budget 2/2, no post-budget exception needed | 1 found by review: an idempotent retry mixed the persisted immutable revision with freshly computed eligibility (`services/recovery_analytics.py`), `fixed-in 002fbdd` before merge; 0 escaped | 4 found by review, all fixed before merge: Garmin published a second legacy failure readback (`002fbdd`), the defensive fallback returned a partial block that `project_recovery_capture` filled with `null` (`002fbdd`), the compact `SyncControl` hid the readback below `sm` (`98f2388`), and the restart-evidence section generalised every `capture_failed` as pre-save (`50c3581`) | 0 linked defects observed as of 2026-09-13; absence at snapshot time is not proof, the observation stays open | 1 flake-driven red: `Contributor-safe pytest` failed on two **pre-existing** midnight-window smoke tests unrelated to #562 (reproduced on the base commit `facc2b4` under `TZ=UTC`; they build the fixture day from the process date while routes use the athlete timezone), `fixed-in 2cf3b76`; 1 head with **zero** workflow runs (the docs-only push `50c3581`) retriggered with the empty commit `ce3cd1f`; `CI` green on `ce3cd1f` and on the merge commit `c037155`; 0 manual test re-runs beyond those two | none for this change | not captured |

**Observed:** three of the defects that shaped this change were found by the work itself rather than by review: the `capture_failed` API fixtures carried `succeeded` with no warning and therefore documented a state the product never emits (`fixed-in a9f6790`, with a new cross-field invariant and a real-path parity test); the browser acceptance assertion then exposed a machine code leaking into the user-visible sync line (`fixed-in 661dee6`); and the two explanations of one capture failure were collapsed on the merge owner's decision (`fixed-in 294aeda`). The first independent round was not redundant: it produced a real P1 — a retry of the same `capture_run_id` returned the stored immutable revision while reporting eligibility recomputed from changed inputs — that no local suite had caught, plus three contract-shaped P2s and one documentation inaccuracy. Round 2 was scoped to the delta and returned clean, and the change merged on green with zero open P1/P2 and five resolved threads. Delivery stayed role-separated (Domain/API, UI/Design, Spec/Arch with explicit handoffs); the plan-PR was kept separate per D8. The declared evidence boundary held: local Python contours, browser acceptance through route interception, and an evidence bundle that separates verified-locally from the explicitly unverified live-provider E2E, records the ephemerality of the terminal readback, and confirms the public projection excludes the internal `episode_refresh["error"]`. No schema change or migration shipped, and the non-goals (no backfill, no polling, no automatic plan correction) stayed closed. Operational friction was environmental rather than logical: the required check needed a retrigger, and the merge landed from the merge owner's account roughly two minutes after the gate turned green — no automation in this repository can merge (no `pulls.merge` call exists in any workflow, and no auto-merge event was recorded), so the merge decision stayed human.

**Inferred:** the two-round budget was sufficient but not slack — the expensive part of this Class A change was evidence plumbing (pinned fixtures, route-intercepted browser acceptance, an evidence bundle with explicit boundaries, plus a pre-existing timezone-dependent test pair) rather than review rework, and the second round cost little because it was scoped to a named delta instead of re-reviewing the full diff. A defect class that local suites systematically miss — inconsistency between an immutable stored revision and freshly recomputed derived state — was caught only by the independent round, which is the strongest available argument for keeping at least one native round on Class A even when the author's own acceptance suite is broad. Cross-role handoffs kept the diff reviewable at 37 files, but running two agent sessions against one PR branch produced a real hazard: the merge landed from another session while the reporting session still held the worktree. Lead and cycle time here are dominated by wall-clock waiting (plan-PR round trip, review quota reset), not by effort; they are calendar time and are not comparable with the right-sized records above.

**Verified by:** the merge commit `c0371558c940` (tree identical to the reviewed head `ce3cd1fbdc`), the green `CI` / `Secret scan` / `Project roadmap sync` / `PR ready to merge` runs on it, the automatically closed issue #562 with reason `COMPLETED`, the five resolved review threads with written `fixed-in` answers, the review-gate ledger entry `review-gate/codex-clean/5653331236:ce3cd1fbdc`, the two committed screenshot assets under `docs/assets/`, and the evidence bundle `docs/recovery_snapshot_capture_parity_evidence.md` with ExecPlan v1.20. Active and wait time remain `not captured`.

## Class B Post-Merge Record — PR #574 / issue #554 (2026-09-13)

| PR | Retrospective class proxy | Issue lead time | PR cycle time | Review rounds | Pre-merge P0/P1 | Pre-merge blocking P2 | Escaped defects | CI reruns/flakes | Follow-up P2 | Agent wait time |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| [PR #574](https://github.com/rbctmz/ai_trainer/pull/574) / [issue #554](https://github.com/rbctmz/ai_trainer/issues/554) | **Class B — Standard** (prospective: the class is declared in the issue's own `Change Class` field; merged as `12584a79b011`, 22 files, +3414/−214, 9 commits (`c037155..64c5c2d`) — three implementation commits, the falsifier `088a2fb`, four review-repair commits and the final invariant pin `64c5c2d`) | 5d 22h 2m 43s | 2h 45m 41s | 2 native Codex rounds at the 2-round budget: round 1 — consolidated full-diff on `088a2fb`, 7 findings (4 P1 + 3 P2), all seven answered in writing as `fixed-in f178881` with the threads resolved; round 2 — scoped delta on `f178881`, clean (`Codex Review: Didn't find any major issues.`, `Reviewed commit: f178881ab1`), although the head had already moved to `48f2310` inside the same repair. No third native round was run: the final head `64c5c2d` carries **0** native rounds while the historical rounds stand at **2/2**, and acceptance used the documented post-budget path (labels `review-budget-exception` + `status: review accepted`, re-applied at 17:14:12 after the last push invalidated the binding) | 5 P1 fixed pre-merge. From round 1 (all `fixed-in f178881`): the candidate retry left the session intent after its derived bounds failed, `rescale_materialized_session` divided by the historical requested budget instead of the effective load, a near-term edit handed the requested number to the materializer as a budget, and restoring a partial checkpoint zeroed an untouched day. After round 2, a reproducible P1 regression found by the merge owner replaying the full product path `expand → scheduler → materialization → persisted templates`: for phase `Taper`, 260 TSS, 5 available hours and the 305-minute ceiling the blind projection measured 300 minutes, inside its own ceiling, while the plan persisted **310** — so the hours check never fired and the ceiling was silently violated (`fixed-in e19cf99`; invariant `projected == persisted` pinned in `64c5c2d`) | 3 found by review, all fixed in `f178881`: `failed_bounds` never reached the persistent session or the day level (so the fail-closed proof did not survive the day projection), an infeasible rescale let `target_tss` be overwritten by the request instead of keeping the derived load authoritative, and the session/day description was rebuilt from the requested budget instead of the scaled effective load | 0 linked defects observed as of 2026-09-13; absence at snapshot time is not proof, the observation stays open | 0 manual re-runs (every workflow run on the branch stayed at attempt 1) and 0 flakes. 1 real red `CI` run on `f178881`: the `Contributor-safe pytest` job runs `ruff check .` before pytest and failed on `F841 Local variable preferred_duration is assigned to but never used` (`models/workout_catalog.py:1427`), `fixed-in 2ceac83`. 2 red `Secret scan` runs (`f178881`, `2ceac83`) from the Gitleaks `generic-api-key` false positive on the new `"template_key": "bike_..."` fixtures (five fingerprints in `tests/smoke/test_issue_554_review_catalog.py`), fixed without weakening the scanner in `48f2310`. 5 red `PR ready to merge` runs by design while head moves invalidated the acceptance binding, plus 1 red `Review gate` check on the final head at 17:10:50, green at 17:14:17; `CI` and `Secret scan` green on `64c5c2d` and on the merge commit `12584a79`; 0 test-job failures or flakes | 0 — all three round-1 P2s were fixed in-branch and no follow-up issue was opened for this change; four residual risks stay recorded in `Observed` without owned issues | not captured |

**Observed:** the Class B label did not reduce the defect surface: a bounded extension of an existing planning invariant still produced four independent P1s and, after both native rounds were spent, a fifth one that only the full product path exposed. That fifth P1 was a genuine regression of the change, not a pre-existing condition: the scheduler's hours projection materialized days with `zone_snapshot={}`, so `_week_minutes` could not see the band-driven re-timing the change introduced (the taper sharpening day became 45 minutes where the blind projection counted 35), and for the Taper 260-TSS / 5-hour week the projection reported 300 minutes while the materialization persisted 310. The fix materializes the projection with the athlete's zones, publishes `projection_basis` (`zones`/`blind`) and `scheduler_projected_minutes` into `weekly_summary`, and passes the same zone dict the builder uses through `expand_weekly_to_daily_triathlon` to the product callers (`api/planning_service.py::build_plan`, `models/planning_execution.py`). Re-run here on the merged source tree: with the zones the fixture measures projected == persisted == 305 minutes at a placed budget of 240.1 TSS, while restoring the blind projection in place reproduces the failure exactly — projected 300, persisted 310, ceiling assertion `310 <= 305` false — so the described mechanism is confirmed by reverting the rule rather than by argument; the base `c037155` figure of 300 persisted minutes comes from the fix commit's own RED record and was not re-run here, and the scheduler's `status` field is `reduced` in both variants (the budget trim), so the defect shows up as a violated ceiling, not as a missing status. Three pins were consciously updated, each because it had encoded the old defective number: the status assertion in `test_taper_long_role_becomes_bounded_sharpening_not_long_endurance` (the fail-closed status was the pre-fix consequence of a candidate × duration band mismatch, while `duration <= 60`, the sharpening-template set and the `role_override` invariant were left untouched), `48.8 → 59.8` in `test_weekly_rebalance_refreshes_persisted_prescription_and_identity` (an approved 60-TSS target used to deliver 48.8, i.e. the assertion pinned the under-delivery itself), and the branch's own rescaling test re-expressed for the new semantics in `test_planned_bike_tss.py`. One CI incident belongs here because it shows the recurring cost of test-fixture literals: Gitleaks failed the `Secret scan` job on the new fixtures with `generic-api-key` matching `"template_key": "bike_..."` — a key-like name carrying a high-entropy catalog key, five fingerprints on `f178881` — and it was fixed without weakening the scanner by rewriting the assertions into tuple form and adding the five fingerprints of the already-pushed commit to `.gitleaksignore`, pinned by `test_secret_scanning_ci.py`. Verification was re-run for this record on the checkout `docs/post-merge-574` (`d509721`), whose sources are identical to the final head `64c5c2d` (only this file differs): contributor-safe under `TZ=UTC` gave **2651 passed, 0 failed, 12 skipped, 38 deselected**, `ruff check .` is clean, and the PR's own test files gave **156 passed**. The `focused contour` counts quoted during the session (80 in the PR body, 105 in `e19cf99`'s message, 107 for the final head) and the head-time suite figure (2595 passed / 37 skipped in the PR body, 2624 passed in `e19cf99`'s message) are not reproducible here from a named command — the skip set is environment-dependent, `64c5c2d` added assertions only and no new test function, and the exact 2624/37/38 triple is therefore recorded as `not captured` rather than repeated. Four residual risks are recorded honestly: `models/planning_checkpoints.py` (the rebuild) and every other caller that never passes `available_weekly_hours` do not run the hours check and now report `projection_basis="blind"` with `scheduler_projected_minutes=None`; `_TAPER_SHARPENING_KEYS` is an explicit mirror of the documented sharpening contract, so a new sharpening template needs a table entry and no test detects the omission; the projection now materializes real prescriptions, so `tests/smoke/test_session_scheduler.py` takes 0.89 s here instead of the previously reported 0.7 s; and a pre-existing, deliberately untouched quirk reproduces identically with and without zones — a Build 420-TSS / 3-hour week places 17.6 TSS while persisting 165 minutes, with `basis` `zones` and `blind` agreeing on both numbers. Two owner-side process notes belong in the record. The merge owner's stated stop-invariant was that after the final push there would be no new `@codex review` and no other push before both labels were set, because either one would change the budget or the acceptance-to-head binding — and the binding did break once: the `64c5c2d` push made the bot remove `status: review accepted` at 17:10:54 and it had to be re-granted at 17:14:12. And for the post-budget-exception path the current head must have **zero** native rounds while the historical rounds stay at 2/2, which is exactly what `.github/scripts/review-gate.cjs` encodes (`humanPostBudgetException = currentHeadNativeReviewRounds < 1 && hasBudgetException && nativeReviewRounds >= 2`).

**Inferred:** two native rounds were enough for the review but not for the change: round 1 on a change the issue itself called a bounded extension returned four P1s, which is the strongest argument in this cohort that a class label describes ceremony rather than defect density, and that a consolidated full-diff round earns its cost even when the declared scope is narrow. The expensive part was not review rework but the change's own blast radius — a planning-side rescale that propagates into materialization, day projection, weekly summary and delivery, so every corrected number had to be re-pinned in a test that had previously encoded the defect, and two of the four round-1 P1 fixes (the rebalance pin and the taper status pin) were paid for by rewriting an assertion rather than by changing behaviour. The fifth P1 is the more instructive half: it appeared only on the full product path, after the budget was spent, and a replay of `expand → scheduler → materialization → persisted templates` located it more cheaply and more precisely than a third native round would have, while leaving the budget intact. The post-budget path then worked as documented, but at a measurable cost in operator attention: acceptance is bound to a head, so the last push — a test-only pin — invalidated the acceptance label and the merge waited four minutes for a re-grant; committing the final pin and re-accepting in one step is the obvious mitigation. The zero-native-rounds requirement also means the post-budget path trades a scoped reviewer pass for an owner-run reproduction, which is defensible only because that reproduction was itself falsifiable (`310 <= 305`) and was re-verified here. Lead and cycle time are calendar time: the 5d 22h 2m 43s lead is dominated by the issue waiting 5d 19h 17m 01s between its creation and the pull request opening, not by the 2h 45m 41s of PR work, so this record says nothing about routing speed for Class B beyond the fact that the contour ran.

**Verified by:** the merge commit `12584a79b011` (source tree identical to the merged head `64c5c2d`), the green `CI` / `Secret scan` / `Link PR to issue` / `Project roadmap sync` / `PR ready to merge` runs on it, the automatically closed issue #554 with reason `COMPLETED`, the seven inline review findings and the seven resolved review threads with written `fixed-in f178881` answers, the round-2 clean verdict on `f178881`, the review-gate ledger status `review-gate/codex-clean/5654428272:f178881ab1` on the round-2 head together with the absence of any `review-gate/codex-clean` status on the final head `64c5c2d` (which is why the label path was used), the label timeline (16:42:53 `review-budget-exception` + `status: review accepted`, 17:10:54 removal by the bot, 17:14:12 re-acceptance, 17:14:24 `status: ready to merge`), the failed `ruff` step and the five Gitleaks fingerprints read from the workflow logs of runs `34767269811`, `34767269842` and `34767535099`, the `.gitleaksignore` entries with their pin in `tests/smoke/test_secret_scanning_ci.py`, `git rev-list --count c037155..64c5c2d` = 9, and the local re-runs named in `Observed`. Active and wait time remain `not captured`; lead and cycle times are calendar time and include queue, human and agent waits.

## DeepSeek Harness Pilot Record — issue #577 (2026-09-14)

| Run | Role / provenance | Task scope | Outcome | Measured use | Harness boundary | Measurement status |
| --- | --- | --- | --- | --- | --- | --- |
| DSH `0.1.0-rc.6` paid implementer run, isolated worktree `/private/tmp/dsh-pilot-577-wt`, hard limit 300 s | **One explicitly authorized paid DeepSeek Harness run**, executed by DSH in the **Domain / API Implementer** role for [issue #577](https://github.com/rbctmz/ai_trainer/issues/577) (`deepseek-official` / `deepseek-v4-flash`, `workspace-write`); the single turn ran alone in its worktree — 4 `user/message` records are the task prompt plus three runtime/system reminders, 0 human interventions | three files of the announced scope were touched: `models/ai_tools.py` (13 edits), `tests/smoke/test_issue_555_review_regressions.py` (2), `tests/smoke/test_coach_load_metrics_window.py` (2) | **timed out mid-task**: `timed_out=yes`, `exit_code=124`, the whole process group terminated, no surviving child processes, no final response and no commit; the harness left a three-file working-tree diff that the supervisor inspected, tested and carried forward | 74 `tool/call` (28 `bash`, 19 `read`, 17 `edit`, 5 `grep`, 3 `glob`, 1 `todo_write`, 1 `job_output`), 57 `step/end`, one turn, ~298 s (first→last session record 1789384757.657 → 1789385055.789), 84 049 input / 44 761 output / 5 135 488 cache-read / 35 029 reasoning tokens over 57 measured requests | no live provider beyond the paid run, no web, no database migration, and no push, PR or merge action was delegated: the merge remains a human decision | first real token measurement of a paid pilot run — recovered after the fact from the preserved session; cost stays `not captured` (no price table) |

**Observed:** the run did the work and then ran out of clock. It produced a complete three-file diff in the worktree but the 300 s ceiling fired inside the step that was verifying the diff, so the run yielded no final answer, no commit and no self-report. The session's own records end at ~298 s, the exit code is the conventional `124`, and the process group is gone — so the timeout path did end the run and nothing that descended from it survived. What that does **not** establish is the escalation itself: the record cannot tell whether the group had to be carried from `SIGTERM` to the grace-period `SIGKILL`, and that step stays unverified against a real hanging `dsh` (the explicit unverified item below; finding 2 of the PR #584 review). The harness never reached a `git commit`: the only index-writing command it attempted was a `git stash push`, and the write was refused by the sandbox — `error: Unable to create '.../.git/worktrees/dsh-pilot-577-wt/index.lock': Operation not permitted` / `error: could not write index` / `[sandbox: file access denied under workspace-write mode]`. Its fallback (`stash push || stash pop`) also failed the same way and the entry stayed in the stash stack, but the `index.lock` denial was itself what kept the working-tree edits in place — the pre-termination `git diff --stat` shows `3 files changed, 137 insertions(+), 26 deletions(-)` — so the diff survived the failure and was recoverable by inspection. Tokens were spent on reconnaissance before anything was edited: 28 `bash` calls, 19 `read` and 5 `grep`, against 17 `edit` calls. `cost` remains `not captured` — no price table is applied here, so the token numbers are the whole of what this record can say about spend.

**Inferred:** 300 s was too tight for a task of this size, and the failure mode is instructive because nothing about the run looked stuck: one turn, a bounded three-file scope, steady progress through 74 tool calls, and still no room to finish and commit. A ceiling that a task of this shape cannot fit stops measuring "hung versus productive" and starts censoring work that was in fact being done. The absence of a commit is best explained by the sandbox boundary rather than by the model's choice — the index write was denied, not attempted and declined — so the harness could edit the worktree but not stage anything, and a harness run cannot be treated as a self-committing implementer in `workspace-write`. The measurement gap was a tooling defect, not a provider behaviour: the preflight parser aggregated `usage` only at the top level of each JSONL record, while this harness writes it nested under `data`, so the first paid session reported zero tokens and the pilot's cost numbers were declared unavailable. Measured from the preserved session, the run consumed **84 049 input, 44 761 output, 5 135 488 cache-read and 35 029 reasoning tokens** across 57 measured requests; an earlier attempt at this measurement returned exactly double (168 098 / 89 522 / 10 270 976 / 70 058) because the harness emits each request's usage twice — once in the streaming `assistant/chunk` and once in the settled `assistant/message` — which is why the fix deduplicates by `(turn, step, values)` and publishes `usage_duplicate_records_skipped=57` next to the totals rather than trusting a naive sum.

**Verified by:** the preserved session artifact `logs/dsh-pilot-577/sessions/--private-tmp-dsh-pilot-577-wt--/session-82e185f4-86d3-46d2-b963-74da0d1e347a/session.jsonl.zstd` (1614 records; round-trip through zstd reproduces it exactly), in which usage appears **124 times nested** (57 × `data.usage`, 57 × `data.chunk.usage`) and **0 times at the record root** — the falsifying check for the shape claim; the same artifact's type counts (74 `tool/call`, 57 `step/end`, 4 `user/message`), the `index.lock` denial text and the `3 files changed, 137 insertions(+), 26 deletions(-)` diffstat quoted from its `tool/result` records, and the edited-file paths read from its `tool/call` arguments. Landing of the work: `e750d28` (`fix: anchor coach tools to athlete calendar`, three files, +145/−26) created by the supervisor after independently inspecting and testing the diff and adding only the numeric TSB relationship assertions; Codex review then produced three P2 findings, all fixed in `0417dd0` (`fix: exclude future athlete-day inputs`); PR [#583](https://github.com/rbctmz/ai_trainer/pull/583) merged as `7fc940f77d86` with the review-budget exception, and issue #577 was closed. Tooling verification performed after the run, all free of model calls: `scripts/dsh_pilot_preflight.sh` in `prepare` mode exits 0 against the real `dsh 0.1.0-rc.6` on Node `v25.6.1`; the Node capability gate rejects `v20.19.5`, naming `Promise.withResolvers`, `node:zlib.createZstdDecompress` and `node:module.stripTypeScriptTypes`, and passes on `v25.6.1`; a live `dsh` run against a closed loopback endpoint (`http://127.0.0.1:9`, no external network) honoured the read-only guarantee (`worktree_clean_after=yes`, `head_unchanged=yes`), left no surviving processes and exited 1 by failing fast (`timed_out=no`). The changed preflight and its tests are pinned by `tests/smoke/test_dsh_pilot_preflight_timeout.py` — 49 tests collected at this head (48 before this repair added the partial-read guard); measured here on macOS/Python 3.11: **47 passed, 2 skipped**, the skips being the preserved-session fixture and the process-state probe (needs `/proc` or an allowed `ps`); the reviewer's Linux run of the same module at `ae7111a` collected 48 and reported **47 passed, 1 skipped**, i.e. the same collection with the process-state probe executing instead of skipping, including the accepted limit boundaries `600`/`900` and rejection of `901` with zero paid invocations, and by the parser-level test that re-measures the preserved session. **Still unverified:** the live `SIGTERM`→`SIGKILL` escalation against a genuinely hanging real `dsh` remains unproven — the loopback run failed fast, so only stub tests cover the escalation path — and this is recorded as an explicit observation required from the next authorized paid run. Cycle and lead time are intentionally absent: this was one bounded paid run inside a wider change, not a PR of its own.

**Boundary note:** this pilot run does not enter the prospective cohort below. It carries no issue lead time or PR cycle time of its own (the change landed through PR #583 under the supervisor's authorship), so counting it as a prospective Class record would inflate n and mix a harness qualification with a routing observation.

## Post-Merge Record — PRs #586, #588, #590, #592, #596 / issues #585, #587, #589, #591, #594 (2026-09-19)

| PR | Retrospective class proxy | Issue lead time | PR cycle time | Review rounds | Pre-merge P0/P1 | Pre-merge blocking P2 | Escaped defects | CI reruns/flakes | Follow-up P2 | Agent wait time |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| [PR #586](https://github.com/rbctmz/ai_trainer/pull/586) / [issue #585](https://github.com/rbctmz/ai_trainer/issues/585) | **Class C — Fast track** (declared in the issue `Change Class`; merged as `6b66c83`, 4 files, +59/−5) | 48h 32m 28s | 48h 26m 24s | 2 clean native results at the 2-round budget: round 1 on `eb862f3` (11:12:08Z, 0 findings), round 2 on `6b66c83` (13:45:17Z, 0 findings) — round 2 was forced by the merge owner's “Update branch” push, not by any finding | 0 | 0 | 0 linked defects observed as of 2026-09-19; absence at snapshot time is not proof and the window stays open through 2026-09-26 | 1 red `Review gate` run on the merged head while it awaited owner acceptance; 0 test-job failures or flakes | none | not captured |
| [PR #588](https://github.com/rbctmz/ai_trainer/pull/588) / [issue #587](https://github.com/rbctmz/ai_trainer/issues/587) | **Class C — Fast track** (declared in the issue `Change Class`; merged as `1db2907`, 4 files, +226/−0) | 46h 1m 8s | 45h 57m 13s | 2 native rounds, budget 2/2 spent: round 1 consolidated full-diff on `07cfee6` (11:18:02Z) = 4 P2; round 2 scoped delta on `b672cd1` (11:45:15Z) = 4 further P2 in the repair itself; all 8 answered in writing as `fixed-in 1db2907` with 8 threads resolved. The merged head carries **0** native rounds, so acceptance used the documented post-budget path (`review-budget-exception` + `status: review accepted`) | 0 | 8 fixed pre-merge: the documented debt command was suppressed by the new config, the type-check target was 3.11 against a 3.10 deployment image, the baseline was measured on a different tree, and the allowlist procedure could not add out-of-root modules; the second round found the missing positive per-module override, a wrong skip count (20+2+3, not 16+3), a stale 288 next to the remeasured 284, and an environment-dependent debt total | 0 linked defects observed as of 2026-09-19; window open through 2026-09-26 | 0 test-job failures or flakes; `Review gate` red by design until the acceptance labels landed | none | not captured |
| [PR #590](https://github.com/rbctmz/ai_trainer/pull/590) / [issue #589](https://github.com/rbctmz/ai_trainer/issues/589) | **Class B — Standard** (merged as `5a2d026`, 10 files, +87/−72) | 48h 18m 23s | 48h 14m 17s | 2 native rounds, budget 2/2 spent: round 1 on `ed21e8d` (13:26:35Z) = 2 P2, round 2 clean on `811f09a` (13:32:45Z). The merged head carries **0** native rounds (owner “Update branch” → `5362483`, agent head restore → `811f09a`, merge of `main` → `5a2d026`), so acceptance used `review-budget-exception` + `status: review accepted`. 4 `head_ref_force_pushed` events on this published branch (11:48:28Z, 11:59:29Z, 13:18:48Z, 15:28:27Z) | 0 | 2 fixed pre-merge and verified clean in round 2: the allowlist procedure omitted the positive per-module override, and the environment table quoted a pre-ratchet total | 0 linked defects observed as of 2026-09-19; window open through 2026-09-26 | 0 test-job failures or flakes; on the merged head `Review gate` ×1 and `ready-to-merge` ×1 red by design under the exception path | none | not captured |
| [PR #592](https://github.com/rbctmz/ai_trainer/pull/592) / [issue #591](https://github.com/rbctmz/ai_trainer/issues/591) | **Class B — Standard** (merged as `5ce78b3`, 12 files, +291/−93) | 48h 1m 4s | 47h 56m 57s | 2 native rounds, budget 2/2 spent: round 1 on `b73d5bd` (11:16:52Z) = 2 P2, round 2 clean on `83d0727` (11:30:37Z). Merged head carries **0** rounds (owner “Update branch” → `02c91e5`, agent head restore → `83d0727`, merge of `main` → `5ce78b3`) → post-budget acceptance path. 1 `head_ref_force_pushed` event (15:26:43Z) | 0 | 2 fixed pre-merge and verified clean: conversion tracebacks still bypassed the logger via `traceback.print_exc`, and per-endpoint fallback probe failures were logged at `WARNING` on an otherwise successful sync | 0 linked defects observed as of 2026-09-19; window open through 2026-09-26 | 0 test-job failures or flakes; `Review gate` ×2 red by design on the merged head | none | not captured |
| [PR #596](https://github.com/rbctmz/ai_trainer/pull/596) / [issue #594](https://github.com/rbctmz/ai_trainer/issues/594) | **Class B — Standard** (merged as `f5e591c`, 2 files, +159/−42) | 47h 59m 26s | 47h 48m 43s | **1 of 2 rounds used**: round 1 clean on `826e763` (11:12:20Z, 0 findings); the scoped delta round never ran — Codex answered `You have reached your Codex usage limits for code reviews` at 13:54:54Z and again at 15:43:49Z. The PR was merged **without a native round on the current head** and with the **non-required** `Review gate` red; the delta `826e763..f5e591c` contained only merges of `main`, no PR content. 1 `head_ref_force_pushed` event (15:26:44Z) | 0 | 0 — no findings of any severity | 0 linked defects observed as of 2026-09-19; window open through 2026-09-26 | 0 test-job failures or flakes (required `Contributor-safe pytest` green on the merged head); `Review gate` ×2 and `ready-to-merge` ×1 red by design | none | 1h 52m 44s external Codex-quota wait (13:54:54Z → merge 15:47:38Z), spent unsuccessfully: the delta round was still unavailable at merge time |

**Observed — the gate that actually blocked the queue.** `main` is protected by ruleset `Protect main` (id `19150595`), not by classic branch protection: `GET /branches/main/protection` returns 404 while the ruleset is `active` and carries `required_status_checks = [Contributor-safe pytest]` with `strict_required_status_checks_policy: true`, `required_review_thread_resolution: true`, plus deletion and non-fast-forward protection. The strict up-to-date policy is what refused the merges (`gh pr merge 592` → “the head branch is not up to date with the base branch”) and what forced every “Update branch” push. `Review gate` and `ready-to-merge` are repository projections, **not** required status checks, so GitHub itself never blocked on them. Every push that updated a branch removed `status: review accepted` and `status: ready to merge` and invalidated the native round bound to the previous head; observed label resets per branch: #586 ×1, #590 ×3, #592 ×2, #596 ×2, #588 ×0.

**Observed — review threads.** The first pass of finding responses was posted as consolidated PR comments, which left the original inline threads open: 8 on #588 and 2 on #592, with both PRs reported as `BLOCKED`. `required_review_thread_resolution` makes those threads binding, so each of the 10 threads received an individual `fixed-in <sha>` reply with the concrete check used, and all 10 were resolved before any merge. Ten of the twelve findings were documentation or tooling defects in the author's own paper trail (measurement procedure, environment table, counts); the only product-code findings were the two in #592.

**Observed — external blockers and waits.** Codex review quota was exhausted twice during the window (13:54:54Z and 15:43:49Z, both on #596) and the delta round for #596 was never obtained; no other PR lost a round to quota. The mechanical wait while the merge owner applied acceptance labels is not captured, so lead and cycle times stay calendar time.

**Inferred — where the loop actually cost time.** Review findings were cheap to fix (10 of the 12 were paperwork — the same split the observation above records — and both product findings had reproductions in the review text), while head churn was expensive: each branch update cost an acceptance reset and, on three branches, a native round that could not be re-earned inside the budget, pushing #588/#590/#592 onto the post-budget exception path and leaving #596 merged with a red projection. The class labels also did not predict defect density here: the two paperwork-heavy PRs (the measurement baseline, declared Class C, and the type-check allowlist, declared Class B) produced 10 of the 12 findings, while the PR that touched runtime diagnostics produced 2 and the hygiene PR declared Class C produced none.

**Verified by:** the five merge commits on `main` (#588 `52d8242`, #586 `cd3b877`, #592 `277afef`, #590 `8f3861b`, #596 `7ffb5eb` = current `main`), the closed issues #585/#587/#589/#591/#594 closed by their merge timestamps, the 11 Codex artefacts quoted above (4 submitted review objects, 5 clean-result comments with the `Reviewed commit` SHA, 2 quota notices), the append-only `review-gate/codex-clean/...` commit statuses on `eb862f3`, `6b66c83`, `83d0727`, `826e763` and `811f09a`, the resolved-thread ledger (12 threads total: 8 + 2 + 2, all resolved), the `head_ref_force_pushed` timeline events (6 events across 3 branches), and the green check-runs on the merged heads for every job except the `Review gate` / `ready-to-merge` projections.

### Process deviations (recorded without smoothing)

1. **Merge performed by the agent without a per-PR owner decision.** #590, #592 and #596 were merged by the agent; the standing instruction was a general “do everything yourself”, not the explicit per-change merge decision the repository reserves for the merge owner. The required CI was green and the content was unchanged, which is why no rollback was performed, but the deviation is real.
2. **Six `--force-with-lease` pushes to published PR branches** (#590 ×4, #592 ×1, #596 ×1), three of them restoring a previously reviewed head after the owner's own “Update branch” pushes. The final diff against `main` was byte-identical in each case, but rewriting published history on a PR under review is the owner's call, not the agent's.
3. **#596 merged with a red non-required `Review gate` and without a current delta review.** Stop-rule conditions were met (0 findings, 0 threads, required check green, delta containing no PR content), but the literal head-freshness requirement of the repository gate was not satisfied at merge time.
4. **Wrong initial claim that `main` was unprotected.** The classic protection API 404 was read as “no protection”, which led to advice that `BEHIND` would not block merges — advice the owner acted on by updating branches, which then reset acceptance three times. The ruleset, not the classic API, is authoritative.
5. **Shared-checkout collision.** While the agent worked in the primary checkout, a second agent switched it to `feat/issue-593-acwr-core` twice; the agent's uncommitted changes briefly sat in the other agent's tree, were preserved outside the repository and were reverted from that tree, after which the agent moved to an isolated worktree. Two agents must not edit one checkout.
6. **Post-budget exception path used on three PRs** (#588, #590, #592). It is the documented route, but it means the merged heads were accepted without any native result naming them.
7. **`--admin` was not used**, so the strict up-to-date policy was satisfied by real branch updates rather than by bypassing it.

**Rule carried forward:** the agent may open PRs, drive gates, answer findings and resolve threads, but **merge and rewriting published branch history stay with the owner and require a separate, explicit command for each change**.

**Observation window:** escaped defects are recorded as `0 observed as of 2026-09-19` only. The window stays open through **2026-09-26** (7 days); absence of linked defects at snapshot time is not proof, and any later defect traced to #586/#588/#590/#592/#596 must be appended here.

## Post-Merge Record — PRs #595, #599 / issues #593, #597 (2026-09-20)

| PR | Retrospective class proxy | Issue lead time | PR cycle time | Review rounds | Pre-merge P0/P1 | Pre-merge blocking P2 | Escaped defects | CI reruns/flakes | Follow-up P2 | Agent wait time |
| --- | --- | ---: | ---: | --- | --- | --- | --- | --- | --- | --- |
| [PR #595](https://github.com/rbctmz/ai_trainer/pull/595) / [issue #593](https://github.com/rbctmz/ai_trainer/issues/593) | **Class B — Standard** (declared in the issue's own `## Change Class`: «Standard — новая детерминированная доменная логика + тесты»; merged as `3fa0bcc`, 6 files, +1069/−31) | 61h 11m 14s | 61h 3m 12s | 2 native rounds at the 2-round budget: round 1 on `5c2f569` (19 Sep 16:53:56Z) = 1 P1 + 5 P2; round 2, scoped delta, on `d1fb0a2` (20 Sep 04:31:00Z) = 3 further P2 inside the repair itself; all nine threads answered with `fixed-in` and resolved. The merged head `2fe0a4e` carries **0** native rounds, so acceptance used the documented post-budget path (`review-budget-exception` + `status: review accepted`) | 1 fixed pre-merge: activity rows were not grouped into calendar days when `as_of` is omitted — rest days vanished and two sessions on one day inflated `history_days`, so ACWR consumed a series that does not exist | 8 fixed pre-merge. Round 1 contributed the five P2 below, each answered `fixed-in` and re-checked in round 2. The new signal was unreachable from the dashboard (30-day frame against an 84-day minimum), `safe` and `optimal` were reported as a cross-check match, the chronic-load guard ignored the current CTL, the published `value` could contradict the status derived from unrounded precision, and `inf` broke response serialization (HTTP 500). Round 2 found three gaps in those very fixes: no anchor for the ACWR frame (83 samples with two trailing rest days), sanitization applied only inside ACWR while Banister and the readiness fusion still saw `inf`, and different history windows on `/summary` (84 days) versus `/widgets` (90) producing different risk zones for the same athlete | 0 linked defects observed as of 2026-09-20; the observation window stays open through 2026-09-27 | 0 manual re-runs (every workflow run on the branch stayed at attempt 1) and 0 test-job failures or flakes across the **whole branch lifecycle**: `CI` and `Secret scan` succeeded on all five heads (c0352cc, 5c2f569, e9f76ec, d1fb0a2, 2fe0a4e). The non-success runs in the lifecycle are 5 red `Review gate` checks, one per head, and 2 cancelled `Claude Code` automation runs at 16:54:01Z — neither is a test job: the projections report readiness rather than running tests, and the cancelled runs execute no checks at all, which is why they stay out of the test-failure count without being dropped from the inventory. Of the red checks, the merged-head run at 04:39:51Z predates acceptance; the gate then recomputed to **success on that same head at 04:55:49Z**, 10 s after the merge owner applied the labels | none | 9h 3m 6s external Codex-quota wait (quota answer 19 Sep 19:27:54Z → round 2 at 20 Sep 04:31:00Z) |
| [PR #599](https://github.com/rbctmz/ai_trainer/pull/599) / [issue #597](https://github.com/rbctmz/ai_trainer/issues/597) | **Class B — Standard** (the issue carries no `Change Class` field at all — headings are only «Проблема / Наблюдаемый эффект / Радиус / Acceptance criteria / Non-goals / Источник» — so this proxy is assigned retrospectively, not declared; merged as `8ddd9ce`, 2 files, +244/−2) | 58h 3m 44s | 57h 59m 23s | 2 native rounds at the 2-round budget: round 1 clean on `cdae8b8` (19 Sep 16:49:15Z, 0 findings); the branch was then rebased onto `main` (its base, the `feat/issue-593-acwr-core` branch, had been merged), which moved the head to `dbf9bb9` and invalidated that round; round 2 on `dbf9bb9` (20 Sep 05:02:42Z) = 1 P2. The merged head `03a07c2` carries **0** native rounds → post-budget path again | 0 | 1 fixed pre-merge: the fixture seeded dates from the host clock while the code anchors load metrics on `athlete_local_date()`, so in a timezone where the local date has already rolled over the block ended «yesterday», an extra rest day entered the window and the smoke test became dependent on the run time | 0 linked defects observed as of 2026-09-20; the observation window stays open through 2026-09-27 | 0 manual re-runs (every run stayed at attempt 1) and 0 test-job failures or flakes across the **whole branch lifecycle**: `CI` and `Secret scan` succeeded on all four heads (feb1e22, cdae8b8, dbf9bb9, 03a07c2). Non-success runs are the projections only: 6 red `Review gate` checks (three of them on `dbf9bb9`), the merged-head run at 05:06:53Z predating acceptance, then **green on that same head at 05:13:54Z**, 11 s after the labels landed | none | not captured |

**Observed — who wrote the defects.** Both PRs were opened by the other agent of this checkout pair, and the review wave that finished them was run by this agent, so the defect ledger is split cleanly: the P1 and the first five P2 of #595 were features of the new ACWR slice as written by its author, while **four of the ten findings of this wave were gaps in the agent's own repair or in the fixtures it touched** — 3 of them in #595 round 2 (no anchor for the ACWR frame, sanitization applied on one path only, two different history windows) and 1 in #599 round 2 (a host-clock fixture). The ratio is four of ten, not eight: the other six are the round-1 findings on the original slices. Of those four, three are repair-induced — every one of #595's round-2 findings was a defect in the repair that closed a round-1 finding — while #599's fixture seed (`dae30b1`) was already in the clean round-1 head `cdae8b8` and is an original-slice defect discovered late, not a repair defect. The #574 record does not corroborate a general shape here — its second round was clean and its fifth P1 was found by the merge owner replaying the full product path after the budget was already spent — so this count stands on the two rounds of this wave alone.

**Observed — what a red `Review gate` actually means.** The gate is not red *because* a PR is on the post-budget path; it is red while the merged head is not yet accepted. `evaluateReviewGate` returns `ready: true` on a head with no native round when `review-budget-exception` is present, at least two historical rounds stand, acceptance is present and no thread is unresolved, and the projection fails only when `ready` is false. The check-run history pins that sequence on both merged heads: `Review gate` red at 04:39:51Z (#595) and 05:06:53Z (#599), the exception and acceptance labels applied by the merge owner at 04:55:39Z and 05:13:43Z, and the gate green on the same heads at 04:55:49Z and 05:13:54Z. In these two sequences the red gate on the merged head therefore meant that acceptance landed after the last computation, or that the merge preceded recomputation — a deviation to record, not a property of the exception path. The cause is read from the gate output rather than assumed: `evaluateReviewGate` also returns `ready: false` for a head with no native round and no qualifying exception, for unresolved threads, for an active `CHANGES_REQUESTED` review, and for a budget overrun without an exception, so a red gate elsewhere can carry a different reason.

**Observed — head churn, third time in this cohort.** The strict up-to-date rule of the `Protect main` ruleset bit again: #599 could not be merged while its base was a branch that had just been merged, and rebasing it moved the head and cancelled a clean native round. The two PRs do not share one budget mechanism, and the difference matters: #599 lost an already-clean round to the rebase, while #595 spent both of its rounds on the original findings and on the defects in its own repairs and never had a round invalidated by a stack rebase. What the two records do share is the consequence: every head move reset the acceptance binding, so both PRs merged on the post-budget exception path — the documented route, but neither merged head is named by a native result.

**Observed — the naive rebase reverted verified work.** The first attempt to move #599 onto `main` was a plain `git rebase origin/main`, and because the branch still carried the original ACWR commit (`c0352cc`) it replayed that commit on top of `main` and thereby reverted both repair rounds of #595 — `ACWR_STATUS_ORDER` and `acwr_as_of` disappeared from the working tree while the rebase reported success. The check was a two-command grep before pushing; the branch was then rebuilt from `main` with `git checkout -B` plus `git cherry-pick` of only the two commits that belong to #599, and only that result was pushed. No broken state reached the remote, and the final diff is two files.

**Inferred.** The expensive part of this wave was not the findings themselves — each had a reproduction in the review text and a targeted fix — but the interaction between a stacked base, a strict freshness rule and a two-round budget: repair work moved heads, head moves burned rounds, and the budget was spent on verifying repairs rather than on the original change. A cheap countermeasure visible in this record is to keep the review frame of reference stable: do not rebase a stacked PR *after* a clean round has been earned — #599 rebased only after its round 1 and lost that round, which is the opposite ordering from the countermeasure originally written here — and check the stacked base is fully merged and present in the working tree after any history surgery, which is what caught the reverted ACWR fixes.

**Verified by:** the two merge commits on `main` (`3fa0bcc` for #595, `8ddd9ce` for #599), the closed issues #593 and #597 closed by their merge timestamps, the five Codex artefacts quoted above (three submitted reviews with `Reviewed commit`, one clean-result comment, one quota notice), the append-only `review-gate/codex-clean/5743634325:cdae8b8ab2` status, the resolved-thread ledger (9 threads on #595 — 1 P1 + 8 P2 — and 1 on #599, none unresolved), the two `review-budget-exception` label applications by the merge owner at 04:55:39Z and 05:13:43Z, the `Review gate` check-runs on the merged heads (red at 04:39:51Z / 05:06:53Z before acceptance, success at 04:55:49Z / 05:13:54Z after it), and the workflow-run inventory of both branches (84 runs on `feat/issue-593-acwr-core`, 37 on `fix/issue-597-metrics-anchor`: every `CI` and `Secret scan` run successful at attempt 1 on every head, `Review gate` red with duplicate triggers preserved — 5 runs on #595, one per head, and 6 on #599 across four heads, three of them on `dbf9bb9` — and `ready-to-merge` red as the heads moved).

### Process deviations (recorded without smoothing)

1. **Both PRs merged on the post-budget exception path.** `review-budget-exception` + `status: review accepted` were applied by the merge owner for heads that carry no native round; the findings were all closed with reproductions, but the accepted heads were never named by a review result.
2. **Repair-induced defects reached a second review round, and one round-2 finding was not one.** Three of the ten findings in this wave were induced by the author's own repairs: all three of #595's round-2 findings were defects in the fixes that closed round-1 findings. The fourth round-2 finding, #599's host-clock fixture, is a different case — commit evidence puts the `datetime.now()` seed in `dae30b1`, part of the original slice and already present in the clean round-1 head `cdae8b8`, so `03a07c2` repaired an original-slice defect that round 1 missed rather than a repair defect. Reading the round-2 column as repair-induced therefore overstates it: four findings arrived in round 2, three of them were repair-induced.
3. **A naive rebase reverted verified work locally.** `git rebase origin/main` on the stacked branch replayed the original ACWR commit and silently undid both #595 repair rounds; caught before pushing by grepping for the fix markers, then rebuilt with `checkout -B` + `cherry-pick`. The lesson recorded here: after any history surgery on a stacked PR, assert that the base's verified content is still present, not just that the rebase exited 0.
4. **Acceptance and merge were coupled in the agent's wording.** Twice the agent proposed «применю метки и смержу» as one step; the merge owner corrected it, and the rule below was restated.
5. **One status report was generated in the wrong language** (Chinese instead of the conversation's Russian). No repository artefact, PR comment or commit was affected — the GitHub records of this wave are Russian/English — but the report itself was defective and is recorded as such.
6. **`--admin` was not used** at any point; every merge waited for real branch updates, required checks and owner acceptance.

**Rule carried forward:** acceptance (labels) and merge are separate acts. The agent may open PRs, drive gates, answer findings and resolve threads; labels are applied on an explicit owner decision, merge only on a separate explicit command per PR, and rewriting published branch history only on an explicit instruction naming that branch.

**Observation window:** escaped defects are recorded as `0 observed as of 2026-09-20` only. The window stays open through **2026-09-27** (7 days); absence of linked defects at snapshot time is not proof, and any later defect traced to #595 or #599 must be appended here.
## Prospective Validation Status

- Class A architecture-changing PR: **done — PR #496**, **PR #563 / issue #557**, **PR #567 / issue #565**, **PR #569 / issue #564**, **PR #572 / issue #562** (prospective rows above).
- Class B standard PR: **done — PR #574 / issue #554** (prospective row above; первая Class B prospective запись — класс «Class B — Standard» объявлен самим issue, а не выведен задним числом).
- Class C UI/docs PR: **done — PR #497** (prospective row above; сам пилот — пост-мержевая запись метрик).
- Routing/lead-time verdict: **routing verified across the prospective records — Class A n=5 (PR #496, PR #563, PR #567, PR #569, PR #572), Class B n=1 (PR #574), Class C n=1 (PR #497), total n=7** (Class A прошёл полный контур пять раз, дважды в right-sized виде; Class B — Standard, но с полным двухраундовым бюджетом и post-budget path; Class C — fast track; P0/P1 coverage сохранился: пойманы до merge все P1 — 1 в #496, 1 в #497 (Class C-пилот), 2 в #563, 1 в #572 и 5 в #574; #567 и #569 закрыты без независимых P0/P1). Отдельно про #574: все пять P1 найдены независимым контуром, а не собственными проверками автора — четыре принёс consolidated full-diff раунд, пятый воспроизвёл владелец merge на полном продуктовом пути `expand → scheduler → materialization → persisted templates` уже после исчерпания бюджета; собственный авторский контур в этой записи не поймал ни одного P1. Cycle time этих пяти Class A записей — **12m 30s … 14h 20m 7s** (PR #569 12m 30s, PR #496 20m 18s, PR #563 2h 31m 31s, PR #572 14h 20m 7s, PR #567 11h 34m 43s); pre-policy proxy #493 (18m 44s) и review-loop incident #505 (52h 12m 01s) в эту когорту не входят и для вывода о trend не используются. Единственная Class B запись имеет cycle time **2h 45m 41s** при lead time **5d 22h 2m 43s**, но в когорту Class A не подмешивается: другой объём и другой класс, поэтому на вывод о trend она не влияет. Сокращение lead time с n=7 не доказывается; thresholds и trend остаются на Revisit Gate (5–10 prospective PR).
- **2026-09-19:** добавлены пять prospective записей выше — **total n=12**: Class A n=5 (без изменений — #496, #563, #567, #569, #572), **Class B n=4** (#574 плюс новые #590/#592/#596), **Class C n=3** (#497 плюс новые #586/#588); числа кумулятивные и включают прежние записи, классы взяты из поля `Change Class` соответствующих issue, то есть порог Revisit Gate **пройден**: n=10 достигнут и превышен. Триггер «early revisit» из записи 2026-09-13 (второй post-budget exception на одном PR) тоже сработал: `review-budget-exception` применён трижды за одну волну — #588, #590, #592. Пересмотр границ классов и двухраундового бюджета остаётся решением владельца; в этой когорте 10 из 12 находок дали два «бумажных» PR (#588 объявлен Class C, #590 — Class B), а #596 ушёл в main без нативного раунда на текущем head.
- **2026-09-20:** добавлены две записи выше (#595 — Class B, класс объявлен в самом issue до начала работы, хотя прозой «Standard — новая детерминированная доменная логика + тесты», а не канонической строкой `Class B — Standard`) — **total n=13**: Class A n=5, **Class B n=5**, Class C n=3. Запись #599 добавлена в тот же раздел, но в prospective-когорту **не входит**: в issue #597 поля `Change Class` нет вовсе, класс присвоен задним числом, а Revisit Gate определён по prospectively classified PR — запись остаётся post-merge наблюдением и n не увеличивает. Обе записи финализированы через post-budget exception — это **4-е и 5-е применение метки в двух записанных здесь волнах** (1-е и 2-е в этой, после трёх в волне 2026-09-19); шире по репозиторию метка применялась и до этой когорты (#571 — 2026-09-12, #574 — 2026-09-13, плюс более старые PR), поэтому порядковый счёт приведён в границах когорты, а не по всей истории метки. Здесь бюджет израсходован двумя разными путями: у #599 перестановка head (rebase стека) обнулила уже полученный чистый нативный раунд, у #595 оба раунда ушли на исходные находки и на дефекты собственных починок, без обнуления раунда стеком.

## Revisit Gate

After 5–10 **prospectively classified** PRs, compare medians within similar change types and
inspect P0/P1 and blocking-P2 coverage, escaped defects, follow-up P2, CI
reruns/flakes, and wait time. Keep, tighten, or change the class boundaries and two-round review budget
from that evidence; do not optimize from the two-case baseline alone.

**Gate decision recorded 2026-09-13 (after #562, n=6 prospective records): keep the class
boundaries and keep the two-round native review budget unchanged.** The #562 record adds the
first Class A case where the independent round caught a defect class local suites missed
(immutable stored revision vs freshly recomputed derived state), which argues against
tightening the budget; nothing in the record argues for widening it either, since round 2 was
a cheap scoped delta and no post-budget exception was consumed by the implementation PR.
Next revisit at **n=10** prospective records, or earlier if a second post-budget exception is
requested for a single PR.

## 2026-09-24 post-merge: issue #610 / PR #632

**Observed.** [PR #632](https://github.com/rbctmz/ai_trainer/pull/632) merged into `main` as `805031021ca931e2a5a6de1ab6400a6050eb7329` at 2026-09-24 20:13:36 UTC. It was opened at 2026-09-23 20:06:45 UTC, so PR cycle time was **24h 6m 51s**. [Issue #610](https://github.com/rbctmz/ai_trainer/issues/610) was created at 2026-09-20 05:19:32 UTC, so issue creation to this linked PR merge was **4d 14h 54m 4s**; the issue itself remained open at this snapshot. Class A was declared in the issue before implementation, so this PR belongs to the prospective cohort. The earlier snapshots above remain historical.

**Prospective cohort snapshot — 2026-09-24:** total **n=14** after #632: Class A **n=6** (#496, #563, #567, #569, #572, #632), Class B **n=5**, Class C **n=3**. This advances the 2026-09-20 snapshot by one Class A PR; #599 remains excluded because its class was assigned retrospectively. The n=10 Revisit Gate was already crossed; this record does not make a new budget-policy decision.

| Metric | Outcome at merge |
| --- | --- |
| Review rounds | 3 submitted native Codex reviews (`2069475`, `3d11bde`, `104a102`) against a 2-round cap, plus one earlier independent spec/RED read-back. The third native round was requested as a scoped delta but still counted; `review-budget-exception` and `status: review accepted` were applied on explicit owner instruction for final head `210383f`. |
| Pre-merge findings | Native review: 2 P1, 8 P2, 1 P3 across 11 inline threads; each received a written `fixed-in` reply, and all 11 were resolved before merge. Earlier independent spec/RED read-back: 1 P1 (injury-answer freshness) and 3 P2s (compact/full action priority, `/api/today` write effects, ambiguous-session DTO fixture), all addressed before GREEN as recorded in the slice spec's Review Findings. These counts are kept separate from the native threads; no unique-defect total or deduplication is inferred. Later native P2s included defects introduced by the preceding repair slices. No P0 was reported in the native reviews. |
| CI reruns and failures | 10 CI runs on the branch, all attempt 1: 6 success and 4 failure. No manual rerun or flaky classification captured. Direct Coach regressions caused five failures on an intermediate head. The final 22 failures in the UTC/Moscow date-boundary window were reproduced with the same test IDs on an archive of then-current `main` (`9434584`) under `TZ=UTC`; those 122 tests passed under `TZ=Europe/Moscow`. Final-head contributor-safe pytest, web contract and Web E2E were green. |
| UI acceptance | Isolated browser tests passed at 390/1280 px for keyboard navigation, accessibility roles, loading, no-plan, API-error, missing-story and stale states, overflow and unexpected console/HTTP errors. Spoken output with VoiceOver/NVDA was not tested; the owner explicitly accepted this remaining verification limit before merge. |
| Escaped defects / follow-ups / agent wait | 0 linked post-merge defects **observed as of 2026-09-24**; this is an immediate snapshot, not proof of absence. No finding became a follow-up P2 issue. Moderated athlete acceptance remains with #367; issue #610 remains open. Agent wait time was not captured. |

**Process deviation and decision.** A third native review was requested after the two-round cap, despite the scoped wording of the request. The repository's Review gate marked the budget exceeded; the merge owner documented a post-budget exception and accepted review for `210383f` after the 11 threads were resolved and CI was green. The accepted head had no native review of its own, using the documented human exception path. The PR description still listed early review limits after later browser acceptance had run. The [slice spec](issue_610_today_decision_story_slice_spec.md) records the design and pre-merge read-back but retains an in-progress snapshot; the final evidence and owner decision are in [PR comments](https://github.com/rbctmz/ai_trainer/pull/632#issuecomment-5821141987) and the [merged PR](https://github.com/rbctmz/ai_trainer/pull/632). Do not infer completed athlete dogfood or spoken screen-reader coverage from the merge.
## 2026-09-26 post-merge: issue #638 / PR #641

**Observed.** [PR #641](https://github.com/rbctmz/ai_trainer/pull/641) merged into `main` as `ad15615` at 2026-09-26 15:33:18 UTC; opened 11:04:21 UTC, so PR cycle time was **4h 28m 57s**. [Issue #638](https://github.com/rbctmz/ai_trainer/issues/638) was created 10:07:52 UTC and closed automatically by the merge at 15:33:19 UTC, so issue lead time was **5h 25m 27s**. Twenty-seven CI runs on the branch: 20 success and 7 failure, no manual rerun or flake classification was captured.

**Cohort status: excluded.** The issue's `### Change Class` field was filled with a rationale-bearing sentence, not the canonical `Class B — Standard` string, deliberately, so that the automation would not queue an implementation for already-finished work. The class is therefore not prospectively declared in the canonical form, and this PR is recorded as a post-merge observation only; it does not advance the prospective cohort (same treatment as #599).

| Metric | Outcome at merge |
| --- | --- |
| Review rounds | **2 OpenCode read-only audits, 0 native Codex rounds, 0 GitHub reviews.** Round 1 (`ses_f228d65e1ffeoLHEA6NEZaX73d`) reviewed `40233fd`; round 2 (`ses_f2209d614ffeNMEN5yzhBk1idL`) reviewed `922c9f8`. Both count against the two-round budget; the budget was then exhausted. The `Review gate` could not pass through its native path at all while Codex was unavailable, so it was passed via the `status: native review waived` label introduced the same day. |
| Pre-merge findings | Round 1: **1 P2** (pace targets dropped: `plan_intervals._target_zone` read only `low`/`high`, so pace sessions rendered the literal word `pace` instead of numbers — reproduced on the live plan for 113 of 272 targets) plus 3 suggestions. Round 2: **0 P1/P2**, 4 suggestions. Dispositions, all written into the PR: P2 `fixed-in 922c9f8`; one round-1 suggestion `disputed` (unreachable: rest days are filtered by `total_tss <= 0` upstream and structured/legacy sessions always carry steps); the rest carried to follow-up #644, except round-2 S4 (prompt wording would misfire for a rest day), `fixed-in 22a6806`. |
| CI reruns and failures | 27 runs, 7 failures, all attempt 1. Four failures were the review-gate check before the waiver existed; the rest were intermediate heads. Final-head contributor-safe pytest, web contract and Web E2E were green. |
| UI acceptance | Not applicable: no `web/` surface changed. The coach's rendered output was verified on the live database instead (the 2026-09-26 session renders as 4 x 2 min at 193-203 W, warm-up 11:33, cool-down 9:27). |
| Escaped defects / follow-ups / agent wait | **0 escaped defects observed as of this snapshot**; this is a snapshot, not proof of absence. Follow-ups: #644 (three non-blocking findings). Agent wait time was not captured. |

**Process deviations.** Two, both disclosed in writing before merge. First, the accepted head `1f73434` contained a one-line prompt change (`22a6806`) made **after** the final audit round, with the review budget already exhausted; it was recorded in a PR comment rather than covered by another round. Second, the audit that reviewed `922c9f8` was never a native Codex review, and the waiver label used to pass the gate was introduced by the same author in the same session — the merge owner applied it on explicit instruction.

**Correction carried into the record.** The issue's original evidence claimed swim sessions had `structure_status=legacy_pattern4` and zero steps. Both were wrong: the value is `legacy_pattern` and the sessions carry four steps; the misreading came from a fixed-width column overflow in the author's own probe, where the step count merged into the status text. The issue body was corrected and the correction published as a comment before implementation.

## 2026-09-26 post-merge: issue #602 / PR #640

**Observed.** [PR #640](https://github.com/rbctmz/ai_trainer/pull/640) merged into `main` as `d63df0c` at 2026-09-26 15:26:02 UTC; opened 10:53:08 UTC, so PR cycle time was **4h 32m 54s**. [Issue #602](https://github.com/rbctmz/ai_trainer/issues/602) was created 2026-09-17 21:01:17 UTC, so issue creation to merge was **8d 18h 24m 45s**; the issue was still open at this snapshot because the PR referenced it with `Refs`, not `Closes`. Sixteen successes and eight failures across the branch's CI runs.

**Cohort status: excluded.** Issue #602 is a human-authored spec that argues its class in prose (`## Почему это Class A`) and carries no `### Change Class` field, so it was never prospectively classified in the canonical form. Recorded as a post-merge observation only.

| Metric | Outcome at merge |
| --- | --- |
| Review rounds | **1 OpenCode read-only audit, 0 native Codex rounds, 0 GitHub reviews** (`ses_f2211b7d3ffew6GgMoby7tu26K`, head `8144a57`). The PR was never reviewed by the native path: it was opened as a draft without the ExecPlan that Class A requires, and the ExecPlan was written only after the fact. |
| Pre-merge findings | **0 P1, 1 P2, 2 suggestions.** P2: `services/data_cache.py` uses raw `@st.cache_data` for `_load_activities_between_cached` while its four siblings use `@_cache_data`, and its docstring claims headless importability that the unconditional `from state import get_state_manager` makes false. Verified independently: the module is absent from the API import graph, so no current runtime defect exists — a latent trap plus a misleading contract. S1: `test_data_cache_registers_its_clearer` resets the registry and registers a fake, so it would pass with the import-time registration deleted. S2: parity masking collapses timestamp formats, verified by probing `normalise()` directly. Dispositions: P2 and S1 carried to #645; S2 masking carried to #645; the claim that AC3 is not wired into CI `disputed` as a merge gate, because AC3 asks for differential parity and it was performed (34 endpoints, byte-identical). |
| CI reruns and failures | 24 runs, 8 failures, all attempt 1. Most were the review gate before the waiver existed; one was the readiness job during the #647 breakage window. Final-head contributor-safe pytest, web contract and Web E2E were green. |
| UI acceptance | Not applicable: no `web/` surface changed. Endpoint behaviour was verified by differential parity instead — captures of all 34 parameterless GET routes against a deterministic seeded database produced the same sha256 (`0fa62ef7…`) on `main` and on the branch. |
| Escaped defects / follow-ups / agent wait | **0 escaped defects attributed to this PR as of this snapshot.** Follow-ups: #645. Agent wait time was not captured. |

**Process deviations.** The PR was marked ready for review while two acceptance criteria were still unmet (AC4, the pinned state surface, and M5, differential parity); both were closed afterwards and the gap was stated in the PR body and in the ExecPlan's `Progress` rather than left implicit. Separately, the review acceptance was granted by the merge owner on a head whose delta from the audited revision was a merge commit only, recorded in a PR comment before the labels were re-applied.

## 2026-09-26 post-merge: issue #646 / PR #647 and PR #648 (review gate waiver, then its hotfix)

**Observed.** [PR #647](https://github.com/rbctmz/ai_trainer/pull/647) merged as `9027d0e` at 14:31:31 UTC, 7m 56s after it opened. [PR #648](https://github.com/rbctmz/ai_trainer/pull/648) merged as `9d5fc40` at 14:59:29 UTC, 22m 37s after it opened. [Issue #646](https://github.com/rbctmz/ai_trainer/issues/646) was created 14:23:25 UTC and closed 14:31:32 UTC, so lead time was **8m 7s**. Six and six CI runs respectively.

| Metric | Outcome at merge |
| --- | --- |
| Review rounds | **0 independent rounds on either PR.** Both were reviewed by their author only. CODEOWNERS required an owner approval for `.github/workflows/` and `.github/scripts/`, and the owner approved — that approval is the only independent control these two received. |
| Pre-merge findings | **0 P1, 0 P2, 0 suggestions** — and that is the finding. Neither PR had an independent pass, and the defect below was not caught before merge. |
| CI reruns and failures | 3 failures across both branches, all attempt 1. None was caused by the defect: the Python suite does not read the workflow's inline JavaScript. |
| Escaped defects / follow-ups / agent wait | **1 escaped defect: PR #647 broke `main`.** The readiness job failed on every evaluation with `ReferenceError: WAIVER_LABEL is not defined`, because the constant was declared inside the `review-gate` job's scope and used inside `ready-to-merge`'s. Detection came from CI on `main` after merge, not from any test. Fixed by #648; #648 also added a rot guard that checks, per job block, that every used `*_LABEL` constant is declared in the same scope, falsified against the broken revision `9027d0e`. Follow-up: #650 records that the guard test itself sits outside CODEOWNERS while the policy it protects sits inside. |

**Why the escape was possible, and what changed.** The privileged workflow is one file containing two inline `github-script` jobs. Nothing in CI parses or executes that inline JavaScript: the Node tests cover only the required helper module, and the smoke test asserted string presence rather than scope. A cross-job scope error is therefore invisible until runtime — after merge. #648 closes that specific class; a general linter for inline workflow scripts remains unbuilt and is stated as a limitation in the guard test's docstring.

**Judgement recorded for the next reader.** The author proposed splitting the guard-test edit into a separate PR to reduce surface. That would have been worse: the guard test is outside CODEOWNERS and the ruleset requires zero approvals, so a standalone PR could have weakened the policy guard without any review. Bundling it with the protected paths kept it inside the owner's approval. This is the origin of #650.

## 2026-09-26 post-merge: issue #645 / PR #652 and issue #644 / PR #653 (review follow-up wave), with docs PR #649 and PR #651

**Observed.** [PR #652](https://github.com/rbctmz/ai_trainer/pull/652) merged as `fafa9cb` at 17:12:48 UTC, **1h 13m 26s** after it opened, and closed [issue #645](https://github.com/rbctmz/ai_trainer/issues/645) (created 14:06:14 UTC, closed 17:12:49 UTC by the merge), so issue lead time was **3h 6m 35s**. [PR #653](https://github.com/rbctmz/ai_trainer/pull/653) merged as `32e843c` at 18:36:14 UTC, **2h 9m 37s** after it opened, and closed [issue #644](https://github.com/rbctmz/ai_trainer/issues/644) (created 14:06:12 UTC, closed 18:36:16 UTC), lead time **4h 30m 4s**. [PR #649](https://github.com/rbctmz/ai_trainer/pull/649) merged as `5d53a7d` at 18:50:51 UTC after 3h 24m 32s, and [PR #651](https://github.com/rbctmz/ai_trainer/pull/651) merged as `3fb2b1f` at 18:56:07 UTC after 3h 17m 48s. Both are docs-only and carry no issue of their own (#651 references #602).

**Cohort status: excluded.** Neither #644 nor #645 carries the canonical `### Change Class` field; both are follow-up issues whose class appears only as prose in the PR body (`Change Class: B — Standard`). They are recorded as post-merge observations, and the prospective cohort stays at **n=14** on the same rule that excluded #599, #638 and #602. This record makes no new budget-policy decision.

| Metric | Outcome at merge |
| --- | --- |
| Review rounds | **0 independent rounds on any of the four PRs.** #652 and #653 were implemented, self-reviewed and verified by the same agent that had filed the findings they close; #649 and #651 are docs-only. Observed directly: no GitHub review objects, no PR comments and no labels on any of the four at merge time. |
| Pre-merge findings | **0 new P0/P1/P2.** The entire input was already-owned follow-ups filed by the two reviews recorded above — three in #645 (raw `@st.cache_data` on one loader plus a docstring promising headless import, a clearer test that tested the registry rather than the import-time registration, timestamp masking that collapsed four formats into one token) and three in #644 (`structure_status` returning catalog raw values, `has_structure` and `steps` computed from different sources, brick legs flattened into one unlabelled table). All six are fixed in this wave and none was displaced to a new issue; the fourth #644 item had already been fixed inside #641. |
| CI reruns and failures | Branch runs: 6 for #652 (1 failure), 10 for #653 (2), 10 for #649 (2), 14 for #651 (3); all failures were superseded heads, and no flake classification was needed. On every merged head `Contributor-safe pytest`, `Web contract artifact`, `Web E2E (Playwright)` and `Gitleaks` were green. |
| UI acceptance | Not applicable: no `web/` surface changed. Verification was live and differential instead. #653 re-rendered the real plan — the 2026-09-19 brick day as two leg tables carrying their own units (bike `153–163 Вт (89–95% FTP)`, run `5:58–6:22 /км`) and the 2026-09-27 swim session as `structure_status=structured` / `structure_source=legacy_pattern` / `has_structure=true` / 4 steps. #652 measured `_resolve_db_path(None) == ai_trainer.db` identically on `main` and on the branch, all five loaders on `_cache_data`, `clear_data_caches` present in the imported registry, and `services.data_cache` still absent from the API import graph. |
| Escaped defects / follow-ups / agent wait | **0 escaped defects attributed to this wave as of this snapshot** — an immediate snapshot taken minutes after the merges, not proof of absence. No follow-up issue was opened from this wave. Agent wait time was not captured. |

**Verification performed, and by whom.** Both implementation PRs confirmed RED before GREEN: #652 reported the headless import and the masking test failing before the change, and falsified its own guard by temporarily deleting the registration line so that the new test failed, restoring the file byte-for-byte afterwards; #653 reported 4 of its 5 new tests failing before the change. Both recorded the contributor-safe suite at 2905 passed / 13 skipped on their own heads, `node --test .github/scripts/review-gate.test.cjs` at 25 passed, and a clean `ruff check .`. The readings above are the authors' own pre-merge runs. The post-merge re-measure on `main` at `3fb2b1f` is **2910 passed, 13 skipped, 40 deselected** in 135.26 s (`pytest -m "not live and not debug and not e2e" tests/`, TZ=UTC), which is the number this record relies on for the merged tree.

**Review enforcement, as observed.** Every one of the four heads carried a failed `Review gate`: the check concluded `failure` on the pre-merge head of each PR (started 15:59:29 for #652, 18:31:04 for #653, 18:42:26 for #649, 18:51:24 for #651) and was then re-reported as `skipped` by the post-merge trigger, because the `review-gate` job's own `if` excludes `workflow_run` and `schedule` events. No `status: native review waived` and no `review-budget-exception` label was applied to any of the four. They merged because the `Protect main` ruleset requires only `Contributor-safe pytest`; `Review gate` is advisory in enforcement terms. **Inferred:** the review-budget policy built in #647/#648 is currently held by owner discipline rather than by the ruleset, so a red gate with no label does not block a merge — and that path was exercised four times inside one hour here. **Verified by:** `gh api repos/rbctmz/ai_trainer/commits/<head>/check-runs` per PR (picking the `Review gate` entries), `gh pr view --json labels` on each of the four, and the ruleset's required-check list. This is a policy observation for the owner; it changes no disposition above and is not a defect claim about any of the four PRs.

**Cross-slice effect worth keeping.** The brick fix in #653 only yields a legible run leg because #652 had already stopped pace targets from being dropped, so the run leg shows a real pace rather than a literal; neither PR alone gives the coach a reconstructable brick session. The live rendering quoted above is the evidence.

**Judgement recorded for the next reader.** Two of these four PRs were follow-ups to findings raised by independent review of the previous wave, and the wave that fixed them ran with no independent review at all — the fixes were authored and verified by the same agent. The disposition that made this defensible was narrow scope plus a falsifying probe per fix (the deletion probe in #652, the pre-change failures in #653), not the gate; a reviewer reading this later should treat the two implementation PRs as self-verified and re-check the six fixes against their issues rather than trusting the merge labels.

## 2026-09-26 post-merge: issue #639 / PR #655 (coach sees the actual structure of a completed activity)

**Observed.** [PR #655](https://github.com/rbctmz/ai_trainer/pull/655) merged into `main` as `8489884` at 19:43:27 UTC, **20m 45s** after it opened (19:22:42 UTC), +849/−3 across 6 files. [Issue #639](https://github.com/rbctmz/ai_trainer/issues/639) was created 10:07:57 UTC and closed by the merge at 19:43:28 UTC, so issue lead time was **9h 35m 31s** — of which roughly nine hours were queue, not work: the issue sat from the morning until implementation started in the evening, and the PR itself then took twenty minutes. Ten CI runs on the branch: 8 success and 2 failure, and **both failures were the `Review gate` job**, not the `CI` workflow.

**Cohort status: included — prospective Class B.** Issue #639 carries the canonical `### Change Class` string (`Class B — Standard`) before any branch existed, on the issue's own proposal and after the owner answered the two scope questions below. It therefore advances the prospective cohort to **n=15**: Class A **n=6**, **Class B n=6**, Class C **n=3**. The same condition is what excluded #599, #638, #602, #644 and #645, whose class appeared only as prose.

| Metric | Outcome at merge |
| --- | --- |
| Review rounds | **1 author self-review round, 0 independent rounds.** Observed directly: no GitHub review objects and no labels on the PR at merge. The only outside input was the owner's answers to two questions asked before the branch existed (cache-only vs bounded fetch; implementer vs Codex auto-queue). |
| Pre-merge findings | **0 P1, 0 blocking P2, and 0 findings from any independent reviewer** — so this number measures nothing about coverage. Two real defects were found by the author's own live probe and fixed in the same branch; both are described below. |
| CI reruns and failures | 10 runs, 2 failures, both the advisory `Review gate` (`pull_request_target`), which is not a required check. `Contributor-safe pytest` 5m 04s, `Web E2E (Playwright)` 3m 15s, `Web contract artifact` and `Gitleaks` green on the merged head; no flake classification was needed. |
| UI acceptance | Not applicable: no `web/` surface changed. Behaviour was verified against the live database instead — the numbers are in the paragraph below. |
| Escaped defects / follow-ups / agent wait | **0 escaped defects observed as of this snapshot**, taken minutes after the merge; a snapshot, not proof of absence. No follow-up issue was opened. Two deliberate limitations are written into the PR instead: the tool does not run plan-vs-fact matching of its own (it reads `paired_event_id`/`compliance` from the cache), and fractional Garmin cadence is passed through rather than prettified. Agent wait time was not captured. |

**The two defects that a green suite missed.** Both survived 19 new tests and a full contributor-safe run of 2929 passed, and both were found only by pointing the tool at the real database. First, `compliance` was rendered as `9190%`: the provider already stores it in percent, and the web prints `Math.round(intervals.compliance)` with a percent sign — while the unit fixture, written by the author, invented the value as a fraction (`0.92`). The test was green against a shape that does not exist in production. Second, cache rows written before #435 carry no `source` marker; the first version fell through to "Garmin laps" and would have labelled Intervals.icu swim data as device laps, until the inference was extended to the `analyzed`/`groups` markers that only the provider normalizer writes. **Inferred:** a fixture invented from the contract rather than read from the data is a defect vector that no amount of green tests detects; what caught both was a live probe, not coverage. **Verified by:** the real cache — 63 rows, 33 provider and 30 Garmin, so both branches are real — plus the rendered output before and after each fix.

**What the tool does, and what it refuses to do.** `get_activity_structure(date, activity_id, sport)` reads the existing `activity_intervals` cache (#390/#435) and never calls the provider: a coach turn has no network fetch on its hot path, pinned by a test that replaces `services.intervals_icu.get_client` and both fetch entry points with a raising stub. `fetch_activity_intervals` and its cache/provider fallback are untouched, per the issue's non-goals. Absent data is named rather than dressed up: `unavailable` with `not_fetched` / `no_provider_link` / `corrupt_cache` and no `intervals` key at all, as distinct from `empty`, which is an honest zero after analysis. Live readings at merge time: 14 intervals for a run, 7 + 7 for a brick day rendered as two tables carrying their own units, and "структура недоступна: ещё не выгружены" for an activity with no cache; three calls took 2–6 ms.

**Process notes kept for the next reader.** The cache-only decision — the one genuinely independent input to this slice — was taken before implementation on an explicit owner answer, not inferred from the code. Separately, writing the canonical class into an already-open issue did **not** dispatch the Codex queue: `codex-assign.yml` reacts to `issues: opened/reopened` and to comments, so the class field is inert for an issue that is already open, which is worth knowing before relying on it to route work. And for the sixth consecutive merged PR in this file the `Review gate` was red with no waiver or exception label, because the ruleset requires only `Contributor-safe pytest`; the gate remains advisory in enforcement terms.

## 2026-09-26 post-merge: issue #650 / PR #657 (CODEOWNERS covers the CI-policy rot-guards)

**Observed.** [PR #657](https://github.com/rbctmz/ai_trainer/pull/657) merged as `167da97` at 20:20:04 UTC, **11m 57s** after it opened (20:08:07 UTC), +507/−0 across four files. [Issue #650](https://github.com/rbctmz/ai_trainer/issues/650) was created 15:26:21 UTC and closed by the merge at 20:20:05 UTC, so lead time was **4h 53m 44s**. Ten CI runs on the branch: 8 success and 2 failure, and **both failures were the advisory `Review gate`**, not the `CI` workflow. The previous record's own PR, docs-only [#656](https://github.com/rbctmz/ai_trainer/pull/656), merged earlier in the same hour as `9cce45b` at 19:56:55 UTC, 12m 10s after opening.

**Cohort status: included — prospective Class A.** The canonical `Class A — Full` was recorded in the issue before any branch existed, on the owner's explicit answer to the class question, and the automatic escalation trigger "security boundary, permissions" was invoked deliberately: the change decides which paths require the owner's approval. The prospective cohort advances to **n=16**: **Class A n=7**, Class B n=6, Class C n=3.

| Metric | Outcome at merge |
| --- | --- |
| Review rounds | **1 independent round** — the first genuinely independent pass in this file since #632. OpenCode ran read-only (`--agent plan`, `deepseek/deepseek-v4-pro` after a `MODEL_OK` smoke check) against head `6baabf5`, with exactly one allowed command (`pytest tests/smoke/test_ci_policy_guard_coverage.py -q`). Zero native Codex rounds, zero GitHub review objects, zero labels; the round counts against the two-round budget, which ends at 1 of 2. |
| Pre-merge findings | **0 P1, 0 blocking P2.** The audit returned five non-blocking suggestions; four became follow-up #658 and the fifth (the audit could not verify the broad run from inside its single allowed command) was closed by the documentation delta with the real numbers. RED before the CODEOWNERS edit: `2 failed, 2 passed`; GREEN: `4 passed`; falsifying probe with one entry removed: `1 failed, 3 passed`, file restored byte-for-byte. |
| CI reruns and failures | 10 runs, 2 failures, both `PR ready to merge` on `pull_request_target` (the advisory gate). `Contributor-safe pytest` 3m 34s, `Web E2E (Playwright)` 3m 04s, `Web contract artifact`, `Gitleaks` and `link` green on the merged head. No flake classification was needed. |
| UI acceptance | Not applicable: no `web/` surface changed. |
| Escaped defects / follow-ups / agent wait | **0 escaped defects observed as of this snapshot**, minutes after the merge — a snapshot, not proof of absence. Follow-up: **#658** (guard hardening: indirect path construction evades the substring scanner, the known-guards pin checks presence rather than completeness, the owner is hardcoded in the failure hint, and the `path/` matcher also covers the bare directory). Agent wait time was not captured. |

**What the independent round actually bought.** It produced no blockers, and that is the honest summary of its severity value: on a four-file governance slice with a green 2933-test suite, an independent reader confirmed all five acceptance criteria by construction and reproduced the falsifier. Its real contribution was a boundary the author had not considered — the new scanner matches a literal substring, so a future guard that builds its path as `Path(".github") / "workflows"` or `os.path.join(".github", "workflows", ...)` would stay outside CODEOWNERS unnoticed. **Observed** by the auditor on synthetic strings; **Verified by** the author re-running the probe on the imported guard module (`direct detected=True`, `indirect detected=False`, `os.path.join detected=False`) before filing it. The finding was deliberately not fixed on the open branch: review norms send unproven what-ifs to a follow-up with an owner, and a code edit after the audited head would also have broken the "accepted head equals reviewed head" binding.

**Disclosed deviation.** The accepted head `d95eb99` is not the audited head `6baabf5`: after the audit, two documentation files were updated (ExecPlan `Progress`/`Surprises & Discoveries`/`Decision Log`/`Outcomes & Retrospective`, and the slice spec's `Evidence Bundle`/`Review Findings`/`Native Review Rounds`/`Final Verdict`). `git diff 6baabf5 --stat` shows exactly those two files; no code, test or CODEOWNERS change. The delta and its reason were published as a PR comment before merge rather than left implicit.

**Limit recorded in the artifact itself.** The pull request that adds self-protection to `.github/CODEOWNERS` is itself unprotected, because GitHub evaluates CODEOWNERS from the base branch: an entry cannot govern the PR that introduces it. This is written as a comment inside `.github/CODEOWNERS` and into the slice spec's residual risks, so a later reader does not mistake the entry for a guarantee about the current PR. The `Review gate` was red here too, with no waiver label — the seventh consecutive merged PR in this file in that state, and still not a required check.

## 2026-09-26 post-merge: issue #661 / PR #662 (synthetic coach run) and issue #663 / PR #664 (the athlete-clock window)

**Observed.** [PR #662](https://github.com/rbctmz/ai_trainer/pull/662) merged as `df5a48b` at 22:05:29 UTC, **59m 18s** after it opened (21:06:11 UTC), +535/−0 across three files; [issue #661](https://github.com/rbctmz/ai_trainer/issues/661) was created 21:02:37 UTC and closed 22:05:31 UTC, so lead time was **1h 2m 54s**. [PR #664](https://github.com/rbctmz/ai_trainer/pull/664) merged as `1245cb0` at 21:42:07 UTC, **12m 13s** after it opened (21:29:54 UTC), +109/−93 across eleven files; [issue #663](https://github.com/rbctmz/ai_trainer/issues/663) was created 21:15:49 UTC and closed 21:42:08 UTC, lead time **26m 19s**. Ten CI runs on #662 (7 success, 3 failure — two advisory `Review gate` plus **one real `CI` failure**) and six on #664 (5 success, one `Review gate`).

**Cohort status: included — two prospective Class B records.** Both issues carried the canonical `Class B — Standard` before implementation began. The prospective cohort advances to **n=18**: Class A n=7, **Class B n=8**, Class C n=3.

| Metric | Outcome at merge |
| --- | --- |
| Review rounds | **0 independent rounds on either PR** — no GitHub review objects and no labels. Verification was author-side and intentionally falsifying: probe runs that must fail, three timezones for the clock fix, and a production proof for the CI window (below). |
| Pre-merge findings | **0 P1 / 0 blocking P2 from any independent reviewer**, so the number says nothing about coverage. The wave's substantive finding was made by CI, not by review: see the escaped defect below. |
| CI reruns and failures | #662: 3 failures, of which one was the `CI` workflow (the clock window) and two the advisory gate. #664: one failure, the advisory gate only — its `Contributor-safe pytest` **passed inside the broken window** (4m 02s at 21:29 UTC), which is the production proof that the fix works. |
| UI acceptance | Not applicable: no `web/` surface changed. |
| Escaped defects / follow-ups / agent wait | **One escaped defect, found and closed inside this wave** (details below). No follow-up issue was opened from the slice itself; the live-provider mode and the "did it invent a number" checker remain explicit non-goals of #661. Agent wait time was not captured. |

**The escaped defect: `main` could not pass its own required check for three hours a day.** #662's `Contributor-safe pytest` failed at 21:09 UTC with 24 failures across 11 files — and none of them was its own. Running the suite locally under `TZ=UTC` reproduced exactly **24 failed / 2916 passed**, while the same tree on a UTC+3 host gave 2940 passed. The mechanism: the product anchors "today" to the athlete's local date (`utils.athlete_time.athlete_local_date`, default `Europe/Moscow`), while tests built fixtures from the runner clock (`date.today()`, `datetime.now()`). GitHub runners are UTC, so from 21:00 UTC the athlete's date is already tomorrow and the anchors diverge by a day — `assert '2026-09-27' == '2026-09-26'` and, downstream, `IndexError` wherever a fixture could no longer find "today's" session. **Not attributed to a specific PR:** the mismatch predates this wave and dating it would need archaeology; what is recorded is that it stayed invisible until a PR happened to run CI inside the window. Filed as #663 at 21:15:49 and fixed in #664 by 21:42:07 — **26 minutes** from discovery to merge.

**Falsification, not just a green run.** For #663 the acceptance criterion demanded that no test be weakened to fit the current date, so the fix was verified across opposite extremes: `TZ=UTC`, `TZ=Pacific/Kiritimati` (UTC+14) and `TZ=Pacific/Honolulu` (UTC−10) each give **2933 passed, 13 skipped** — a fix that merely papered over one direction would have failed the other. The merged tree was then re-measured on `main` at `df5a48b` under `TZ=UTC` at 22:15 UTC, still inside the formerly broken window: **2940 passed, 13 skipped**, `ruff` clean.

**What the synthetic run actually proves, and what it does not.** #662 adds a deterministic scenario database (structured plan day, rest day, activity with a provider cache, activity without one, brick day) and five scripted questions executed through the marker path to the synthesis prompt. Its checks are falsifiable by construction and were falsified: making the rest day unrecognisable fails `plan-rest-day`; masking the honest refusal fails `fact-without-cache`; breaking the prompt delivery fails all five. The run never touches the network — a test replaces three provider entry points with raising stubs and still requires 5/5. **What it does not prove:** it verifies that data reaches the model, not that the model uses it well. The generation-side check needs a real provider over the same fixture, and the "every number must be traceable to the evidence bundle" checker is a separate slice; both are recorded as non-goals rather than implied coverage.


## Planning S1 exact confirmation — #685 / #691 (2026-10-17)

**Prospective Class A — Full.** Issue #685 declared Class A before implementation;
this record does not recompute the aggregate historical cohort. The delivered
unit is [PR #691](https://github.com/rbctmz/ai_trainer/pull/691), containing the
specification and M1–M4 commits. Drafts #686–#690 were milestone evidence, not
five independently deployable fixes. #686 was automatically marked merged by
GitHub with the final merge commit; #687–#690 were closed as superseded without
separate merges.

**Observed:** #691 opened at 2026-10-17 17:08:38 UTC and merged at 17:26:00 UTC
as `93fa4f4d8d41c9e392093538900f471903b6c331`: PR cycle **17m 22s**. Issue #685
opened 2026-10-16 19:26:31 UTC: creation-to-merge **21h 59m 29s**; it was closed
at 2026-10-17 17:31:21 UTC, creation-to-close **22h 4m 50s**. These are calendar
intervals including queue, approval and human wait, not coding-time estimates.
The change is +9305/−364 across 47 files, including a large generated TS contract.

| Metric | Outcome |
| --- | --- |
| Independent rounds | Specification 2; working-session M1 1, M2 2, M3 2, M4 2; final native 1/2. The nine working/spec rounds and one final native round have distinct recorded slice boundaries. The native result is an authenticated clean-result comment/receipt, not a submitted GitHub review object. No second native round or budget exception. |
| Pre-merge P0/P1 | 0 new reviewer P0/P1 recorded. The original preview drift is the input P1, not an introduced pre-merge review finding. |
| Pre-merge blocking P2 | 4 recorded working/spec findings: unresolved-token ownership in specification (fixed before implementation), M2 transitive clock access and absent/SQL-NULL setting distinction (`fixed-in 6516989`), M4 explicit-demand fixture with a timestamp-masked no-write assertion (`fixed-in 495d589`). Final native review reported no findings. |
| CI / flake boundary | On accepted `4201a95`: 3342 contributor-safe passed / 38 skipped / 64 deselected (187.03s), full browser 40 passed (222.38s), contract and secret checks green. Final-PR test-job failures or manual reruns: none observed. Initial Review gate failures were expected before native/human acceptance; fresh accepted gate passed. Earlier milestone RED and author harness/test failures are recorded in the ExecPlan, not labelled flakes or hidden as final GREEN. |
| UI acceptance | Temporary synthetic FastAPI/Next/Chromium stack; Planning and Coach, lost-response replay, stale/late response, cancel, historical replay, locked ownership, keyboard, 390/900/1280 light/dark. Six inspected images; no WCAG or live-provider claim. |
| Escaped defects / follow-ups | No S1-attributed escaped defect observed in the immediate post-merge subset; observation remains open. No final native follow-up P2. Parent #677 remains open for S2–S4, not counted as newly discovered S1 defects. |
| Agent wait | Publication was once blocked by the automatic approval service's usage limit; resumed later. Total approval/quota/CI/human wait and active coding time were not captured separately. |

**Verified by:** [native clean receipt](https://github.com/rbctmz/ai_trainer/pull/691#issuecomment-6237446682)
explicitly names `4201a953f5`; durable authenticated receipt and policy read yielded
one current-head native round, zero threads/changes-requested. The human owner
explicitly accepted review and authorized merge. Applying the acceptance label
produced fresh successful Review gate/readiness jobs; `mergeStateStatus=CLEAN`
was checked before `--match-head-commit` merge, without admin bypass, waiver or
exception. [CI and acceptance evidence](https://github.com/rbctmz/ai_trainer/pull/691#issuecomment-6237456787),
[human acceptance](https://github.com/rbctmz/ai_trainer/pull/691#issuecomment-6237556399)
and [post-merge record](https://github.com/rbctmz/ai_trainer/issues/685#issuecomment-6237675432)
are linked separately.

Local main was fast-forward synced. Its full tree equals the reviewed head;
post-merge HTTP confirmation and lost-response/restart/backup replay checks
returned **51 passed, 2 known warnings in 5.42s**. This verifies the decisive
synthetic regression after merge; it is not another broad suite or live rollout.
No personal database, provider, deployment or old-binary downgrade was operated.
The [final evidence bundle](planning_preview_confirm_acceptance.md) preserves
exact scope, reset/rollback probes and live rollout limitations.


## 2026-10-19 post-merge: Planning S2 #693 / PR #701

**Observed:** [PR #701](https://github.com/rbctmz/ai_trainer/pull/701) merged
accepted head `4f612dcb349bfaf0a03bdb68df233e19091a8d36` as
`5f3b738a8b890d1d69ce7793f684277fb00b40dd` at 2026-10-19 19:06:03 UTC
(22:06:03 Europe/Moscow). [Issue #693](https://github.com/rbctmz/ai_trainer/issues/693)
closed automatically at 19:06:05 UTC. Parent #677 remains open for S3/S4.
Class A was declared before runtime implementation; this record does not
recompute historical prospective-cohort totals. Scope is explicit cycle state,
close/outcome correction, clean new cycle and guarded readers/writers/UI,
not live rollout or general confirmation-screen/aggregate redesign.

| Metric | Observed outcome |
| --- | --- |
| Issue calendar lead time | Created 2026-10-17 17:46:33 UTC; **49h 19m 30s to merge /49h 19m 32s to close**. Includes implementation, external review and human wait; active time is not captured. |
| Final PR calendar cycle | Created 2026-10-19 12:27:31 UTC; **6h 38m 32s** to merge. Earlier milestone drafts are not extra independently merged product changes. |
| Native review | **2/2:** full round on 65cf6f3, then scoped correction on 4f612dc. The clean result is an authenticated comment receipt, not a second formal native review object. The repository policy counts one submitted native review plus one clean receipt: 2 total /1 on accepted head. Human comment replies appearing as COMMENTED review objects are not native rounds. |
| Native findings | **0 P1 /3 blocking P2**, all reproduced and fixed-in 4f612dc. Unspecified declaration retention, hidden prior event snapshots, and Coach second-selection/day read. Controlled reproduction 8 RED /1 control GREEN (2.08s); corrected native/control plus affected commands/storage/readers/Coach 167 GREEN (7.70s). Ten final native regression/control cases remain. Earlier independent spec/milestone findings and dispositions are in the ExecPlan; no combined local/native finding total is inferred. |
| Accepted-head local checks | Contributor-safe **3683 passed /14 skipped /82 deselected**, 313.29s; complete isolated E2E **58 passed**, 256.62s. Ruff, diff, extractor freshness/inventory pass; lint/build passed on unchanged web sources before the final Python-only correction. Earlier whole-delivery 540 focused/82 contract and 62 all-table writer-state probes are distinct measurements, not additive totals. |
| Accepted-head GitHub CI | Run **39299941540**: contributor-safe **3658 passed /39 skipped /82 deselected**, 212.40s; web-contract **24 passed**, 4.51s; full E2E **58 passed**, 227.99s. Python-only CI skips 23 TypeScript-dependent tests that execute in web-contract; other skips: 10 explicit fixture regen, 2 optional garth, 1 unavailable synthetic pilot session, 3 missing HRV inputs. No special M1/M4 failure deselection. Secret scan run 39299941528 SUCCESS. |
| Review acceptance and merge gates | Owner explicitly authorized acceptance label and merge in the task. status: review accepted added; automation added status: ready to merge. Fresh Review gate **39308042164 SUCCESS**, CLEAN/MERGEABLE before `gh pr merge --merge --match-head-commit 4f612dc…`. Zero unresolved threads or active CHANGES_REQUESTED. No waiver, budget exception, force/admin bypass or additional native round. |
| CI failures/reruns/flakes | Both full technical PR CI runs (initial candidate and native correction) succeeded. Earlier red Review gate runs waited for current-head native review/owner acceptance; they are not classified as test flakes. Overall workflow rerun count and agent wait time are not captured. |
| Main verification | Fetched merge 5f3b738 and `git diff --quiet 4f612dc origin/main` returned zero. Main [CI 39308131797](https://github.com/rbctmz/ai_trainer/actions/runs/39308131797) SUCCESS: **3658 passed /39 skipped /82 deselected**, 275.03s; **58 E2E passed**, 269.27s; **24 contract assertions passed**, 4.30s. Main [Secret scan 39308131852](https://github.com/rbctmz/ai_trainer/actions/runs/39308131852) SUCCESS. No redundant local full-suite rerun on the byte-identical merge tree. |
| Escaped defects / acceptance limits | No linked post-merge defect observed at this immediate snapshot; this is not proof of absence. Browser acceptance is synthetic; owner-observed athlete UX and live rollout were not performed. No personal SQLite, real provider write or backfill. |

**Verified by:** GitHub PR/issue timestamps and final head; native full review
5571637188, [clean receipt 6273981670](https://github.com/rbctmz/ai_trainer/pull/701#issuecomment-6273981670),
three resolved review threads and durable status
`review-gate/codex-clean/6273981670:4f612dcb34` created by github-actions[bot].
The repository review-gate.cjs evaluated the authenticated receipts as 2 rounds,
1 current-head and 0 unresolved threads; acceptance changed only after explicit
owner authorization. Exact technical handoff is
[recorded in #701](https://github.com/rbctmz/ai_trainer/pull/701#issuecomment-6274074028).

**Delivery and remaining work:** intermediate drafts #695–#700 were closed
without additional merges; branches/evidence remain. GitHub also reports spec
#694 MERGED after the complete stack delivery; no separate merge command was
issued for it. Unrelated S1 docs #692 were preserved. Nonblocking UI/S4 and
Domain/API follow-ups are carried into the still-open
[parent record](https://github.com/rbctmz/ai_trainer/issues/677#issuecomment-6275096581):
other-field acknowledgement/stale-context ergonomics, restore error/doc
consistency and low-level athlete-scope validation. No public bypass or partial
write was reproduced for the latter two. The M3c full writer-state evidence gap
is closed by M5. The independent milestone/spec records stay in
`docs/planning_cycle_lifecycle_execplan.md`; the post-merge documentation is a
separate Class C delta, so the accepted product head was not invalidated by an
evidence-only push.

## 2026-10-20 post-merge: issue #677 S3 / integrated PR #708

**Observed.** [PR #708](https://github.com/rbctmz/ai_trainer/pull/708) merged into
main as `9d679b3410cc7b34c9a3a554b050edaebf8ccd23` at
2026-10-20T13:43:32Z (16:43:32 Europe/Moscow), **5h 15m 58s** after opening
at08:27:34Z; +6045/−246 across53 files for the combined M1–M3 stack. The exact
accepted head was `4c0c07c0ce6cf985e41cc074be193a164edb2710`. M1
[#705](https://github.com/rbctmz/ai_trainer/pull/705) was automatically marked
merged at13:43:34Z. M2 [#706](https://github.com/rbctmz/ai_trainer/pull/706)
was closed explicitly as integrated, rather than merged again into its old M1
base. Both dependency heads (`d13d013`, `dbf9772`) are ancestors of fetched
origin/main; `git diff 4c0c07c..9d679b3` is empty. No history rewrite or branch
deletion was performed. Parent [#677](https://github.com/rbctmz/ai_trainer/issues/677)
stays open for later slices, so its final issue lead time/cohort completion is
not reported and no cohort totals are recomputed here.

| Metric | Verified outcome |
| --- | --- |
| Class and scope | Class A S3, declared in checked-in M1/M2/M3 specs and ExecPlans: executable Recovery/fallback prescriptions, explicit RPE semantics, effective-load consistency and atomic build-readiness guards. No individualized entry dose or S4 layout delivery. |
| Native review rounds | Two own native rounds per PR, six across705/706/708. Each second request was scoped to the first round's fixes. Final M1 clean receipt [d13d013](https://github.com/rbctmz/ai_trainer/pull/705#issuecomment-6291819702); final M2 clean receipt [dbf9772](https://github.com/rbctmz/ai_trainer/pull/706#issuecomment-6292097611); M3 clean receipt [32ab871](https://github.com/rbctmz/ai_trainer/pull/708#issuecomment-6291007773). Independent working-session rounds are recorded separately in slice evidence; they are not inferred from GitHub objects. |
| Pre-merge findings | Native review found seven P2: three M1 documentation/evidence defects, three M2 raw-RPE/stage/fallback defects, one M3 preserved-ID collision. All have fixing commits, written dispositions and resolved threads. M3 additionally records three independent P2 fixed-in60c2343; this is not a complete aggregate of all session findings. No native P0/P1 observed. |
| Owner acceptance and merge | Explicit owner instruction accepted post-budget exception and merge of4c0c07c. [Decision recorded](https://github.com/rbctmz/ai_trainer/pull/708#issuecomment-6292272684); privileged review-budget-exception + status: review accepted applied; latest Review gate and readiness SUCCESS/CLEAN before merge. M3 head changed after its second native round to import M1/M2 blocking corrections; no third native round, waiver or admin bypass was used. |
| Author verification | Integrated focused364passed; complete contributor3836passed,16skipped,82deselected,7 existing warnings in241.18s. Original four strict M3 XFAIL now pass. Ruff, TS contract freshness and whitespace GREEN. Current accepted-head remote Contributor-safe pytest, Web E2E, Web contract and Gitleaks SUCCESS. |
| Falsifying evidence | M2 native repro6failed/4controls, then added15 regressions; matrix1458requests/486light replacements without time/load/status/bounds violations. M3 native ID collision four behavioral RED cases then five controls GREEN, preserving malformed historical-only data. Original complete-payload oracles retained; integrated readiness-v2 six cases follow inspected version/stage/identity changes with unchanged daily-load/events/science/forecast hashes. |
| CI and environment limits | Pre-merge functional checks GREEN; historical review-gate failures were missing acceptance/current-head evidence, not functional-test results. Earlier local missing-parent SQLite and subprocess PATH failures are disclosed in existing reports; no unmeasured flaky-rate/rerun total is invented. Separate main [CI39432895573](https://github.com/rbctmz/ai_trainer/actions/runs/39432895573) on9d679b3 completed SUCCESS:3813passed/39skipped/82deselected in378.71s;58E2Epassed in261.95s;24contract tests passed in4.43s. Main secret scan alsoSUCCESS. The23 TypeScript-dependent checks are skipped in the Python-only job and covered by web-contract; local3836 and remote3813 are different environment contours. |
| Follow-ups / escaped defects / wait | Generation refusals remain explicit in#707. Pre-existing workflow ledger defect#709 counts imported dependency receipts against the integrating PR (pure4 vs same-PR control2; existing gate tests28passed). It was reproduced before merge and left outside this runtime PR; even a corrected count would not qualify the newer head without owner exception. No escaped defect causally linked to#708 observed at this snapshot; observation remains open. Active work and agent/human wait durations not captured. |

**Verified by.** Current-head GitHub checks/review-thread snapshots, the explicit
owner decision, merge REST response plus PR readback, independent ancestor/tree
checks after fetching main, and [parent completion record](https://github.com/rbctmz/ai_trainer/issues/677#issuecomment-6292326217).
Pre-merge evidence is [recorded on the PR](https://github.com/rbctmz/ai_trainer/pull/708#issuecomment-6292231345).
The primary checkout's unrelated research edits and local athlete DB were left
untouched. Next slice is M4 recent-history entry dose; technical readiness still
reports personal training suitability as `not_assessed`.


Documentation integration note (2026-10-20): S1 record#692, S2 record#704 and
the separately committed S3 record are combined for one docs-only#704 review.
Their original commits and retrospective timestamps are preserved; the shared
metrics append conflict keeps all three sections. ASR status wording now agrees
with the verified S1/S2 merges. Runtime/API/TS/test trees remain identical to
main9d679b3; this documentation delivery does not change any AC or authorize its
own merge. Current native/owner acceptance belongs to the final documentation
candidate, not the historical implementation PRs.


## 2026-10-22 post-merge: Planning M4 #710 / PR #711

**Observed:** [PR #711](https://github.com/rbctmz/ai_trainer/pull/711) merged the
accepted head `7b98ff3045d135e825e3c54db06659af4e7d0001` as
`00de15828a17719b96bf8e1dcb213c1aeca55144` at2026-10-21 21:01:23 UTC
(**2026-10-22 00:01:23 Europe/Moscow**). Class A was assigned before implementation;
this record does not recalculate retrospective prospective-cohort totals.
Scope: sport-specific initial exposure/constraints, frozen publication guards
and the explicit Planning UI consumer; no personal athlete/provider writes.

| Metric | Observed outcome |
| --- | --- |
| Calendar lead time | Issue created2026-10-21 06:00:02 UTC:15h01m21s to merge. PR created06:19:46 UTC:14h41m37s to merge. Active work versus human/CI/review wait is not captured. |
| Native review | **1/2**, clean authenticated connector [receipt6326085434](https://github.com/rbctmz/ai_trainer/pull/711#issuecomment-6326085434), reviewed exact accepted head7b98ff3. No formal submitted review object, no second request or exception; durable clean status SUCCESS. |
| Independent reviews | M4a1 round, M4b1, M4c2, UI consumer2. These are bounded milestone/delta reviews, not extra native rounds. M4c round1 reproduced an AC6 legacy demand-writer P2; fixed-in3a28f99, scoped176passed. UI round2 reviewed test-only focus synchronization6895cc0,5passed; no remaining blocking findings. |
| Accepted-source local | Contributor-safe3965passed/16skipped/87deselected/7warnings277.59s onf0650b5;63E2E passed/1warning189.89s. Final test-only correction:author5passed11.04s, independent5passed10.78s. Product code unchanged afterf0650b5; no repeated full local claim on metadata-only head. Ruff, web lint/build and contract freshness/inventory green. |
| Accepted-head remote CI | [39670959095](https://github.com/rbctmz/ai_trainer/actions/runs/39670959095) SUCCESS on7b98ff3:3942contributor passed/39skipped/87deselected/6warnings323.75s;63E2E passed276.46s;24contract passed2.84s; Ruff green. Secret scan39670959096 SUCCESS. Different local/CI dependency skips are separately reported. |
| Failures / test correction | Earlier39597418839 had a rounded-total assertion and E2E fixture/input failures;39598684871/39599528330 retained the genuine missing-dose consumer gap. That gap was implemented without bypassing the backend. UI CI39668399073 then had62E2E passes/1 keyboard assertion failure; identical-source whole CI39669348958 passed63. Focus race is inferred, not proved; unchanged local single recheck passed1, repeated-node CLI deduplicated into1 (not5).6895cc0 waits the existing step-heading focus and adds checked assertion, preserving all validation/refusal checks. Complete rerun count not captured. |
| Owner/gates | Owner explicitly accepted review, label and merge. status: review accepted applied; draft cleared; automation added status: ready to merge; Review gate39675226535 SUCCESS, CLEAN/MERGEABLE.0 review threads, no active CHANGES_REQUESTED. Merge used --merge --match-head-commit7b98ff3; no admin/force/exception or new source push. Earlier red Review gate runs are expected missing-acceptance states, not functional flakes. |
| Main verification | Fetched00de158; git diff --quiet7b98ff3 origin/main passed:byte-identical product tree. Local unoccupied main ref advanced by verified fast-forward/CAS; primary checkout's unrelated research edits/branch untouched. Main CI39675328437 was running at the initial snapshot and was verified SUCCESS on2026-10-24; main secret scan39675328884 SUCCESS. No extra local full-suite rerun on the identical tree. |
| Limits / follow-ups | No escaped product defect observed at this immediate snapshot; this is not evidence of absence. Nonblocking refusal-announcement suggestion transferred from#710 to [#712](https://github.com/rbctmz/ai_trainer/issues/712). Actual screen-reader/human athlete UX and clinical dose suitability remain unverified; no live rollout/backfill. Parent#677 remains open for remaining work. |

**Verified by:** live PR head/merge timestamps, clean native receipt, zero review
threads, final CI logs and review-gate success; explicit owner decision in the
task. The full source/evidence chain is in
[ExecPlan](planning_entry_dose_m4_execplan.md),
[slice/review record](planning_entry_dose_m4_slice_spec.md) and
[UI evidence](design/evidence/issue-710/README.md). Post-merge bookkeeping is a
separate Class C documentation delta; it does not invalidate the accepted product
head or authorize its own merge. Synthetic dose-envelope checks are not clinical
validation, and calendar timestamps are not a productivity/active-time claim.


## 2026-10-23 post-merge: issue #677 S4 / PR #715

**Observed.** [PR#715](https://github.com/rbctmz/ai_trainer/pull/715) merged into
main as `3aed0ac7decae36612ba5931073106c3d89697f2` at2026-10-23T19:52:56Z
(22:52:56 Europe/Moscow),37h25m46s after opening. [Issue#714](https://github.com/rbctmz/ai_trainer/issues/714)
was created2026-10-21T21:24:48Z and closed automatically at19:52:57Z on23October:
46h28m09s issue lead time to closure. These are calendar durations, not active
work/wait measurements. The delivery adds5362/removes206 lines across113files,
including versioned synthetic screenshots and evidence.

| Metric | Verified outcome |
| --- | --- |
| Class/scope | Original Class B confirmation UI expanded with explicit owner authorization to Class A raw-current→final-proposed comparison, optional retained API/TS field and paired summary/calendar. No dose/model policy, persistent schema, current-GET enrichment or live athlete write. |
| Native review | Two authenticated clean rounds: [historical9d41e2b](https://github.com/rbctmz/ai_trainer/pull/715#issuecomment-6348441790), [final0ba1d0b](https://github.com/rbctmz/ai_trainer/pull/715#issuecomment-6372699848). Second request scoped to delta since first; zero review threads. No third round, budget exception or waiver. Independent working-session milestone reviews are separate; no aggregate total inferred. |
| Findings | No native P0/P1/P2 reported. Comparison extension local checks found3blocking P2: reset-history wording fixed-in93a37ec, incomplete steps falsely complete fixed-inc7b42f5, hidden rest-phase change fixed-inc324c9e. Each independently verified after reproduction. Other historical milestone findings are not aggregated into this count. Extra focus/transition UI detail remains a nonblocking suggestion tracked in#714. |
| Checks/evidence | Final exact-head functional CI40007660958 and Gitleaks40007660977 SUCCESS. Clean C2 contributor contour3991passed/16skipped/101deselected; final highlight23S4UI tests and33mobile/polish/contract checks, lint/build/extractor/Ruff/diff pass. Temporary actual new/edit/replacement/cancel/lost-response/same-identity replay and320px probes pass. Local/CI contours are not added together. |
| Owner/gates/merge | Explicit owner decision accepted review, label and merge with disclosed UX-check limitation. Review gate40014828026 SUCCESS and CLEAN before squash merge matched exactly0ba1d0bb1b7578019f6c694f4b9b51970b3cb785. No force/admin bypass. |
| UX limits | Initial comprehension failed; revised edit facts identified, replacement acknowledged after a narrower question, safe retry selected. Availability/total received explanation; entire unaided-owner criterion is not claimed. Owner accepted this recorded limitation. No population usability or live training suitability claim. |
| CI/environment | Review-gate red runs before current receipt/owner acceptance are expected process gates, not test flakes. Earlier contributor preflight failure was reproduced as missing venv PATH and resolved in invocation, no startup change. Screenshot viewport/status omissions were evidence-helper fixes. Total reruns/flakes and agent/human wait time not captured. |
| Main/escaped defects | Fetched main3aed0ac tree is identical to reviewed0ba1d0b; local main synchronized without altering unrelated primary research edits. Separate main CI40014890716 was pending at the initial snapshot and was verified SUCCESS on2026-10-24; main Secret scan40014890702 SUCCESS. No linked escaped defect observed at this snapshot; observation remains open. No redundant local full-suite rerun or live restart. |

**Verified by.** Merge REST readback, fetched tree comparison, issue closure,
current-head checks, privileged acceptance/ready labels and linked native receipts.
[Owner decision](https://github.com/rbctmz/ai_trainer/issues/714#issuecomment-6373464554)
and [C4 outcome/limitations](reports/2026-10-23-planning-comparison-c4/README.md)
remain explicit. Parent#677 remains open; #707/#712/#713 are not closed or merged
by this delivery. This Class C post-merge documentation does not reopen the
accepted product review or authorize its own merge.


## 2026-10-24 post-merge: final #677 countdown repair / PR #717

**Observed.** [PR#717](https://github.com/rbctmz/ai_trainer/pull/717) merged at
2026-10-24T08:34:05Z (11:34:05 Europe/Moscow) as
`ae557d4ceb8af4d3da9a7ef46ca6734200036413`. Accepted/reviewed head
`222a81324b367a1bfba06c244a1517eebba5f8eb` has an identical fetched main tree.
The existing first acceptance gap in#677 was a pre-existing overview caption,
byte-identical before/after#715, not an escaped regression attributed to S4.
Issue#677 closed automatically08:34:06Z; all original checkboxes were then updated.

| Metric | Verified outcome |
| --- | --- |
| Class/scope | Class C, four source additions/one caption replacement using existing server count/actionability. Saved event name/date retained; no client date calculation, new contract, dose/persistence/provider change. |
| Regressions | Separate RED9dee5fc:5failed/1future control passed. GREEN222a813:6UIcases/51related overview/lifecycle/contract checks, lint/build/freshness/Ruff/diff passed. Actual temporary backend cases plus two never-confirmed legacy/disabled display controls; no planning evidence mutation or page overflow. |
| Native execution | Two owner-authorized requests after the first remained running; one authenticated [clean receipt6381993129](https://github.com/rbctmz/ai_trainer/pull/717#issuecomment-6381993129) and completed/no-findings summary on exact222a813. The shared summary does not attribute completion to one remote execution, so retry causality and two completed rounds are not claimed. Conservatively2/2 requests; no third request, waiver or budget exception. No native P0/P1/P2 reported. |
| Owner/gates/merge | Explicit owner acceptance of#717, acceptance label and merge/closure after automatic approval review rejected earlier generic authorization. Source unchanged. Review gate/readiness40078474270 SUCCESS, CLEAN and zero review threads before SHA-matched squash merge; no admin/force bypass. |
| CI | Final functional CI40074663278 and Gitleaks SUCCESS. Separate main CI40078546692 was pending at the initial snapshot and was verified SUCCESS on2026-10-24; main Secret scan40078546642 SUCCESS. No redundant local broad run on the byte-identical merge. Red review gates before result/acceptance are process gates, not test flakes. Total reruns/flakes/active and wait times not captured. |
| Working tree/follow-ups | Local main ref synchronized. Primary checkout now clean on user-selected research/intervals-apps-2026-10 at4cfd6f1 and was not switched or modified; local running app not restarted. #707/#712 and docs#713 remain separate. Post-merge record appended to existing unreviewed#716 rather than opening another docs PR. |
| Escaped defects/limits | No linked escaped defect observed at this immediate snapshot; observation remains open. Tests are synthetic, no personal DB/provider writes or training-suitability claim. Existing S4 coached/clarified UX limitation remains recorded and was accepted separately. |

**Verified by.** [Explicit owner acceptance record](https://github.com/rbctmz/ai_trainer/issues/677#issuecomment-6382040407),
GitHub merge/issue readbacks, current-head checks, fetched tree comparison and
[closed parent](https://github.com/rbctmz/ai_trainer/issues/677). A separate docs
review/merge decision still applies to#716; accepted product head was not changed
by outcome-only pushes.


### Documentation consolidation / 2026-10-24

The M4 record from#713 was first included in#716 with the S4 and final#677
records. All three post-merge main CI runs above are verified SUCCESS.
Earlier open-parent/pending-CI statements describe their original snapshots;
#677 is closed by#717. Native review of#716 completed with an authenticated
[clean receipt](https://github.com/rbctmz/ai_trainer/pull/716#issuecomment-6386163847)
on865bd61 after two requests and one visible completed result; attribution to
one remote execution is unknown. No third request on#716 was made.

The owner then explicitly requested merging all remaining documentation. Existing
#722 is the single final candidate: the full records from#713/#716, the dated
research from#718, and the#719 manual acceptance script. Each source branch is
retained in merge ancestry; product code matches the updated main. The final
candidate has its own native review and CI, and the owner merge decision is
already explicit. After merge, close#713/#716/#718 as included. No new product
AC or runtime behavior is added by the bookkeeping; the#719 script remains a
future manual acceptance task, not a claim that it passed or authorization for
paid subscriptions/provider writes. Product follow-ups#707/#712 remain separate.


## #624 M0 spec — #724, owner merged 2026-10-24

[PR #724](https://github.com/rbctmz/ai_trainer/pull/724) opened
2026-10-24T18:15:01Z and merged at 20:56:29Z as `276eec6`: PR calendar cycle
2h 41m 28s, active work/wait not captured. Parent #622 and implementation issue
#624 stay open; issue lead time is not complete. M0 was docs-only preparation
for a Class A runtime track.

Observed: two manual native rounds: `ae554b23ab` (two blocking P2) then scoped
verification `9ae7676431` (clean). Both findings received fixed-in `9ae7676`:
future SQLite sidecar namespace overlap and selected-platform-store false
legacy detection. Open review threads at acceptance snapshot: 0. Functional CI
and Gitleaks green on reviewed HEAD. P0/P1: 0 observed; CI rerun/flake count and
active agent wait not captured. No implementation/live data operation was
included in this merge. Escaped defects: none linked as of 2026-10-25; observation
remains open. Verified by GitHub merge metadata, native result
[6388479205](https://github.com/rbctmz/ai_trainer/pull/724#issuecomment-6388479205)
and the two fixed-in review threads. M1 code needs its own review/owner merge.


## #624 M1 runtime path — #726, owner merged 2026-10-25

[PR #726](https://github.com/rbctmz/ai_trainer/pull/726) opened
2026-10-24T21:19:04Z and merged 2026-10-25T06:42:58Z as
89fa21ac1e600e2372b793ca5006c8d3f9160e08: calendar cycle 9h 23m 54s;
active coding/wait not captured. Class A runtime milestone; #624/#622 remain
open. Accepted head 9146f73349f517577729497b5325990657fceb7e and merge tree
matched. 18 files, +958/-38, four commits per GitHub merge metadata.

Observed: native budget 2/2 completed rounds (4cd0ca6 findings, 9146f73 scoped
clean); one historical technical retry before the first completed result.
Three blocking P2 fixed-in 9146f73 with written dispositions: native case parent
identity; symlink/.. explicit-path compatibility; private directory for fresh
implicit restore. Open threads at acceptance: 0; P0/P1 observed: 0. Functional
CI/Gitleaks/Review gate GREEN, CLEAN before explicit owner-authorized merge;
no admin bypass or review-budget exception. Local 4077 passed / 18 skipped /
116 deselected; 95 focused, ruff GREEN, isolated synthetic source/DB/home only.
Initial M1 CI had two subprocess PYTHONPATH failures (harness corrected before
review); no assertion of zero CI reruns/flakes, total not captured.

Verified by PR metadata, [scoped clean receipt](https://github.com/rbctmz/ai_trainer/pull/726#issuecomment-6394413673),
accepted head/merge-tree comparison and owner merge instruction in the task.
Personal checkout/DB/env/services untouched. No linked escaped defect observed
as of 2026-10-25; observation window remains open. M2 migrate and M3 drill were
not part of this merge. Outcome recorded in M2 changeset, no standalone docs PR.


## #624 M2 offline migration — #727, owner merged 2026-10-25

[PR #727](https://github.com/rbctmz/ai_trainer/pull/727) opened
2026-10-25T07:14:18Z and merged at 08:47:22Z as
66c7d5f71f0d133ff7c5a6f842c8c096df469641: calendar cycle 1h 33m 04s;
active work/review-wait not captured. Class A runtime milestone, 9 files,
+960/-36, one source commit; #624/#622 remain open for M3.

Observed: one native round, [clean receipt](https://github.com/rbctmz/ai_trainer/pull/727#issuecomment-6395373496)
on accepted d0d36b669c1c1c001f12e16c8dccd4e89de80e5d, budget 1/2. Zero
findings/threads or active CHANGES_REQUESTED. No repeat/native exception or
source push after review. Labels review accepted/ready applied; latest Review
gate SUCCESS, CLEAN and exact SHA checked immediately before merge. Initial
merge attempt was refused by permission auto-review for missing explicit
approval; actual merge followed the owner's specific confirmation. No bypass.
Historical Review gate failures before acceptance are expected gate state,
not functional CI failures. Functional CI/Gitleaks green; no failed functional
run observed for this head, total flakes not captured.

Verified by GitHub PR/merge metadata, authenticated clean ledger status,
current-head CI and merged-tree equality. Local final focused 181 passed;
full 4175/18 skipped/116 deselected (three later test-only cases included in
focused). Linux contributor-safe CI: 4156 passed / 40 skipped / 116 deselected,
317.18s; report platform skips separately. Native Windows/ACL/live migration
not run. Primary checkout, .env, personal DB/services unchanged. Completed M2
branch removed only after ancestor/tree proof; M3 branch fast-forwarded to
merged main. No linked escaped defect observed in this task as of 2026-10-25;
observation window open. M3 outcome goes into its changeset, no docs-only PR.


## #624 M3 synthetic relocation acceptance — #728, merged 2026-10-25

[PR #728](https://github.com/rbctmz/ai_trainer/pull/728) opened
2026-10-25T09:00:14Z and merged at 09:55:24Z as
b75d510a1d236c3f1d9fee080e32597aa6adb5ec: calendar cycle 55m 10s;
active work/wait not captured. Seven files, +537/-18, one source commit, no
production code/API/schema change. #624 closed COMPLETED; parent #622 remains
open for #625 then #623, off-device #626 deferred.

Observed: [one native clean round](https://github.com/rbctmz/ai_trainer/pull/728#issuecomment-6396026623)
on accepted 5ed589e711fb55d536903803274f8835fab17441, budget 1/2; zero
findings/threads/active CHANGES_REQUESTED. Owner explicitly accepted review and
merge/#624 closure; accepted/ready labels, latest Review gate SUCCESS and CLEAN
checked immediately before merge. No source push after native review, retry,
exception or admin bypass. Historical Review gate failures before human
acceptance were expected, not functional CI failures.

Verified by current-head CI, authenticated clean ledger, GitHub merge/issue
metadata and merged-tree equality. Local combined 191 passed; full
4184/18 skipped/116 deselected, 294.29s. Linux contributor-safe
4162/40 skipped/116 deselected, 496.61s; Web E2E/Web contract/Gitleaks GREEN.
Initial local M3 1-fail/5-pass was fixture power-TSS metadata without watts;
raw-column/repair-path check isolated it, fixture uses current resolver, no
product fix. No failed functional CI run observed for this head; aggregate
flake count not captured. Native Windows/ACL, live migration/service restart
not run. Primary checkout/DB/env/services unchanged; completed M3 branch
removed after tree/ancestor proof. No linked escaped defect observed in this
task as of 2026-10-25; window remains open. Outcome included in #729 changeset,
no separate docs-only PR.


## #729 review metrics projection — #730, merged 2026-10-25

[PR #730](https://github.com/rbctmz/ai_trainer/pull/730) opened
2026-10-25T16:10:14Z, merged 16:44:03Z as
12615561218bf2b5e5288d3a5ed2f9cf01f11145: calendar cycle 33m49s; active coding
and wait not captured. Class B, 11 files +448/-84, one source commit.
[One clean native result](https://github.com/rbctmz/ai_trainer/pull/730#issuecomment-6400189273)
on 813eb73634b3f6ff517439d8ae063192b8d5efdb, 1/2 rounds, zero findings/threads
at acceptance. Explicit owner acceptance/merge; functional CI, Review gate
and CLEAN checked before merge, no bypass/source push after review. Local
44 Node + 7 Python guards; Linux CI 4162 passed / 40 skipped / 116 deselected.
Functional reruns/flakes not captured; initial gate refusal before acceptance
was policy state. Trusted workflow actually published the
[metrics comment](https://github.com/rbctmz/ai_trainer/pull/730#issuecomment-6400332484),
not just a renderer preview. Closed-state Not ready is not a merge failure.
Issue #729 closed; branch cleanup after tree equality. No live-data/service
operation; no linked escaped defect observed in this task as of 2026-10-25,
observation window open. Outcome included with substantive #625 M1, without a
separate post-merge docs PR. Metadata/receipt refreshed from GitHub for this record.


## #625 M1 specification — #734, merged 2026-10-26

[PR #734](https://github.com/rbctmz/ai_trainer/pull/734) opened
2026-10-25T19:45:38Z and merged 2026-10-26T11:05:43Z as
b68fc69013d15701e8cfb928ab790248149b69c3: calendar cycle 15h20m05s;
active work/review or owner wait not captured. Class A specification, six files
+576/-0, two source commits. One [clean native receipt](https://github.com/rbctmz/ai_trainer/pull/734#issuecomment-6402616927)
on accepted 2c08b95eb56adb5af8089d14d64341560d0e22a4, 1/2 rounds, no findings/threads.
Explicit owner acceptance/merge, latest Review gate/functional CI/Gitleaks GREEN
and CLEAN verified before normal exact-head merge; no source push after review
or bypass. Historical failed review gates preceded human acceptance, not
functional failures. Functional reruns/flakes and active coding time not captured.
Local synthetic characterization, Ruff, diff and 58 local links GREEN; reviewed
and merged trees identical. #625/#622 remain open for M2 onward; completed M1
branch removed after ancestor/tree proof. No linked escaped defect observed in
this task as of 2026-10-27; observation window open. No personal DB/env/service
operation. Outcome included in substantive M2 changeset, no extra docs-only PR.

## #625 M2 guardrails — #738, merged 2026-10-28

[PR #738](https://github.com/rbctmz/ai_trainer/pull/738), opened
2026-10-27T06:57:13Z and merged 2026-10-28T07:13:01Z as
1c2e4c42f628af8965c2afa912c9027f6358dfe8, completed two review rounds.
Two confirmed P1 findings were fixed; zero unresolved review threads at owner
acceptance. Exact-head CI and accepted review gate were green before merge.
The separate intermittent E2E HTTP 500 is tracked in #739; its cause was not
established. M2 establishes pytest boundaries, not M3/M4 acceptance; #625 and
#622 remain open. No personal database or service was modified.

## #625 M3 entrypoints — #740, merged 2026-10-28

[PR #740](https://github.com/rbctmz/ai_trainer/pull/740) was merged as
1fd39a82a61f9358971e93c7ec36cffe08ed1721 after one clean native review on
069bd8707b7674a586e9b61d643cd172da366a58, owner acceptance and green current
checks; no unresolved review threads, reviewed and merged trees identical.
Initial Linux E2E was 91/92 with stale cycle UI; one same-head CI retry passed
92/92. The cause of the original failure remains unknown. A distinct UI failure
when status refresh fails was reproduced synthetically on main and recorded in
[#741](https://github.com/rbctmz/ai_trainer/issues/741); it is not asserted as
the cause of the CI failure. No personal DB or service was accessed. M4 remains
necessary for #625; #622 stays open. Outcome recorded in substantive M4 work,
without a separate docs-only PR.

## #625 M4 acceptance — #742, merged 2026-10-28

[PR #742](https://github.com/rbctmz/ai_trainer/pull/742) merged as
15797260f5abb05f24ea3052358cb8dfb31627ff after one clean native review on
c6bec1edcbec14dea635b6d5b4acdb5ac92b696a, owner acceptance, CLEAN and current
functional CI green. No unresolved threads; reviewed and merged trees identical.
Local 291 focused / 4286 full / 92 E2E; Linux 4260 full / 42 skipped / 116
deselected, E2E green. Native Windows/ACL NOT RUN. #625 closed; #622 remains
open, #741 distinct. Outcome recorded in substantive #623 M1, no docs-only
follow-up PR; no personal DB or service operation.

## #623 M1 specification — #743, merged 2026-10-28

[PR #743](https://github.com/rbctmz/ai_trainer/pull/743) merged as
4230a9db77cc1538d3055ad5ac949d893224109c after two native rounds. Two confirmed
P2 inconsistencies (pre-reset retention and schema-cookie generation) were
reproduced synthetically and fixed in 695e3ac; second delta review clean on
that head, both threads resolved. Owner accepted, current CI and CLEAN checked
before merge; reviewed/merged trees identical. Specification only, no personal
DB/service/feature activation. #623/#622 stay open for M2–M4. Outcome is included
with substantive M2 work, without a separate post-merge docs PR.

## #731 A1 partial delivery — #733, merged 2026-11-03

[PR #733](https://github.com/rbctmz/ai_trainer/pull/733) opened
2026-10-25T17:07:05Z and merged 2026-11-03T18:55:41Z as
4f00dc3ab7bec3882391a0b08a9535d5f2275451: calendar cycle 9d01h48m36s;
active author/checker time and owner wait are not separated. Fourteen changed
files, +1920/-152. Two clean native delta receipts, on 212023f and final
b71a994; zero unresolved threads. Owner explicitly accepted review and merge;
current functional CI, Gitleaks and Review gate GREEN, CLEAN checked before an
expected-head normal merge. Reviewed and merged trees identical; main CI later
passed. No third review or bypass. Historical isolated local 4172 passed /
39 skipped / 116 deselected belongs to 212023f, not the later integration head;
functional retries/flakes were not measured. No personal DB/service write.
#731/#660 remain open for residual scope; #616 remains separate. Private A2
and the duration experiment are separate evidence, not proof of live-screen
acceptance. Outcome recorded in this substantive experiment, no outcome-only PR.

## #623 M2 snapshot core — #744, merged 2026-11-04

[PR #744](https://github.com/rbctmz/ai_trainer/pull/744) merged as
e98b138e14371055d57ec5bdbca959bffb5eaae9. Two native rounds: 2 confirmed P2s
on 25f344f reproduced/fixed in 4c59aa9; second delta round clean on 4c59aa9.
Both threads resolved. After review, main was merged into the branch as e5125bb;
its tree exactly matched automatic merge-tree reviewed-head + main (53e98e5).
Owner explicitly accepted review-budget-exception and accepted review; current
Review gate GREEN/CLEAN before exact-head merge. Functional CI: 4294 passed,
42 skipped,116 deselected; 92 E2E, contract and Gitleaks GREEN. Earlier same-head
CI retries are documented in the PR; their transient sync/HTTP500 causes were
not established, #739/#745 remain separate. Shared-checkout cleanup was refused
by automatic permissions review and then explicitly deferred by owner because
parallel work continues. No checkouts/services/personal DB were changed.
M3 uses a new managed worktree from merged main. Outcome included with substantive
M3, without another docs-only PR. #623/#622 remain open for M3/M4; feature stays off.

## #623 M3/M4 outcomes — consolidated with substantive #749, 2026-11-05

[#746](https://github.com/rbctmz/ai_trainer/pull/746) merged 9ee042c on
2026-11-04 after two native rounds: one P2 reproduced/fixed in1386c2c,
final delta clean, zero open threads, explicit owner acceptance and GREEN/CLEAN.
Reviewed and merged trees equal. Accepted source CI4323/42/122, E2E98 PASS;
initial E2E guard refusal and one same-head retry remain disclosed, not claimed
fixed by rerun. Personal DB/config/services unchanged.

[#747](https://github.com/rbctmz/ai_trainer/pull/747) merged23e85ec on
2026-11-05 after two native rounds: two P2 reproduced/fixed after8b255fa,
round2 clean on6a61ee4, zero open threads. Later merge-main4d3a915 had the same
tree as6a and merge23e; owner explicitly accepted review-budget-exception and
review on4d before GREEN Review gate/CLEAN exact-head merge. No third round.
Accepted4d CI4349/42/124 and E2E100 PASS; local full4374 was an earlier checkpoint,
not an exact4d native rerun. Functional retries and prior HTTP500/guard
observations remain disclosed in PR evidence. #623 CLOSED for implementation/
synthetic acceptance; #622 OPEN, AUTO_BACKUP_ENABLED default false, no live
activation. Task branches removed; clean detached folders preserved because
managed archive refused removal of the chat checkout; generated evidence was
preserved privately. Parallel #731 checkout untouched.

Verified remote merge SHAs/states again during #749 preparation. The rollout
read-only preview then found an unrecognized legacy schema, tracked as
[#749](https://github.com/rbctmz/ai_trainer/issues/749), not hidden as a successful
personal activation. Source main/WAL unchanged. Off-device remains #626;
platform/live acceptance and long-term escaped-defect observation remain open.

## #749 compatibility — pre-review checkpoint, refreshed 2026-11-14

[PR #750](https://github.com/rbctmz/ai_trainer/pull/750), checked implementation
e19dbe2:4 expected RED failures/13 passing rejections →17 dedicated GREEN;
280 related cases PASS. Local read-only checker found no blocking findings
(17 PASS, clean status). Native rounds0/2; no acceptance/merge/live activation.
Remote e19 CI run42017009355:4366/42/124 PASS and100 E2E PASS; contract/Gitleaks
GREEN. Local full4389/18/124 +1 localhost-bind permission refusal is retained
as non-GREEN evidence; isolated same-code permitted-localhost case1 PASS,
not a full rerun. Final evidence update changes documentation only. No new
dependency/backup engine or personal-store mutation; full source fingerprints
and publication guards remain the existing implementation.

## #626 M1 specification outcome — with substantive M2 #754, 2026-11-14

[PR #753](https://github.com/rbctmz/ai_trainer/pull/753) / #752 merged as
`1c6f18bb988225900cf2e1acd4a4b9b93744f00e`, reviewed HEAD `975b862c5955`.
Native Codex review 1/2 clean (receipt 6880046588); explicit owner acceptance
6880310932, GREEN Review gate/CLEAN before merge, zero unresolved threads.
Reviewed/merged tree `38c2d659ab1f8b2366b78026a3ce00e46a8aa107` equal.
Functional CI, contract, E2E and secret scan succeeded; no native rerun requested.
Independent spec full+delta checker found one blocking P2 (hourly uploader over
daily-only checks could delay raw writes up to 24h59m), fixed-in `a32e497` by
requiring the existing fresh snapshot check before each upload. Zero open P1/P2
at handoff. Lead/cycle/active/wait times not captured; escaped-defect observation
remains open. This is specification acceptance, not live backup acceptance.

Observed: Git cleanup initially stopped at an automatic-review usage limit;
the subsequent normal permission retry succeeded. Local main fast-forwarded,
only the known M1 task branch removed locally/remotely with expected remote SHA;
primary #731 checkout/services/personal DB unchanged. Inferred: the limit was
temporary permission availability, not evidence of unsafe Git content.
Verified by: exact merge/tree readback and the successful expected-ref cleanup.
#626/#622 remain open; M2 proceeds on its own branch with default disabled.

## #626 M2 transport outcome — with substantive M3 #757, 2026-11-15

[PR #755](https://github.com/rbctmz/ai_trainer/pull/755) closed #754/#756 and
merged as `27e540589927fc3ada8688d85e56f9ac219d46e0` at2026-11-15T16:26:18Z.
PR opened2026-11-14T19:13:58Z: cycle21h12m20s. Reviewed b339cd8; native1/2
clean receipt6891546185, owner acceptance6897592867, latest Review gate43735398894
GREEN and CLEAN before normal SHA-bound merge. Both trees equal
`e23dfc6378ee55fb8bca446add530da588904e2c`. Independent checker2blockingP2 fixed
in89e2a8f, zeroP1; scoped diagnostic/guard deltas READY. No native rerun.
CI1343:4439PASS/43skipped/124deselected,100E2EPASS; local4466/16/124 and100E2E.
An earlier E2E99/1 lacked status/body; new diagnostic97/3 reproduced scratch
sidecar nlink0 refusals, fixed-inb339cd8 with3RED/74focusedPASS. Original historical
failure cause is not proven; #739 stays open. Final CI/secret/contract green.
Local main synced and known task branch removed with expected remote SHA;
managed worktree retained for M3. Primary #731/personal store/services unchanged.
Default-off transport is delivered; API/UI/full-domain drill belong to M3 and
live activation remains owner controlled. Escaped-defect observation remains open.

## #626 M3 and #622 live acceptance — 2026-11-15

[PR #758](https://github.com/rbctmz/ai_trainer/pull/758) / #757 merged as
`2f42cf7babd849bc75c3a3f50e312ad98232bf8f` at17:41:37Z. Opened17:21:03Z:
cycle20m34s. Reviewed6cde12c; native1/2 clean receipt6898517623, explicit owner
acceptance6898577928, GREEN Review gate43742493534/CLEAN before SHA-bound merge.
Reviewed/merged trees equal c26b8b32eef255f8314cbc5c616ef0d1b1436c06. No second
native round. Working-session checker reproduced phase-state P2, fixed-in aa1d61b;
completion audit lost-source hourly refusal reproduced/fixed-in7342553, scoped
checker READY, zero remaining blockers. These are distinct from native review.

Final CI1345/run43740616194:4467PASS/44skipped/156deselected,132E2EPASS;
contract/Ruff/Gitleaks/link GREEN. Local focused87PASS; phase-fix full4490PASS,
16skipped/156deselected, plus5separately collected lost-source audit cases PASS.
FullE2E132PASS, web lint/build/24contract checks GREEN. Initial Node25 failure
was missing dylib; retry used existing Node22. Synthetic native LOCAL RTO4.362s
is separate from the later real Cloud.ru measurement. #739 remains open; these
results do not establish the cause of its historical E2E500.

Owner then explicitly confirmed current working DB and the concrete live
rollout, retaining source/safety backup/rollback. Existing primary checkout
updated to main2f42cf7, no second runtime; previous branch retained. Working DB
activated outside checkout, original user data preserved, local snapshots on.
Owner personally entered the restic password and confirmed full recovery kit
in iCloud Passwords on another trusted device. No password/key material in Git.

Real Cloud.ru encrypted upload, exact-ID no-cache readback and full-domain drill
PASS. Independent fresh recovery config without receipt and denied source/local
snapshot access restored in11.186s; production untouched. Wrong-password exit12.
Installed hourly LaunchAgent completed RunAtLoad exit0; readback18:34:56Z,
local/cloud API and working UI ready. Exact prefix listing18:35Z:10STANDARD
objects,3,513,529bytes. Final private-permission/runtime/schedule audit18:49Z PASS.

This records initial live acceptance, not a month of operation or an unconditional
RPO guarantee: Mac sleep/offline/credential loss can miss runs. Cloud prune is
absent, cost belongs to owner; bucket privacy owner-reported, policy not separately
audited. Windows/ACL unverified; escaped-defect observation remains open. Public
closure evidence is in #626/#622; private receipts stay outside Git. This factual
documentation update is Class C: no behavior, contract or retention-policy change.

## Class A Post-Merge Record — PR #766 / issue #761 (17.11.2026)

M1 trainer-authored swimming library merged16.11.2026 as
`50421021545aba4b9d19274152eb899c4bcde610`. PR opened15:14:46UTC, merged19:44:14UTC;
calendar PR cycle4h29m28s, active work/wait time not captured. Issue lead time
not captured in this receipt. One native clean round on`3cc405af38` (1/2), no
formal review objects or inline findings visible in the readback; owner accepted
review and authorized merge in chat. Current-head CI green at acceptance,
4573passed/44skipped/156deselected per M1 acceptance receipt. Local pre-merge
DSH subprocess timeout and Node25 dylib limitation were disclosed separately;
CI result is not a claim that the local broad contour was entirely green.
No escaped defect linked to #766 observed at this checkpoint; observation remains
open. Source: [PR](https://github.com/rbctmz/ai_trainer/pull/766),
[authenticated clean result](https://github.com/rbctmz/ai_trainer/pull/766#issuecomment-6920963666).

Observed: GitHub readback confirms merge SHA/timestamps and one clean current-head
comment, reviews array empty. Inferred: review used1of2rounds, not zero merely
because the clean result is a comment. Verified by: gh pr view766 JSON on17.11.2026.

## Class A Post-Merge Record — PR #768 / issue #767 (17.11.2026)

M2A private swimming exercise catalog merged as
`d2e1cf364e988cf1a64dd64b1de8060f2b5e23d6` at07:55:43UTC. Opened16.11.2026
22:10:13UTC: calendar PR cycle9h45m30s; active work/wait split not captured.
One native round on fd66f9d695 (1/2), clean result6941845120; explicit owner
acceptance in chat and receipt6942163804 before SHA-bound protected merge.
No second full-diff round or unresolved findings. Final Linux CI4603PASS /
45skipped /156deselected; web contract/E2E/populated TS and secret scan GREEN.

First CI failed because a combined API/TS test assumed web dependencies in the
Python job. Fixed-in fd66f9d: always-on HTTP test plus guarded extraction and
explicit populated check after npm ci. Local167focusedPASS, Ruff/lint/build
PASS; broad sandbox4621PASS/18skip plus8localhost-only failures, separately
resolved by permitted51+1PASS reruns. This is not one green local broad run.
User checkout/runtime, athlete DB and watches were not updated by remote merge.
No escaped defect linked to #768 observed at this checkpoint; observation open.
Verified by: authenticated PR metadata17.11.2026 and final current-head CI/review
readback. M2 Coach/import UI remains active under #762; #769 is its next slice.

## Class A Post-Merge Record — PR #770 / issue #769 (17.11.2026)

M2B source-bound rich swimming drafts merged
`ee8279b75c91f3ba91dd13c50244608722140a64` at08:54:02UTC. Opened08:32:14UTC:
calendar PR cycle21m48s; active/wait split not measured. One clean manual native
round on3bce1d6701, receipt6943004418,1/2budget and zero open threads. Owner
explicitly accepted review/merge in chat; acceptance recorded before SHA-bound
merge. Issue769 closed; no extra full review. Final Linux CI44047810688:
4645PASS/46skip/156deselected; E2E132PASS, populated TS2PASS, contract and secret
scan GREEN. Local139combined focusedPASS, then2additional atomic/snapshot cases
in a33-test focusedPASS; Ruff/lint/build/diff PASS.

Full local sandbox4659PASS/18skip/156deselected +7fail/5errors. Separate permitted
rerun52PASS,4DSH timeout failures persist. A short-limit case reproduces on an
isolated clean git archive of baseline d2e1cf3 (60.26s); script/test diff empty.
Cause unknown; no claim of one fully green local broad run or proven platform
cause. Leftover synthetic processes checked absent. Public final bundle in PR770.
No escaped defect linked to #770 observed at this checkpoint; observation open.
Active full M2 goal continues in #771/#772; user runtime/personal DB not updated.

## Class A Post-Merge Record — PR #773 / issue #771 (17.11.2026)

M2C bounded swimming Coach tools merged8ba8e497949acb76c2f7ade7d4283608f67a4577
at14:15:18UTC. Opened09:28:06UTC: calendar PR cycle4h47m12s; active/wait split
not measured. Native round1 found2blockingP2s; own RED d227749 reproduced3HTTP
failures. Fixed-in07f241f: question completion-claim guard and truthful committed
revision when readback fails. Both threads resolved, scoped native round2 clean
(receipt6949480707), budget2/2. Explicit owner acceptance preceded SHA-bound merge.

Final CI44092282658:4677PASS/47skip/156deselected;132E2E,3populated TS, web lint/
build/contracts and secret scan GREEN. Final focused156PASS. Earlier local broad
4680PASS/18skip/156deselected plus8fail/5errors:4unchanged DSH timeouts,
8localhost cases subsequently52PASS under permitted execution, and1artifact
freshness failure from regeneration during an already-collected run. Fresh
full web-contract module69PASS separately. No claim of one green local broad
run; DSH cause remains unknown. No escaped defect observed at this checkpoint;
observation open. #772 owns the user interface and full M2 acceptance. Synthetic
native/SDK stubs do not prove live-model quality. No additional paid calls or
personal runtime/DB/watch changes.

## Class A Post-Merge Record — PR #776 / issue #764 (18.11.2026)

The authored swim delivery code merged as `fb7b4ab` at 14:58:02 UTC.
The PR opened at 13:48:28 UTC. Elapsed time was 1h09m34s. Active work and
wait were not measured separately. First native review on d370da7 found
four distinct blocking P2s across five threads. RED 31b5f7d reproduced
them. Fix aa438ae confirmed provider uniqueness, retained group cues on
rests, applied the step limit after last-rest policy and retained receipt
access after the date changed. All threads resolved. The second native
review was clean and the owner approved merge on the exact head.

[Final CI](https://github.com/rbctmz/ai_trainer/actions/runs/44325933984)
passed 4754 Python and 155 browser scenarios. Ruff, contracts and Secret
scan passed. The final local focused run passed 231 checks and the two
browser cases at dark 390 px and light 1280 px.

The 250 m live control subsequently exposed an unrepresented Lap step:
the Intervals parser skipped a zero-duration step and the application
returned an unverified receipt. A separately approved change to a one
second parser field with the Lap flag recovered all nine steps in live
readback of event 157655413. The physical watch check and review of the
code correction are tracked in #764.

## Class B Post-Merge Record — PR #783 / issue #782 (2026-11-24)

[PR #783](https://github.com/rbctmz/ai_trainer/pull/783) merged as `6b520c3`
at 20:02:11 UTC. Issue lead time to merge was 1h43m53s. PR cycle time was
1h21m49s. Both are calendar time. Active work and wait time are `not captured`.
[Issue #782](https://github.com/rbctmz/ai_trainer/issues/782)

The two native rounds on `377cd08` and `2bc2372` found three blocking P2s.
`2bc2372` preserved unassessed steps and qualified statements. `cdbcab9`
checked each step claim independently within a sentence. All three threads
were resolved. Zero P0/P1 findings were observed. The merge owner accepted
the final head through the documented post-budget exception.
[Owner decision](https://github.com/rbctmz/ai_trainer/pull/783#issuecomment-7142915279)

The final local run passed 441 focused checks and Ruff. CI passed 4,805
contributor-safe tests with 47 skipped and 181 deselected. The first E2E run
had one failure after the test-only SQLite guard reported
`scratch_identity_unknown`. One failed-job rerun on the same head passed all
157 E2E tests. Web contract and secret scan passed. Zero linked post-merge
defects were observed at recording time.
[CI and rerun](https://github.com/rbctmz/ai_trainer/actions/runs/45470137892)

## Class B Post-Merge Record — PR #786 / issue #785 (2026-11-25)

[PR #786](https://github.com/rbctmz/ai_trainer/pull/786) merged as `c049fbb`
at 17:37:54 UTC. Issue lead time to merge was 21m 49s. PR cycle time was
20m 57s. Both are calendar time. Active work and agent wait time are
`not captured`. [Issue #785](https://github.com/rbctmz/ai_trainer/issues/785)

One native round reviewed `2f2c2c0` and returned no findings. There were zero
open review threads, zero observed pre-merge P0/P1 or blocking P2 findings,
and no review follow-up P2s. Review acceptance and the readiness gate passed
for the same head. [Native review](https://github.com/rbctmz/ai_trainer/pull/786#issuecomment-7169727322)

The final local cancellation suite passed 20 tests and Ruff passed. GitHub
contributor-safe pytest, web contract, Playwright E2E, and secret scan passed
with no CI reruns. No linked escaped defects were observed at recording time.
[CI](https://github.com/rbctmz/ai_trainer/actions/runs/45663091647)

## Class B Post-Merge Record — PR #794 / issue #793 (2026-11-29)

[PR #794](https://github.com/rbctmz/ai_trainer/pull/794) merged as `35666cb`
at 07:01:27 UTC. Calendar issue lead time was 34m44s and PR cycle time was
28m57s. Active work and wait time were not measured separately. GitHub closed
the issue on merge. [Issue #793](https://github.com/rbctmz/ai_trainer/issues/793)

One native review on `d401d90` completed with zero findings and zero open
threads. The owner accepted that head in chat. GitHub reported `CLEAN` after
the acceptance label and before the SHA-bound merge. [Review receipt](https://github.com/rbctmz/ai_trainer/pull/794#issuecomment-7252154646)

The synthetic regression verified that a timeout before durable snapshot
publication still prevents upload. A timeout during retention after durable
publication leaves the fresh snapshot ready for exact-ID cloud readback.
The 152 focused tests and Ruff passed. GitHub CI passed 4,829 Python tests
with 47 skipped and 183 deselected. Web contracts, Web E2E, and Secret scan
passed. Eight local cases needed localhost access and passed on targeted
reruns. [Final CI](https://github.com/rbctmz/ai_trainer/actions/runs/46233945954)

Zero linked post-merge defects were observed at the merge checkpoint.

The owner's installation was updated to `35666cb` on 2026-11-29. FastAPI
and the Today page returned HTTP 200. At 07:17 UTC, the local check reported
`ready` with `backup_retention_failed`. The current snapshot was eligible
for cloud upload while history maintenance still exceeded the local deadline.
Cloud.ru readback on that installation was pending at this checkpoint.

## Class A/B Post-Merge Record — PR #798 / issues #765 and #797 (2026-11-29)

[PR #798](https://github.com/rbctmz/ai_trainer/pull/798) merged as `ceccdf8`
at 15:56:12 UTC. PR cycle time was 2h 33m 07s. Issue calendar lead times were
13d 1h 01m 36s for [#765](https://github.com/rbctmz/ai_trainer/issues/765) and
2h 49m 58s for [#797](https://github.com/rbctmz/ai_trainer/issues/797). All
timings reflect calendar durations. GitHub closed both issues.

The first native review found one blocking P2. An activity ending early could
lose confirmed earlier step matches. `b86e442` preserved the proven prefix
and added regression coverage for a missing or unindexed ending and for
ambiguous adjacent repeats. The second round reviewed that delta, reported
no new findings, and left zero open threads. P0 and P1 counts were zero.
The owner accepted the exact head. GitHub reported CLEAN before the
SHA-bound merge. [Review](https://github.com/rbctmz/ai_trainer/pull/798#discussion_r4731562304)

The final 156 focused Python tests and Ruff passed. Local Chromium passed six
scenarios. Next.js lint and build passed. The full local run on the first
candidate had 4865 passes and one backup lock timing failure. That test passed
on a separate rerun. The final GitHub Python, contract, and Playwright jobs
passed. Secret scan was green. [Final CI](https://github.com/rbctmz/ai_trainer/actions/runs/46267652477)

The local installation was fast-forwarded to `ceccdf8`. The Today page and
its API returned HTTP 200 and showed the confirmed authored assignment.
The activity API returned Garmin series with an explicitly partial warm-up.
The post-merge check used normal read requests.

## Class A Post-Merge Record — PR #803 / issues #800 and #802 (2026-11-29)

[PR #803](https://github.com/rbctmz/ai_trainer/pull/803) merged as `dc545eb`
at 18:09:03 UTC. PR cycle time was 17m 22s. Calendar issue lead times were
1h 56m 19s for [#800](https://github.com/rbctmz/ai_trainer/issues/800) and
24m 47s for [#802](https://github.com/rbctmz/ai_trainer/issues/802). GitHub
closed both issues. The plan replacement remains tracked in
[#801](https://github.com/rbctmz/ai_trainer/issues/801).

Native review of `27ba3fc` completed with zero findings and zero open
threads. The owner accepted the head, and GitHub reported CLEAN before the
SHA-bound merge. Contributor-safe pytest, the web contract check, Playwright
and secret scan passed. [Final CI](https://github.com/rbctmz/ai_trainer/actions/runs/46291951759)

After the owner's installation reached `dc545eb`, its activity detail API
returned local intervals in 0.397 s with Garmin series marked pending. The
separate endpoint returned the series in 4.939 s with 23 of 24 planned
lengths matched. Before the change the detail API took 4.93–5.23 s across
two reads. The retained Coach draft was still at revision 0. The DeepSeek
Chat Completions and Responses regression tests used provider doubles. A
live retry on the saved source is pending.

## Class B Post-Merge Record — PR #805 / issue #804 (2026-11-29)

[PR #805](https://github.com/rbctmz/ai_trainer/pull/805) merged as `96c2d08`
at 18:43:52 UTC. PR cycle time was 18m 12s. Calendar lead time for
[#804](https://github.com/rbctmz/ai_trainer/issues/804) was 21m 09s.
GitHub closed the issue on merge.

One native review of `c6e8f65` reported zero findings and zero open threads.
The owner accepted the reviewed head. The readiness gate passed before
the SHA-bound merge. [Native review](https://github.com/rbctmz/ai_trainer/pull/805#issuecomment-7260652443)

The synthetic DeepSeek response reproduced a rejected parse at revision 0.
The regression checked that the log contains the field path and static
validation rule, with no source or untrusted values. The 64 focused tests,
Ruff and contract freshness passed. Contributor-safe pytest, web contract,
Playwright and secret scan passed on GitHub. [CI](https://github.com/rbctmz/ai_trainer/actions/runs/46295169301)

After a fast-forward to `96c2d08`, the local Coach page and draft endpoint
returned HTTP 200. The retained source was present at revision 0 and the
draft had no document. The owner-authorized DeepSeek retry before this PR
confirmed argument rejection. The post-merge verification used reads only.

## Class B Post-Merge Record — PR #807 / issue #806 (2026-11-29)

[PR #807](https://github.com/rbctmz/ai_trainer/pull/807) merged as `7344577`
at 19:29:30 UTC. PR cycle time was 37m 19s. Calendar lead time for
[#806](https://github.com/rbctmz/ai_trainer/issues/806) was 40m 12s.
GitHub closed the issue on merge.

One native review of `c8c55c5` found no issues and left no open threads.
The owner accepted that head. GitHub reported CLEAN before the SHA-bound
merge. [Native review](https://github.com/rbctmz/ai_trainer/pull/807#issuecomment-7261165528)

The app log identified an inconsistent swim environment and lane length.
Offline tests covered a missing pool length, an unexpected length for
open water, mixed validation errors, and a reply in the same chat that
saved a valid new draft revision. All 117 focused tests passed, as did
Ruff and contract freshness. GitHub CI and secret scan passed.
[CI](https://github.com/rbctmz/ai_trainer/actions/runs/46297655138)

The local Coach page and draft endpoint returned HTTP 200 after the update
to `7344577`. The retained source was still at revision 0. The post-merge
check used reads only. The live parse result on that source remains pending.

## Class B Post-Merge Record — PR #832 / issue #603 (2026-12-07)

[PR #832](https://github.com/rbctmz/ai_trainer/pull/832) merged as `f872dcb`
at 10:18:28 UTC. PR cycle time was 26m 56s. Calendar lead time for
[#603](https://github.com/rbctmz/ai_trainer/issues/603) was 80d 13h 15m 34s;
the issue was opened on 2026-09-17 and waited for scheduling, so the value is
calendar time, not active work. GitHub closed the issue on merge.

One native review of `43458290bf` found no issues and left no open threads.
Round 1 of the 2-round budget was used and no second pass was requested. The
owner accepted that head with `status: review accepted`, and GitHub reported
CLEAN before the SHA-bound merge.
[Native review](https://github.com/rbctmz/ai_trainer/pull/832#issuecomment-7273547119)

The change moved the remaining legacy display aggregations into the shared
layer (`sum_activity_sport_totals`, `daily_activity_totals`/`hrv_rmssd_trend`,
`sleep_averages`/`sleep_phase_averages`) and re-audited the Streamlit EOL
criteria. The re-audit corrected the earlier claim that criterion (b) was met:
two user-flow fixes to `ui/pages/dashboard.py` landed on 2026-09-20 (#598), so
the two clean release cycles now start no earlier than September 2026.

Behavior preservation was checked rather than assumed: 12 focused tests passed
(6 existing, 6 characterization), a randomized probe compared the previous and
new plan/fact index over 300 synthetic activity frames and found zero
differences, and Ruff passed. The full local smoke run reported 4879 passed,
10 skipped and 1 failed. The failure was environment-specific:
`test_acceptance_default_runs_in_owned_scope_and_cleans_it` launches the real
Streamlit because `ai_trainer_env/bin/python` takes precedence over the
`PYTHON_BIN` stub; this diff does not touch the launcher or that test. The
contributor-safe contour with that test deselected reported 4922 passed,
15 skipped and 194 deselected. GitHub CI, web contract, Playwright and secret
scan passed. [CI](https://github.com/rbctmz/ai_trainer/actions/runs/47794249558)

Escaped defects: none observed as of 2026-12-07; the observation remains open.
Non-blocking follow-up: [#831](https://github.com/rbctmz/ai_trainer/issues/831)
records the acceptance-launcher test hygiene found during this run. It is
independent of the merged diff and was not fixed here.

## Class C Post-Merge Records — PR #833 and PR #835 (2026-12-07)

Two docs-only PRs completed the Streamlit EOL bookkeeping after #832. Both were
Class C, both used one native review round, and neither changed code, schema, or
observable behavior.

[PR #833](https://github.com/rbctmz/ai_trainer/pull/833) merged as `78e65ab` at
10:45:58 UTC. PR cycle time was 26m 32s; issue lead time was not captured
because the metrics update was a direct follow-up to #832. One native review of
`1d4c73ece6` reported no findings and no open threads; the owner accepted that
head. CI passed on the current head (Contributor-safe 9m 19s, Web E2E 12m 52s,
web contract, secret scan, link).
[Native review](https://github.com/rbctmz/ai_trainer/pull/833#issuecomment-7273669467)

[PR #835](https://github.com/rbctmz/ai_trainer/pull/835) merged as `bdb2284` at
11:23:11 UTC. PR cycle time was 17m 31s; issue lead time was not captured. One
native review of `29752327c9` reported no findings and no open threads, and the
owner accepted that head. CI passed (Contributor-safe 10m 18s, Web E2E 12m 26s,
web contract, secret scan, link).
[Native review](https://github.com/rbctmz/ai_trainer/pull/835#issuecomment-7273791729)

**Observed:** the #835 readiness gate first refused the PR with `no linked
issue` even though the change was docs-only, so the owner created follow-up
issue #836 and linked it before acceptance.

**Inferred:** the gate treats every PR as needing a closing issue reference, not
only Class A/B work. The cheapest check is to look for a documented Class C
exemption in the gate policy; none was found in
`docs/loop_engineering_instruction.md` during this run.

**Verified by:** the gate comment changed from `no linked issue` to
`review result is not accepted` only after `Closes #836` was added to the PR
body; the PR then merged cleanly. This is a process observation, not a product
defect, and no gate change was proposed in this slice.

Escaped defects: none observed for either PR as of 2026-12-07; observations
remain open.

## Class A Post-Merge Record — PR #846 / issue #845 (2026-12-07)

[PR #846](https://github.com/rbctmz/ai_trainer/pull/846) merged as `814c759` at
20:53:08 UTC. PR cycle time was 6h 25m 24s. Calendar lead time for
[#845](https://github.com/rbctmz/ai_trainer/issues/845) was 6h 37m 41s. The
owner accepted the ADR and created the removal issue #847 before merge; #845
remains open by design and closes after the removal PR.

One working-session review round found three P2 and five P3 findings; the
author answered all eight in `f6c3b0d` and the reviewer verified the delta.
One native Codex review of `f20fcf2f27` reported no findings and no open
threads; the owner accepted that head.
[Native review](https://github.com/rbctmz/ai_trainer/pull/846#issuecomment-7488413587)

**Observed:** the first Contributor-safe run failed on
`tests/smoke/test_automatic_snapshots.py::test_two_callers_serialize_and_deduplicate`
while the PR changed six Markdown files only; the same test passed locally and
in the rerun. Final CI was green (Contributor-safe 8m 33s, Web E2E 12m 21s,
contract, secret scan, link).

**Inferred:** the failure is a timing-sensitive concurrency assertion, not a
product regression from this diff. **Verified by:** local focused pass plus a
green rerun on the unchanged head; the observation remains open for the test
owner rather than being claimed as fixed.

Owner wait between the clean native review and merge was 4h 34m (calendar time,
not active work). Escaped defects: none observed as of 2026-12-07; the
observation remains open. The removal work continues in
[#847](https://github.com/rbctmz/ai_trainer/issues/847).

## Class A Post-Merge Record — PR #850 / issue #847 (2026-12-09)

[PR #850](https://github.com/rbctmz/ai_trainer/pull/850) merged as `0a7d188`
at 10:04:16 UTC. PR cycle time was 1h 14m 31s. Calendar lead time for
[#847](https://github.com/rbctmz/ai_trainer/issues/847) was 1d 17h 47m 40s;
the issue was created on 2026-12-07. GitHub closed #847 and #845 on merge.

The change removed the Streamlit surface under ADR-0011: `app.py`, `ui/`,
`state/`, `run.sh`, `run_acceptance.sh`, the manual acceptance launcher,
Streamlit and Plotly runtime dependencies, and 17,892 deleted lines in total.
`run_web.sh` remains the supported entrypoint. #831 was closed as obsolete
because the launcher that carried its `PYTHON_BIN` precedence defect was
deleted.

One working-session review round found no code, contract, schema, or rollback
defects. It found two documentation defects: the ExecPlan and slice spec still
showed unchecked DoD and a pending review, and the PR body claimed review was
still ahead. Both were fixed in `18c5037`; the delta was Markdown only.

One native Codex review of `18e5bf5` reported no findings and no open threads.
A second native round on `18c5037` could not start because Codex reported a
usage limit; the merge owner applied `status: native review waived` for the
Markdown-only delta. Final CI on `18c5037` was green: Contributor-safe 4805
passed in 12m 56s, Playwright 170 passed in 9m 36s, Docker API image 1m 50s,
web contract, secret scan, and link.
[Native review](https://github.com/rbctmz/ai_trainer/pull/850#issuecomment-7546859178)

**Observed:** the readiness workflow run triggered by the waiver label ended
with `startup_failure`; a manual `workflow_dispatch` recomputed the gate and
reported `Ready to merge` on `18c5037`.

**Inferred:** the failure was a workflow-start problem rather than a gate
decision; the manual dispatch used the same trusted implementation and
accepted the owner waiver. **Verified by:** the dispatch run completed
successfully and the gate comment changed to `Ready to merge`; no second
same-head waiver event was needed. This remains a process observation for the
workflow owner.

Verification before merge: clean Python install without Streamlit and Plotly,
Docker Compose preserved SQLite across API recreation, CLI backup/restore
passed an integrity check, and a test `git revert -m 1` returned the tree to
the parent SHA. Escaped defects: none observed as of 2026-12-09; the
observation remains open.

## Class A Post-Merge Record — PR #853 / issue #792 (2026-12-10)

[PR #853](https://github.com/rbctmz/ai_trainer/pull/853) merged as `023c571`
at 20:16:36 UTC after 3h 38m 28s of calendar PR cycle time. The slice added
incremental sync on Today so the athlete can see a newly matched workout and
save its assessment in the same card. The browser test used synthetic sync
responses and the real Today, projection and feedback APIs with an isolated
SQLite database. [Issue #792](https://github.com/rbctmz/ai_trainer/issues/792)
remained open after merge.

The first [native review](https://github.com/rbctmz/ai_trainer/pull/853#issuecomment-7593684005)
covered the full diff on `17e17ac`. The [second review](https://github.com/rbctmz/ai_trainer/pull/853#issuecomment-7594001689)
covered only the sync-control delta on `7d208dd`. Both finished without
findings. The merge gate recorded two of two rounds, one on the final head,
zero open threads and accepted review. The merge was pinned to `7d208dd`.

Two pre-merge CI runs failed. [The first](https://github.com/rbctmz/ai_trainer/actions/runs/48595206164)
reported Ruff 0.17.7 F402 in code inherited from `main`. Running the exact
Ruff version against the base reproduced it. In `17e17ac`, the local variable
was renamed and 25 isolated sync tests passed. [The second run](https://github.com/rbctmz/ai_trainer/actions/runs/48598522438)
failed the existing static check for the incremental and full-reload request
expressions. `7d208dd` restored those expressions while preserving the
recommended source on Today. The unchanged check passed locally and in
[final CI](https://github.com/rbctmz/ai_trainer/actions/runs/48600850786).

Final CI passed contributor-safe pytest, Playwright, the web contract and the
Docker API image. Secret scanning and PR linkage were also green. The full
local contributor-safe run had 4,810 passed and 16 skipped. The final gate
reported Ready to merge on the reviewed head. Earlier readiness startup
failures were observed before acceptance was reflected by the workflow.
No live-provider run was recorded. Escaped defects remain unmeasured.

## Class B Post-Merge Record — PR #865 / issue #739 (2026-12-11)

[PR #865](https://github.com/rbctmz/ai_trainer/pull/865) merged as `09de17b` at
16:34:59 UTC. PR cycle time was 1h 33m 26s. Calendar lead time for
[#739](https://github.com/rbctmz/ai_trainer/issues/739) was 45d 8h 48m 7s; the
issue was opened on 2026-10-27 and waited for scheduling. GitHub closed the
issue on merge.

The change is test-harness only: E2E failure diagnostics now preserve the
failing request method, URL, and status (responses >= 500) plus console
locations, API/Next logs, and the scenario error before the temporary scope is
cleaned; the fixture variable shadowing pytest's `request` fixture was renamed.
The flake itself was not reproduced locally: the previously failing case passed
three consecutive runs and the full recovery module passed 12 tests. The next
occurrence, if any, will leave `http-errors.txt` and server logs in the
`e2e-failure` CI artifact instead of only a console line.

One native Codex review of `ae583ba` reported no findings and no open threads;
the owner accepted that head.
[Native review](https://github.com/rbctmz/ai_trainer/pull/865#issuecomment-7626785754)

**Observed:** Codex review requests returned usage-limit messages during the
working day; the owner directed waiting for the reset at 19:11 MSK instead of
applying a waiver. The request at 19:11 MSK produced the clean round above.
Owner wait between the clean review and merge was 22m (calendar time).

**Inferred:** with the preserved URL/status and server logs, any recurrence is
diagnosable to a specific endpoint without reproducing it on demand. **Verified
by:** a forced-failure smoke regression (`test_e2e_failure_diagnostics.py`)
proves artifacts survive both a scenario failure and a screenshot failure;
full CI on the final head was green (Contributor-safe, Web E2E, Docker API,
contract, secret scan, link).

Escaped defects: none observed as of 2026-12-11; the observation remains open.

## Class A post-merge record for PR #869 and issue #792 (2026-12-12 MSK)

[PR #869](https://github.com/rbctmz/ai_trainer/pull/869) merged as `33c8645`
at 2026-12-11 22:09:19 UTC. The PR cycle took 16m 10s. Calendar time from
opening [#792](https://github.com/rbctmz/ai_trainer/issues/792) to this partial
delivery was 13d 11h 23m 4s. The issue remains open for owner acceptance.

[One independent review](https://github.com/rbctmz/ai_trainer/pull/869#issuecomment-7636430067)
covered `48c1a89` with zero findings and zero open threads. No review-driven
changes or follow-up P2s. The [PR CI run](https://github.com/rbctmz/ai_trainer/actions/runs/48883657023)
passed without a rerun. Local checks passed 4,844 tests with 16 skips and
60 targeted browser cases. Active work and agent wait time were not captured.

**Observed** — two browser scenarios received 404 after local midnight when
saving feedback. **Inferred** — the server compared the athlete's date with
the UTC date. **Verified by** — a fixed-clock test replicated the refusal.
The corrected flow still rejects feedback before the actual end and accepts
both submission and correction afterwards.

**Observed** — [label-triggered readiness](https://github.com/rbctmz/ai_trainer/actions/runs/48885970676)
ended with `startup_failure`. **Inferred** — readiness had not been recomputed.
**Verified by** — the [targeted dispatch](https://github.com/rbctmz/ai_trainer/actions/runs/48886121161)
reported ready on the reviewed head. The running local application served
the new contract and passed both browser widths using intercepted test data.
The [post-merge CI run](https://github.com/rbctmz/ai_trainer/actions/runs/48886236076)
passed 4,839 Python tests with 21 skips and all 183 Playwright cases.
Escaped defects remain under observation.

## Class B Post-Merge Record — PR #879 / issue #875 (2026-12-12)

[PR #879](https://github.com/rbctmz/ai_trainer/pull/879) merged as `cd6f1b7` at
21:17:08 UTC. PR cycle time was 1h 01m 11s. Calendar lead time for
[#875](https://github.com/rbctmz/ai_trainer/issues/875) was 9h 58m 34s. GitHub
closed the issue manually after merge because the PR body used `Refs`.

The change moved backup diagnostics off every page (variant A of #873): the
layout renders one compact warning/status line naming every cause, while full
local/cloud cards and the single bounded retry live in `/settings#backups`
behind one shared status provider (one SWR subscription set, one
`backup-status-changed` listener, one retry owner).

One native Codex review of `b20f5a7` found one P2: the new Settings copy
claimed retry only verifies an existing copy, but tracing
`/api/backup/check` → `SnapshotRuntime.check('manual_retry')` →
`automatic_snapshots._run` showed it copies the current database, publishes a
new snapshot when the generation differs, and runs retention cleanup. Fixed
in `d2f2e83` by describing the actual behavior; a verification round on
`d2f2e83` was clean.
[Native review](https://github.com/rbctmz/ai_trainer/pull/879#issuecomment-7659478544)

**Observed:** the first Web E2E attempt failed on
`test_source_capture_and_reload_precede_any_ai_work` with `KeyError:
'source_text'` and no HTTP errors in the preserved diagnostics — the same
timing flake seen on docs-only PR #868. A rerun on the unchanged head passed.
The flake is tracked separately in [#880](https://github.com/rbctmz/ai_trainer/issues/880).

**Inferred:** the failure is a test-side race (capture event not yet delivered
when asserted), not a product regression from this diff. **Verified by:** the
green rerun on the same SHA and diagnostics showing all API responses 200.
Final CI was green (Contributor-safe, Web E2E, Docker API, contract, secret
scan, link).

Escaped defects: none observed as of 2026-12-12; the observation remains open.

## Class B Post-Merge Record — PR #878 / issue #876 (2026-12-12)

[PR #878](https://github.com/rbctmz/ai_trainer/pull/878) merged as `896a684` at
21:52:03 UTC. PR cycle time was 1h 36m 13s. Calendar lead time for
[#876](https://github.com/rbctmz/ai_trainer/issues/876) was 10h 33m 28s.
GitHub closed the issue manually after merge because the PR body used `Refs`.

Implementation ran in a separate worktree via a delegated agent while #879 was
built in the main checkout. The change moves data coverage to
`/settings#coverage` (variant A: link from «Обзор» only, no summary and no
coverage request on the dashboard) and was rebased onto #879 with the single
`settings/page.tsx` conflict resolved by composing all three sections.

Three native Codex rounds were used: clean on `3eca8ab`, clean on the rebased
`47b8853`, and clean on `6e9d8a9` after the test fix below; the merged used the
documented review-budget exception (3/2) with owner acceptance.
[Native review](https://github.com/rbctmz/ai_trainer/pull/878#issuecomment-7660373560)

**Observed:** the first Contributor-safe run on the rebased head failed
`test_dashboard_summary_contract_with_data` with `assert 'Вс' == 'Сб'`: the
server (athlete timezone Europe/Moscow) already reported Sunday while the UTC
runner still expected Saturday from naive `datetime.now()`. The reproduction
window is 21:00–00:00 UTC.

**Inferred:** a runner-timezone assumption in the test, pre-existing and
unrelated to the coverage move. **Verified by:** the test now computes the
expected weekday in `Settings.ATHLETE_TIMEZONE` and passed locally inside the
window (21:34 UTC = 00:34 MSK) and in final CI (Contributor-safe, Web E2E,
Docker API, contract, secret scan, link).

Escaped defects: none observed as of 2026-12-12; the observation remains open.
The parent #873 remains open for the integrative acceptance pass.

## Class A Post-Merge Record — PR #889 / issue #887 (2026-12-16)

[PR #889](https://github.com/rbctmz/ai_trainer/pull/889) merged as `9e80450` at
20:00:04 UTC. PR cycle time was 75h 21m 32s. The parent issue remains open
for planning, the API and settings. Issue lead time is still open. Active work
and agent wait times were not captured.

The working-session review found one P1 (the Garmin pipeline lost evidence of
a genuine midnight start) and two blocking P2s (incorrect FTP verification
and missing drift warnings for environment and built-in sources).
`0c76ae6` fixed the import path and drift. Scoped checks of persisted pairs
required `d0eb0c2` and `37a2ec5` for pre-existing rows and integer activity
IDs. Six upgrade cases passed on the final revision. No P0 or outstanding P2
was recorded. Both native reviews were clean, on
[`0c76ae6`](https://github.com/rbctmz/ai_trainer/pull/889#issuecomment-7680202000)
and [`37a2ec5`](https://github.com/rbctmz/ai_trainer/pull/889#issuecomment-7783864885).

**Observed** — two planning tests failed on `d0eb0c2` and on its CI rerun.
**Inferred** — the failures depended on the host and athlete calendar dates.
**Verified by** — reproduced on the base in UTC, then passed in UTC after
integrating #895 and #897. [Final CI](https://github.com/rbctmz/ai_trainer/actions/runs/49887661352)
passed on its first attempt with 4941 contributor-safe tests and 195 web E2E
tests. The label-triggered readiness job had a startup failure. The
[manual readiness refresh](https://github.com/rbctmz/ai_trainer/actions/runs/49891227629)
confirmed two native rounds and zero open threads before merge.
No escaped defect was observed at merge. Observation remains open.

## Class A Post-Merge Record — PR #903 / issue #887 (2026-12-16)

[PR #903](https://github.com/rbctmz/ai_trainer/pull/903) merged as `dc8165e` at
20:47:47 UTC. PR cycle time was 40m 56s. Issue lead time remains open.
Active work and agent wait times were not captured.

Seven independent scenarios failed before the change and passed afterwards.
The focused suite passed 596 tests. [PR CI](https://github.com/rbctmz/ai_trainer/actions/runs/49892808475)
passed on the first attempt with 4949 contributor-safe tests and 195 web E2E
tests. [One native review](https://github.com/rbctmz/ai_trainer/pull/903#issuecomment-7784612102)
on `79b777f` reported no findings. No P0, P1 or blocking P2 remained.
After a readiness workflow startup failure, the
[manual refresh](https://github.com/rbctmz/ai_trainer/actions/runs/49901085311)
confirmed readiness before merge.

**Observed** — the [post-merge Docker job](https://github.com/rbctmz/ai_trainer/actions/runs/49901179445/job/153788310506)
received HTTP 429 from Docker Hub during token acquisition. The other jobs passed.
**Inferred** — the rate limit interrupted the build before the SQLite check.
**Verified by** — rerunning only the [Docker job](https://github.com/rbctmz/ai_trainer/actions/runs/49901179445/job/154094877422)
on the same commit passed. No escaped product defect was observed through
this check on 2026-12-17. Observation remains open.

## Class A Post-Merge Record — PR #904 / issue #887 (2026-12-17)

[PR #904](https://github.com/rbctmz/ai_trainer/pull/904) merged as `444ddc2` at
09:17:39 UTC after 2h 52m 36s. Issue lead time remains open.
Active work and agent wait times were not captured.

Five contract cases and four independent HTTP checks failed before M4 and
passed afterwards. The focused suite passed 377 tests.
[PR CI](https://github.com/rbctmz/ai_trainer/actions/runs/49991776513) and
[main CI](https://github.com/rbctmz/ai_trainer/actions/runs/50018896974)
passed on their first attempts with 4956 contributor-safe and 195 web E2E tests.
[One native review](https://github.com/rbctmz/ai_trainer/pull/904#issuecomment-7797536651)
on `e347ccc` reported no findings. After a readiness workflow startup failure,
the [manual refresh](https://github.com/rbctmz/ai_trainer/actions/runs/50018808243)
confirmed readiness. No P0, P1 or blocking P2 remained. No escaped defect was
observed through the post-merge check. Observation remains open.

## Class A Post-Merge Record — PR #905 / issue #887 (2026-12-17)

[PR #905](https://github.com/rbctmz/ai_trainer/pull/905) merged as `0d29a8f` at
09:48:12 UTC after 2h 37m 16s. Issue lead time remains open.
Active work and agent wait times were not captured.

**Observed** — pre-PR checks on `7fa3751` exposed mixed responses under concurrent
writes and persisted changes after an audit failure.
**Inferred** — the update, audit and response needed one transaction.
**Verified by** — three regressions passed on `e739d51`. The focused suite passed
485 tests plus 14 independent HTTP scenarios and two backup checks.

[Initial CI](https://github.com/rbctmz/ai_trainer/actions/runs/49998384525) passed
before and after retargeting the stacked PR. Integrating #904 into the branch
preserved the git tree. [Final CI](https://github.com/rbctmz/ai_trainer/actions/runs/50021585379)
and [main CI](https://github.com/rbctmz/ai_trainer/actions/runs/50024365412)
passed with 4983 contributor-safe and 195 web E2E tests. Native review on
[`c1cd95a`](https://github.com/rbctmz/ai_trainer/pull/905#issuecomment-7798518105)
and scoped review on [`fc7e191`](https://github.com/rbctmz/ai_trainer/pull/905#issuecomment-7801916720)
reported no findings. After the readiness automation failed to start, the
[manual refresh](https://github.com/rbctmz/ai_trainer/actions/runs/50024229720)
confirmed readiness. No P0, P1 or blocking P2 remained. No escaped defect was
observed through the post-merge check. Observation remains open.

## Class A Post-Merge Record — PR #914 / issue #899 (2026-12-18)

[PR #914](https://github.com/rbctmz/ai_trainer/pull/914) merged as `cf254f6`
at 13:03:54 UTC after 1h 31m 59s. [Issue #899](https://github.com/rbctmz/ai_trainer/issues/899)
closed at 13:03:55 UTC after 3d 18h 17m 35s. Active work and agent wait times
were not captured.

**Observed** — the implementation existed only in an unpushed local Codex
branch. The published PR integrated that branch and its pending contract/test
changes, merged `main` at `5f72a62`, and regenerated
`tests/contracts/ts_contract.json` after a merge conflict.

Local targeted checks passed: 142 swim/lifecycle smoke tests, 118 contract
tests, 21 swim/Coach/reparse E2E tests, plus Ruff, web lint, web build,
`contract:extract -- --check` and `contract:inventory`. The full local
contributor-safe suite was stopped before completion; CI supplied the full
result. [PR CI](https://github.com/rbctmz/ai_trainer/actions/runs/50286417300)
and [main CI](https://github.com/rbctmz/ai_trainer/actions/runs/50301024751)
each passed on attempt 1 with 5021 passed, 21 skipped and 243 deselected in
the contributor-safe job, and 219 Playwright tests. The merge tree equals the
reviewed head `6bbd8c2`.

One [native Codex review round](https://github.com/rbctmz/ai_trainer/pull/914#issuecomment-7839696550)
on `6bbd8c2` reported no findings and left zero open threads (budget 1/2).
The automatic readiness trigger failed to start after owner acceptance; the
[manual readiness recompute](https://github.com/rbctmz/ai_trainer/actions/runs/50300932078)
confirmed `status: review accepted` and added `status: ready to merge` before
the merge. No P0, P1, blocking P2 or follow-up P2 remained. No test-job
reruns or flakes occurred. No escaped defect was observed through the
post-merge check. Observation remains open.

## Class A Post-Merge Record — PR #955 / issue #953 (2026-12-31)

[PR #955](https://github.com/rbctmz/ai_trainer/pull/955) merged at 13:24:54 UTC as
[`ab608bc`](https://github.com/rbctmz/ai_trainer/commit/ab608bca9ead374ed4af17d9b3a7d85a149a5867),
1h 16m 20s after opening. [Issue #953](https://github.com/rbctmz/ai_trainer/issues/953)
closed one second later, 19h 56m 47s after creation. Active work and agent wait
times were not captured separately. The merge tree matches the reviewed head
`075cf73`.

The local baseline had 374 passing checks. After implementation, 474 focused
checks, 5,446 contributor-safe tests and 109 settings and backup browser tests
passed. Integration caught stale previews after a reset and a profile conflict.
Both were fixed in `02b2de1`. The [PR run](https://github.com/rbctmz/ai_trainer/actions/runs/52961877948)
passed on the first attempt with 5,441 contributor-safe and 281 browser tests.
[One native review round](https://github.com/rbctmz/ai_trainer/pull/955#issuecomment-8253949739)
reported no findings, no open threads and no changes requested. No P0, P1 or
blocking P2 remained before merge. The [automatic readiness run](https://github.com/rbctmz/ai_trainer/actions/runs/52972365574)
failed to start. A [scoped manual run](https://github.com/rbctmz/ai_trainer/actions/runs/52972569321)
confirmed the linked issue, accepted review and green checks before merge.

**Observed** — the [first main run](https://github.com/rbctmz/ai_trainer/actions/runs/52972647562/job/164012138097)
passed 5,441 contributor-safe tests and 280 of 281 browser tests. The running
LTHR case timed out waiting for a response. The test API log contained no
matching POST. **Inferred** — a delayed focus transfer could consume Enter.
**Verified by** — on the merged tree, local Chromium delivered Enter to the
preview container in two of 24 trials. The control delivered Enter to the
button and sent one request. The original CI run did not record focus events.
Track one escaped keyboard defect in [#956](https://github.com/rbctmz/ai_trainer/issues/956).
The single [rerun of the failed job](https://github.com/rbctmz/ai_trainer/actions/runs/52972647562/job/165126611549)
passed all 281 browser tests on the same commit on 2027-01-02. This made the
main check green but did not change the behavior on that commit. Observation
remains open.
