# Slice spec and review — #951 M0 / proposed M1

- Issue: [#951](https://github.com/rbctmz/ai_trainer/issues/951); linked ExecPlan: `docs/issue_951_threshold_reconciliation_execplan.md`.
- Author: Spec / Architecture Owner (Dot draft); checker: Codex round 1 completed; delta verification pending; merge owner: repository owner.
- Date: 2026-12-30.
- Candidate base: `1663e4229c2a605570a1542c885fb6b8444cb437`. M0 draft docs only; future implementation head not yet available.

## Change Class

- Class A — Full for eventual M1 because the input identity influences imported persisted FTP, consumer provenance and future plans. M0 document-only PR, not approval of implementation.
- Checked triggers: persisted import/provenance yes, security/live writes no, public schema unchanged, new dependencies no.
- Review budget: 1/2. Mode manual; further review scoped to changed decisions. Review acceptance head: NOT YET. Exception: N/A.

## Scope

M0 reports read-only comparison and relevant existing architecture. M1 proposed: correct cycling identity in `services/intervals_icu.py::_cycling_sport_settings` and test the public normalizer/sync; affected tests in `tests/smoke/test_athlete_profile.py`, `test_sport_lthr_import.py` and existing manual/plan consumer suites. Preserve single legacy untyped eFTP-capable profile when no typed conflict, explicit Ride preferred, reject mixed/duplicate Ride evidence and run-only input. Do not change unrelated LTHR, pacing or TSS policy.

### M1 import identity and numeric validity (review round 1)

- A typed entry is a mapping with a non-empty list of string `types`. Count all list entries containing the exact case-sensitive label `Ride`, regardless of eFTPSupported or FTP value. Exactly one such entry is required; two or more are ambiguous even if values are equal or one is empty/disabled. The unique entry is accepted only when every type is a recognized cycling label: Ride, VirtualRide, MountainBike, MountainBikeRide, Gravel, GravelRide, Track, Cyclocross, EBikeRide, EMountainBikeRide. A malformed member, unknown/non-cycling label (including Run, Swim, Other) in the selected Ride group yields missing. Repeated aliases inside the same group do not create a second entry. The eFTPSupported flag is not an identity test for typed input; a valid configured FTP on exact Ride is usable even if the capability flag is false or absent.
- A shared Ride + VirtualRide group (including the existing realistic fixture) yields its single FTP. When Ride and VirtualRide have separate entries, the unique valid Ride value is the general bike FTP, regardless of record order; never substitute VirtualRide when Ride is missing/invalid and never infer indoor FTP. VirtualRide-only, Run-only, Other-only and other typed non-Ride layouts yield missing. A unique typed Ride beats an untyped entry; an ambiguous/invalid typed Ride must not fall through. Malformed unrelated rows do not override a valid typed Ride.
- Legacy fallback is allowed only if no mapping contains a nonempty or malformed `types` field (absent, null or [] are legacy-untyped); exactly one mapping has `eFTPSupported is True`. Two capability candidates, any explicit typed non-Ride group, or malformed identity block the fallback. No first-match behavior.
- FTP import is a JSON int or float (excluding bool), finite, in inclusive range 1–1000 W; preserve fractional values as float (unlike the integer-only manual-entry journal). This is an explicit new import safety bound aligned with the existing manual range; not a claim about a provider-enforced range. Reject numeric strings, null, NaN, infinities, zero, negatives, sub-1, above-1000, huge integers and non-numeric objects; return None without exceptions, rounding, coercion or fallback to another candidate. Validate range before float conversion so huge integers cannot overflow. Only FTP gets this validator, not weight, LTHR or pace. No historical import repair. Future M2 read-only comparator and provenance presentation needs separate scope review; no UI styling decision here.

## Non-goals

No user profile mutation, live sync, automatic adoption or threshold test scheduling; no historical corrections, DB migration, changes to TSS/CTL/ATL/TSB, provider write support, new threshold storage, external API credentials, medical status or individual exercise prescriptions. Manual override already implemented by #887 M7, not rewritten. #901 history, #902 extended metrics, #670 test protocols, #703 power zones remain related separate tasks.

## Definition of Done

- [ ] M0 checker disposition and owner approval; current evidence and remaining limits understood.
- [ ] M1 correct cycling FTP independent of sport order; missing/ambiguous safe result, legacy compatibility, mock sync proof, existing resolver behavior.
- [ ] Focused RED/GREEN and contributor-safe suite, lint, CI and review evidence; owner separately controls merge and local activation. No personal settings or data involved in tests.

## Public Contracts

| Contract | Effect | Proof |
|---|---|---|
| normalize_athlete_profile dictionary | compatible correction; ftp remains watts or None | new permutation and missing/duplicate tests |
| LTHR slots and pace/CSS conversion | unchanged | #735/#887 and pace fixtures |
| athlete_profile DB, manual journal, historical snapshots | schema unchanged; new future imported FTP only | scratch DB mock sync and unchanged historical snapshot tests |
| API/TS contracts | unchanged for M1 | existing profile/threshold contract tests; no new API/UI |
| config, events, CLI | unchanged | existing contributor-safe tests |
| external settings | unchanged | no writes or live call |

## Failure, Reset, Rollback, Idempotency

Fail closed for wrong/missing/ambiguous cycling identity, do not guess. Existing documented planning and TSS fallbacks remain explicit. No new persistent state/cursors: reset ownership and age-out N/A; verify no extra table, no mutation of history or manual journal, no unexpected state on repeated mock sync. Rollback by reverting code before activation; no forced re-sync or repair of stored records. Check failure paths in isolated test DB and owner-controlled deployment. No live changes.

## State Boundaries and Identity

Imported profile snapshot and manual journal remain separate. Existing effective thresholds resolve by field, discipline and consumer. Observation/import and measurement time distinct; report estimates/configured values cannot be treated as equivalent even inside one provider. No new stored key or concurrency behavior in M1; use existing transaction boundary. In later read-only comparator, key = provider + sport + metric + record kind (+ consumer for effective), value/unit/status/time/source; no implicit selection of new authoritative value.

## Evidence Boundary Matrix

| Identity | Time/provenance | Evidence state | Fallback | Expected result / falsifier |
|---|---|---|---|---|
| exact Ride + exact Run | input order changes, same capture | each eFTP capable | not needed | bike FTP identical, independent of order |
| exact Run only | new import | bike missing | existing resolver only | FTP None; no cross-discipline pollution |
| shared Ride + VirtualRide | same capture | one explicit Ride group | none | preserve its FTP |
| distinct Ride + VirtualRide | same capture | explicit general vs indoor settings | none | exact Ride in either order; invalid Ride stays missing |
| VirtualRide-only / Other-only | new import | no exact Ride | existing resolver only | FTP None |
| duplicate Ride / cross-discipline group | same capture | ambiguous or invalid identity | existing resolver only | FTP None, never first match |
| typed Ride + legacy capability | same capture | explicit identity dominates | none | exact Ride; invalid/duplicate Ride stays missing |
| typed non-Ride + legacy capability | same capture | explicit conflicting identity | existing resolver only | FTP None |
| sole untyped legacy candidate | no typed evidence | legacy compatible | explicit legacy compatibility | prior valid result remains |
| invalid or non-finite Ride value | any | invalid | existing resolver only | missing, no invalid numeric propagation |
| current manual FTP vs imported | current | valid/known | manual precedence | planning/TSS chosen by existing resolver, not new comparator |
| old activity or plan | before new import | frozen historical provenance | do not read current as historical | persisted value unchanged |
| swim HR default selector vs saved | current observation | missing/suggested | none | future M2 shows missing, not suggested number |
| report estimate vs configured run power | same capture | conflict | none | future M2 shows both, with kinds |
| stale CSS or suspicious HR | unknown measurement integrity | historical/estimated/suspect | data gap | no auto adoption or diagnosis |

## RED Matrix

| Invariant | RED test/probe | Expected failure on base | GREEN evidence |
|---|---|---|---|
| order independence | typed Ride 200 and Run 300, both eFTP true, permutations | reversed result 300 | NOT YET: both 200 |
| no Run leakage | Run-only eFTP 300 | returns 300 | NOT YET: None |
| shared group | Ride+VirtualRide and all supported cycle aliases | existing valid control | NOT YET: unchanged, even if capability false |
| separate groups | Ride 200, VirtualRide 250, both orders | first entry 250/200 | NOT YET: 200 both ways |
| non-Ride only | VirtualRide/Other only | returns that FTP | NOT YET: None |
| ambiguity | duplicate Ride, including disabled/empty duplicate; Ride+Run/Swim/Other or unknown/malformed type | returns first | NOT YET: None |
| typed/untyped competition | exact Ride plus legacy in either order; invalid Ride plus valid legacy; typed non-Ride plus legacy; two untyped candidates | first capability wins | NOT YET: exact Ride or None per contract |
| FTP numeric validation | True, numeric string, infinity, 1001, 0.5, huge integer; plus 0, negative, NaN, null, malformed object | coerces/accepts invalid values or raises OverflowError; some valid missing controls | NOT YET: None without exception, unchanged weight/LTHR/pace |
| FTP numeric boundaries | integer 1/1000, fractional 200.5 | valid controls | NOT YET: exact float values |
| legacy compatibility | sole untyped capability, existing valid fixture | characterization, not invented RED | NOT YET: unchanged |
| scoped LTHR and pace/CSS | existing normalization tests | characterization | NOT YET: unchanged |
| manual and history | mock sync, later import, read existing consumers | unchanged baseline; add scenario for missing bike | NOT YET: explicit fallback & unchanged history |

## ASR / ADR Traceability

ASR-REL-2 (missing evidence gets explicit gap), REL-1 (no historic loss), REL-3 (sync transaction correctness), MOD-2/3 (shared Python and compatibility), SEC-1 (no personal data/secrets in git). ADR-0001/0011 web-primary, ADR-0006 append-only history. Tactic: narrowly correct selection, reuse validated resolver; no new parallel source of truth. Architecture catalog update if accepted product implementation affects evidence; not part of this docs-only draft.

## Delivery Slices

1. M0: public code review plus synthetic characterization, private 90-day summary shortlist and sampled laps; draft docs and owner gate. No raw personal inputs committed.
2. M1: owner-approved import identity fix, RED→GREEN on exact and ambiguous cases, integration through isolated mock sync/consumer, broad tests and review. Separate worktree. No live writes.
3. M2: separate owner-approved contract for read-only comparator. Explicit units, source, status, measurement vs import date; no automatic threshold writes. Zone comparison retains actual 5/7-zone rules and unknown inclusivity, not equivalent labels. HR artifacts use summary shortlist + sample evidence, report insufficiency where not available.

## Evidence Bundle

- Base checked twice: 1663e4229c2a605570a1542c885fb6b8444cb437, includes #950.
- Observed at `services/intervals_icu.py:708–714,828–875`: first eFTP entry becomes cycling FTP. Exact AST probe using pinned code: Ride-first 200 W, Run-first 300 W, Run-only 300 W, duplicate Ride first wins; four characterization assertions pass (this is NOT repair GREEN). Falsifier was permutation; result confirms wrong-sport input path, not real historical error.
- Observed existing resolution `data/data_processor.py:59–127`; exact AST probe with synthetic data and mocked Settings: manual dominates run profile, scoped bike HR, missing swim planning None while TSS uses env fallback, bike FTP unchanged. Four assertions passed. No real DB/product imports.
- Private activity audit: summaries over 90 calendar days and selected laps; confirmed the need to distinguish artifact candidates from diagnostic proof and missing source/sample detail. Do not publish individual numbers, dates of sessions, IDs, images or files.
- Tests/CI: NOT YET (no product changes). Native review: round 1 completed on `ffe0b470cf4ae93b8f4414463954506d530e5f9f`, two P2s. Owner approved review then M1; scope clarified here, pending delta verification. No candidate product head. No personal checkout changes (dirty unrelated work observed).
- Residual risk: acquisition of precise per-source stream and threshold-date evidence varies by provider. Future comparator must state gaps; no automatic prescribing based on unfounded max HR/thresholds.

## Review Findings

| Severity | Evidence and falsifying check | Gate | Owner/status |
|---|---|---|---|
| Candidate P1 correctness (normalization only) | first eFTP candidate; synthetic permutation gives wrong discipline and Run-only yields FTP | M1 test/repair, no claim of historical corrupt TSS | Owner/checker review pending |

## Native Review Rounds

| Round | Reviewed head SHA | Trigger | Findings disposition | Stop / exception decision |
|---:|---|---|---|---|
| 1 | ffe0b470cf4ae93b8f4414463954506d530e5f9f | manual | two P2s (identity and numeric policy); explicit contract + matrices added | scoped delta verification |
| 2 | NOT YET | verification | pending | cap two; no blind retrigger |

## Final Verdict

Owner approved review then bounded M1. BLOCK for product implementation until scoped reviewer verification of the two addressed P2s and role handoff. Docs-only candidate for review. Review rounds used 1. No merge or deploy authorized; owner final gate remains. Post-merge cleanup N/A until a real PR is accepted; no personal working tree change.
