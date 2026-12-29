# Reproduce Python 3.11 installs (#941)


Maintain this plan per .agent/PLANS.md.

## Purpose / Big Picture


A contributor should be able to create two independent environments for the same
profile on the same platform and obtain the same versions. A missing transitive
pin (a dependency required by another package) should fail CI.

## Progress


- [x] 2026-12-29 06:04Z Supervisor verified main f6a7ffe and isolated the checkout. Spec / Architecture Owner classified the work and inventoried paths.
- [x] 2026-12-29 06:06Z Captured 105 packages, pip 25.0.1 on macOS arm64. Four RED cases at 75037cf after rebase.
- [x] 2026-12-29 06:11Z Implemented 106 pins, installation paths, drift checks and guide. Four focused cases green.
- [x] 2026-12-29 06:15Z Independent read-only review and focused recheck closed one P2. Five drift tests passed.
- [x] 2026-12-29 06:48Z macOS and Linux pairs matched (90 runtime, 103 dev, 94 web, 107 combined including pip). Docker CI matched 95 entries in each build.
- [x] 2026-12-29 17:06Z Rebased #949 on 6fcb74e. All 50 previously failing planning cases passed unchanged.
- [x] 2026-12-29 17:06Z Handed off final per-SHA regression and CI tracking to the evidence bundle in PR #949.

## Surprises & Discoveries


**Observed** Dockerfile.api starts from 3.10-slim. **Inferred** CI might override it.
**Verified by** docker-compose.yml and .github/workflows/ci.yml build that file
without a Python override. setup_env.sh edits shell startup and probes providers.
It is outside the installation path and must not run for this task.

**Observed** pip check succeeded on the baseline but importing pyhrv failed in
biosppy.signals.ecg. **Inferred** Missing metadata or a version conflict.
**Verified by** biosppy 2.2.4 imports peakutils without listing it. Adding
PeakUtils 1.3.5 in isolation exposed a TypeError in nolds 0.6.3 (nolds.datasets
is not a package). Importing nolds alone reproduced it. With 0.6.2 instead,
pkg_resources was missing under setuptools 84.2.1. With setuptools 81.0.0,
pyhrv imported with a deprecation warning. The combined reports differ only
in these three packages.

**Observed** Changing a compatible pin and re-resolving initially passed.
**Inferred** Input checksums alone cannot identify that edit.
**Verified by** test_check_constraints[version] failed before binding the sorted
version list to a digest and passed afterwards.

**Observed** Independent review of 289452b (original 7160755) flagged loss of foreign pins on
refresh (P2). **Inferred** Rebuilding from only the native report may drop an
inactive dependency. **Verified by** test_native_refresh_keeps_foreign_pins
lost a Darwin pin with a Linux fixture before the fix. Both fixture reports
now validate, including different versions for the same name. The installed
set check selects only applicable pins. Fixtures are regression tests only.

**Observed** On the original base, 50 planning tests failed in the local
contributor suite. **Inferred** The fixture and activity history may read
different clocks. **Verified by** All 50 also failed on unmodified f6a7ffe
with the original packages. Aligning the synthetic clocks in a diagnostic
control passed 50/50. Upstream #948 then landed the fixture correction in
main. After rebase, the same 50 passed without the diagnostic control.
No planning or fixture changes belong to this diff.

## Decision Log


2026-12-29, Spec / Architecture Owner. Class B, standard tooling change. No new
product boundary, permissions, storage, provider, UI or API semantics. Preserve
ASR-DEP-1 (Compose starts the stack) and the existing Docker checks. Align the
API image with the requested 3.11 baseline. Use pip constraints, a shared list
of exact versions that restricts resolution without installing unused packages.
Retain input ranges and extras. Use native installs to check conditional edges.
No manager change, blanket upgrades, personal environments or #604 work.

## Context and Orientation


At f6a7ffe requirements.txt contains runtime ranges, requirements-dev.txt includes
runtime and adds test tools, requirements-web.txt adds overlapping API ranges and
uvicorn extras. CI installs base then dev, contract installs pytest and dotenv
separately, E2E combines all three. Docker installs base and web. run_web.sh
conditionally installs web, scripts/doctor_env.py advises a reinstall. The
Claude workflow installs before and after checkout. There is no resolved file.

## Plan of Work


Handoff to implementation under Supervisor / Integrator for installation tooling
only. First use pip's JSON report of the existing combined inputs in a disposable
venv to establish the baseline. Add a failing smoke test for drift. Then reference
constraints from requirements, check the combined resolution in CI, update
Dockerfile.api, launch guidance, README and AGENTS. Finally repeat native installs
and publish the current-head evidence in the PR. Only the owner accepts review
and decides merge.

## Concrete Steps


From the checkout root with Node 20 and Python 3.11, use a new temporary directory.

    D=$(mktemp -d)
    python3.11 -m venv "$D/env"
    source "$D/env/bin/activate"
    python -m pip install -r requirements-dev.txt -r requirements-web.txt
    python -m pip check
    npm --prefix web ci
    python -m ruff check .
    python scripts/run_isolated_tests.py -m "not live and not debug and not e2e" tests/
    npm --prefix web run contract:extract -- --check
    export PLAYWRIGHT_BROWSERS_PATH="$D/browsers"
    python -m playwright install chromium
    python -m pytest -m e2e tests/e2e -q

## Validation and Acceptance


Given clean runtime, dev, web and combined environments, when each is installed
twice on macOS and Linux, then normalized versions match within each pair and
pip check reports no broken requirements. Given a changed range or missing pin,
when drift is checked, then exit nonzero. Given an OS-specific edge, when absent
on the other system, then it need not be installed there. Require green lint,
tests, contracts, E2E and Docker Compose checks and triage all review findings.

## Idempotence and Recovery


Retry in new temporary directories. Recover the previous inputs and constraints
together from the last green revision in a fresh checkout. Never repair the
working environment or touch live services for this verification.

## Interfaces and Dependencies


The interface is pip install -r with the same requirements filenames. Check
resolution using pip reports, Python standard library and pip check. No product
contracts change.

## Artifacts and Notes


Baseline command before adding constraints, in the disposable environment:

    python -m pip install --dry-run --ignore-installed --report "$D/base.json" -r requirements-dev.txt -r requirements-web.txt

## Outcomes & Retrospective


Use scripts/python_constraints.py with a fresh combined pip report as below.
Only --write replaces constraints. In an update branch, change just the intended
range or pin, inspect the diff, regenerate, then repeat the checks. The current
combined graphs use the same pins. pip evaluates upstream markers for each
profile. Use a sys_platform equality marker for any Darwin-only or Linux-only
pin as shown in README.md. Check both native resolutions before accepting
a graph change. A failed comparison must not be bypassed.

    python -m pip install --dry-run --ignore-installed --report "$D/check.json" -r requirements-dev.txt -r requirements-web.txt
    python scripts/python_constraints.py "$D/check.json"
    python scripts/verify_python_installs.py

CI repeats this on Ubuntu and compares two uncached API image builds. PR evidence
tracks native comparisons and remaining gates by commit to avoid self-referential
SHA updates.

Initial revision records scope and acceptance before implementation.
Revision 2 records import failures, the narrow compatibility adjustment and
the extra version drift control found during self-review.

Revision 3 records the initial validation and the reason for updating the
base. The three original patches compare equal under git range-diff, with
the platform fix at 2fbd361 (original f6fb8c9). See the description of
https://github.com/rbctmz/ai_trainer/pull/949 for the final SHA, CI results
and remaining owner decisions.
