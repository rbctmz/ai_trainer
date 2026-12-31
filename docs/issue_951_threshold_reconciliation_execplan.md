# #951 — согласовать пороги атлета без потери происхождения данных

This ExecPlan is a living document. Maintain it according to `.agent/PLANS.md`. The separate review document is `docs/issue_951_threshold_reconciliation_slice_spec.md`.

## Purpose / Big Picture

An athlete should be able to see why Garmin Connect, Intervals.icu, Blocks and AI Trainer show different threshold numbers, whether they name the same measurement, and which threshold the app actually uses for a new prescription or a load calculation. FTP is a cycling functional threshold power in watts; LTHR is a sport-specific threshold heart rate in beats/minute; CSS is a swimming critical speed expressed here as seconds per 100 metres. No missing or merely suggested number may be treated as a measured result. The first implementation slice fixes the proven sport identity error in the existing Intervals FTP import; comparison of multiple profiles is a distinct, read-only follow-up slice. Any new threshold adoption or provider write requires a separate owner decision.

## Progress

- [x] (2026-12-30 10:25Z) Read repository workflow, AGENTS.md, ASR catalog/architecture, related issues, current main and current threshold code. The same main SHA was checked twice: `1663e4229c2a605570a1542c885fb6b8444cb437`, merge of #950 (#887 M7).
- [x] (2026-12-30 10:25Z) Read-only comparison of current athlete profiles and private 90-calendar-day summary; sampled laps in suspicious activities. No personal data in this repository. Summary and laps alone cannot prove physiological HRmax/LTHR; detailed sample/source evidence is incomplete.
- [x] (2026-12-30 10:25Z) Two isolated AST characterization probes of unmodified pinned source: four assertions each. Reproduced a wrong-sport FTP import and verified existing manual/scoped LTHR resolution. No production imports, DB access, provider writes, or code edits in probes.
- [x] (2026-12-30 10:25Z) Proposed M0 spec and bounded first implementation slice, with evidence and tests.
- [x] (2026-12-30 17:28Z) Owner approved the M0 review gate and bounded M1 after blockers are resolved.
- [x] (2026-12-30 17:32Z) Independent Codex review of ffe0b470: two P2 specification gaps, no P1. This revision addresses both; scoped delta verification pending.
- [ ] M1: implement exact cycling identity and explicit ambiguity handling, RED then GREEN; preserve the existing valid typed profile and legacy behavior as specified. Run focused/broad tests, review, report.
- [ ] M2: after separately approved scope, add read-only normalized comparison/provenance model and synthetic boundary calculations; API/UI are separate contract/design handoffs.
- [ ] Separately review measurement/threshold choices with owner; no automatic adoption or live changes.

## Surprises & Discoveries

**Observed:** At pinned main, `services/intervals_icu.py:708-714` picks the first `eFTPSupported` entry. `normalize_athlete_profile` reads its FTP at line 859. The same normalizer already handles sport-scoped LTHR signals and exact Run/Swim pace settings (lines 760–875). A modern profile can have both Ride and Run entries marked eFTP-supported.

**Inferred:** Order of sports can cause running power to enter the bike FTP slot; a duplicate or missing Ride entry can be misinterpreted. A permutation of otherwise identical typed settings could disprove this.

**Verified by:** executed the exact source functions extracted using Python AST from `git show 1663e4229:services/intervals_icu.py`, together with the actual `models/sport_lthr.py` and constants, using synthetic input only. Output:

    Ride=200 W, Run=300 W, both eFTPSupported=true
    [Ride,Run,Swim] -> ftp 200; legacy lthr None
    [Run,Ride,Swim] -> ftp 300; legacy lthr None
    [Run,Swim]      -> ftp 300; bike LTHR missing
    duplicate Ride -> ftp first Ride; bike LTHR ambiguous
    four characterization assertions passed

This independently reproduces a wrong-sport FTP value at the normalization boundary, not a confirmed wrong value in the athlete's active plan or stored history. It is not a GREEN repair test. Do not auto-repair old imported profile snapshots.

**Observed:** `data/data_processor.py::resolve_threshold_contexts` (59–127), `data/threshold_override_store.py`, and `api/thresholds.py::read_thresholds` already implement manual FTP and sport LTHR with context-specific fallbacks and an append-only event journal. `api/routers/athlete_profile.py` returns both raw and effective fields. `models/threshold_drift.py` compares current effective FTP to latest recent activity FTP used for TSS; it is not a multi-provider comparison.

