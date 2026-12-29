# Reproduce Python 3.11 installs (#941)


Maintain this plan per .agent/PLANS.md.

## Purpose / Big Picture


A contributor should be able to create two independent environments for the same
profile on the same platform and obtain the same versions. A missing transitive
pin (a dependency required by another package) should fail CI.

## Progress


- [x] 2026-12-29 06:04Z Supervisor verified main f6a7ffe and isolated the checkout. Spec / Architecture Owner classified the work and inventoried paths.
- [ ] Capture an unchanged pip resolution and demonstrate drift before enforcement.
- [ ] Implement constraints, installation paths, update guide and CI.
- [ ] Validate clean installs, regressions, independent review and CI on the PR head.

## Surprises & Discoveries


**Observed** Dockerfile.api starts from 3.10-slim. **Inferred** CI might override it.
**Verified by** docker-compose.yml and .github/workflows/ci.yml build that file
without a Python override. setup_env.sh edits shell startup and probes providers.
It is outside the installation path and must not run for this task.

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


Inventory complete. Installation evidence pending.

Initial revision records scope and acceptance before implementation.