**Inferred:** A new competing threshold store would duplicate the accepted journal and resolution path. Existing resolver may satisfy the manual portion; check sport-specific synthetic scenarios.

**Verified by:** exact AST-extracted resolver with fake Settings, no real DB: bike profile FTP 200 -> planning/TSS 200; bike LTHR 155 -> planning 155; run manual 168 vs profile 170 -> both contexts 168; missing swim LTHR -> existing TSS fallback 150/env and planning None. Four characterization assertions passed. No full API/sync/pytest check yet.

**Observed:** local worktree is dirty with unrelated work. Pinned revision and working tree are distinct. Never modify or reset that checkout to implement this issue.

## Decision Log

- Decision: first deliverable is a reviewed docs-only M0; M1 scoped to deterministic identity for new imports, without new fields or migration. Rationale: correctness of bike FTP is a prerequisite for useful reconciliation, and #735/#887 already supply a threshold infrastructure. Date/Author: 2026-12-30 / Spec / Architecture Owner (Dot working draft); owner approved 2026-12-30; scoped delta review pending.
- Decision: comparison must distinguish provider observation, configured value, report estimate, manual choice and effective value for a named consumer. Never average conflicting values, derive max HR from a transient peak, or label capture/import time as measurement time. Rationale: different observations and time windows are not interchangeable. Date/Author: 2026-12-30 / draft.
- Decision: default future comparison is read-only and local. No new persistence, providers, secret access, polling, UI layout or write integrations in M1. M2 comparison input can be explicit sanitized snapshots/fixtures; decide durable capture and UI contracts separately. Rationale: no proof yet that supported APIs expose all values, and provider writes require owner approval. Date/Author: 2026-12-30 / draft.

## Outcomes & Retrospective

M0 audit and reproducible evidence complete; owner approved review then M1. Independent Codex round 1 identified two P2 specification gaps, addressed here; scoped delta verification pending. No product code, full test run, activation or real data change yet. One previously unconfirmed identity error has been reproduced; direct comparison remains to be built. Private 90-day analysis is preliminary, not passed physiological validation; exact sensor artifacts beyond the known event need stream evidence and user/coach review.

## Context and Orientation

Read `AGENTS.md`, `docs/AI_Feature_Development_Workflow.md`, ASR/ADR catalog and the #735 and #887 specs before edits. In `services/intervals_icu.py`, `_cycling_sport_settings` supplies cycling FTP to `normalize_athlete_profile`; Run and Swim pace conversion already returns seconds per km/100m. LTHR slots have status and sport identity. `data/athlete_profile_store.py` stores imported snapshots; `data/threshold_override_store.py` persists explicit manual FTP and LTHR events, not provider evidence. `data/data_processor.py::resolve_threshold_contexts`, `api/thresholds.py` and `api/routers/athlete_profile.py` expose effective values. Planning consumes the zone snapshot in `api/planning_service.py`. Do not replace these with a new source of truth. The existing FTP drift warning is a separate recent-history diagnostic. Related issues #901, #902, #670, #703 remain distinct.

## Plan of Work

M0: review the draft, confirm scope and approval. The first slice fixes the observed import identity bug. In a separate worktree from a fresh verified main, add tests before changing `services/intervals_icu.py`. Apply the explicit import identity and numeric contract in the slice spec (review round 1). In particular, preserve the shared Ride/VirtualRide case, choose exact Ride over separate VirtualRide, and reject duplicate/cross-discipline groups, malformed values and conflicting legacy evidence. Preserve existing LTHR legacy/scoped semantics and pace conversions. No backfill or change to effector rules; the existing resolution may use its declared fallback after a missing import.

M1: use `tests/smoke/test_athlete_profile.py` and `tests/smoke/test_sport_lthr_import.py` for direct RED tests and compatibility. Exercise normalized inputs through mock sync into isolated DB with a manual override; validate behavior of downstream context and frozen history, using `tests/smoke/test_threshold_manual_consumers.py` and `tests/smoke/test_threshold_planning.py` as applicable. Report if the safe fallback path needs a broader design; do not extend silently. Publish an isolated branch, PR and test evidence without merge; exact code owner is Domain/API Implementer after handoff. No work on the personal checkout.

M2: separately agree comparator contract with owner. Canonical row identity is sport, metric, provider, record kind (configured/report/effective), units, value or missing reason, evidence status, observation/import time, measurement date when supplied, method when supplied, and consumer for effective values. Use explicit capture input and existing AI Trainer resolution, never a new competing table. Compare numeric bounds using actual units and stated zone basis, preserve provider order/rounding/boundary uncertainty. Flag inconsistent/ambiguous/stale candidates rather than treating them as replacement evidence. Aggregate activity rows may shortlist suspicious records; stream evidence may support artifact candidates, never a medical diagnosis or automatic deletion. Data-gap is a valid outcome. Plan actual UI/API contracts and any provider integration in a later scope.

## Concrete Steps

Run only in an isolated worktree based on HEAD separately verified against the PR base. Follow the dependency lock and contributor-safe test setup in AGENTS.md. Initial tests for new import cases:

    ./ai_trainer_env/bin/python scripts/run_isolated_tests.py -q -m "not live and not debug and not e2e" tests/smoke/test_athlete_profile.py tests/smoke/test_sport_lthr_import.py tests/smoke/test_threshold_manual_consumers.py tests/smoke/test_threshold_planning.py
    ./ai_trainer_env/bin/python -m ruff check .
    ./ai_trainer_env/bin/python scripts/run_isolated_tests.py -m "not live and not debug and not e2e" tests/

Run the newly added tests on base to obtain genuine RED, then run all above on candidate; exact counts to be recorded, not claimed in advance. No dependency change, live test, personal DB or provider traffic; Python AST characterization is already executed, not a substitute for the actual suite. If API or TS changes later, run contract extraction/freshness checks plus web lint/build per AGENTS. No web changes in M1.

## Validation and Acceptance

The first-cycle acceptance is exact equality on reordered synthetic inputs: Ride 200 and Run 300 -> bike FTP 200 in either order. Run-only or ambiguous Ride -> missing, not 300 or first match. Single valid legacy untyped control remains recognized; shared Ride/VirtualRide, separate groups, typed/untyped competition, invalid types/values and ambiguity follow the explicit slice spec. Test inclusive 1 and 1000 W and fractional FTP, with invalid inputs producing None without exceptions. LTHR by sport and pace/CSS remain byte-equivalent on existing valid controls. Manual FTP still wins when selected; no historical snapshot or recorded TSS/plan changes. Show a mock sync/readback and focused plus complete contributor-safe checks before handoff. The M2 comparison must expose aligned and different bounds, missing vs suggested values, date/measurement distinct from fetch time, and explicit data gap if detailed HR evidence is absent.

## Idempotence and Recovery

M1 changes only the normalization of future imports; no migration/new journal/reset. An existing raw snapshot is not rewritten. If a candidate cannot be validated, stop that branch before a live sync. Revert the candidate commit/abandon draft before merge; no personal database rollback is needed because none was touched. Owner controls any later deployment or repair. No mutable checkout shared with other active tasks.

## Artifacts and Notes

Source links are pinned to 1663e4229c2a605570a1542c885fb6b8444cb437. The reproduction above and second context probe are read-only characterization receipts. Personal profile numbers, source IDs, screenshots, FIT files and raw activity records are deliberately not committed to this public repository. Private activity audit covered 90 calendar days of summary data and selected laps; it is not a validated threshold calculation. See the separate slice spec for the evidence/RED matrix.

## Interfaces and Dependencies

M1 retains normalize_athlete_profile(raw: Mapping[str, Any]) -> Dict[str, Any], FTP in watts or None, existing LTHR and pace keys. No new library. Existing manual journal and API remain unchanged. M2 DTO and UI layout are not approved public contracts; the proposed row identity and semantics above are input to that separate contract review.

Revision note, 2026-12-30: M0 draft from verified main after #950; identified order-dependent cycling FTP import and separated the narrow repair from future multi-provider comparison.


Revision note, 2026-12-30 17:35Z: Owner approval recorded; Codex review round 1 P2s addressed by explicit shared/distinct cycling identity and FTP validation contract in slice spec. No product implementation or final checker confirmation yet.
