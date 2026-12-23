# Default local AI Trainer listeners to IPv4 loopback (#938)

This ExecPlan is a living document maintained in accordance with .agent/PLANS.md. It links the review scope in docs/local_loopback_938_slice_spec.md.

## Purpose / Big Picture

An athlete running AI Trainer locally should be able to open the existing web UI and API on the same Mac without exposing private training data or write-capable APIs on a wildcard listener. The self-hosted Docker variant still runs behind Caddy authentication. The change is verifiable through local listener inspection and the normal isolated UI journey.

## Progress

- [x] (2026-12-23) Inspect baseline f175432 and create isolated branch without untracked personal files.
- [x] (2026-12-23) RED: three expected failures in deployment config tests.
- [x] (2026-12-23) Implement explicit binds; focused checks 11 passed, Ruff green, Next lint/build green, isolated web E2E 3 passed (including both listener addresses and same-origin health).
- [ ] Remote CI, including private Docker web startup from API container; Docker daemon unavailable on Mac. Initial run: web image built, private root request returned HTTP 307, probe failed; corrected probe to `/today`; locally confirmed production Next returns HTTP 200 without a redirect; current-head Docker CI pending.
- [ ] Prepare candidate for independent review; no merge or real restart.

## Surprises & Discoveries

Observed: local audit found Next on wildcard :3000 and FastAPI on loopback; web/next.config.mjs proxies /api/* to backend. Inferred: the local web process can expose API if reachable from the LAN; not verified against a remote machine. Verified by: existing listener metadata and launch config. Do not probe a real network or claim disclosure.

Observed: GitHub CI run 51340636068 built the web image and started the container, but `urllib.request` reported HTTP 307 on `/`. `web/app/page.tsx` explicitly redirects to `/today`. Verified by: production Next build/start on isolated IPv4 loopback, Python urllib request to `/today` returned 200 directly (no redirect); YAML parsed. Retain the exact 200 check; private Compose reachability awaits CI.

## Decision Log

- Decision: local npm dev/start use explicit IPv4 loopback; Docker web startup explicitly uses wildcard inside the private container, not the local start script. Rationale: both supported entry points have clear defaults and Caddy can still reach web. 2026-12-23 / Dot.
- Decision: keep existing ports and API rewrite, no new setting. Rationale: minimal security boundary change, no unauthorized remote exposure or live data effects.

## Outcomes & Retrospective

Local candidate meets focused and isolated browser checks; independent review and remote Docker/CI pending. Default system Node 25 fails to load simdjson.30.dylib; used installed Node 20.19.5 only for this copy. No global repair or live restart. Node dependencies were copied, not reinstalled.

## Context and Orientation

run_web.sh launches FastAPI with uvicorn and runs npm dev in web/. web/package.json owns dev/start commands. web/Dockerfile uses npm start and docker-compose.yml exposes only Caddy; Caddy routes /api to the private API service. Loopback 127.0.0.1 accepts connections from this machine, unlike 0.0.0.0 which listens on all IPv4 interfaces. Existing provider writes and backup jobs must not run in tests.

## Plan of Work

In tests/smoke/test_deployment_config.py add assertions for the explicit local CLI host, launcher API host and separate internal Docker command. Change package.json dev/start and launcher API command to explicit 127.0.0.1; Docker web runs Next directly with explicit 0.0.0.0, port 3000. Update README and web/README, and ASR-SEC-2 context. The lockfile has no npm script entries and dependencies do not change.

## Concrete Steps

From isolated tracked-only copy with existing dependency environment, run:

    python scripts/run_isolated_tests.py tests/smoke/test_deployment_config.py tests/smoke/test_run_web_preflight.py -q

Expect new tests red before code and green afterward. Run web lint/build, then the existing web E2E smoke on temporary ports with no credentials. Capture listener and proxy evidence separately. If a tool is unavailable, state the limitation; do not write to the real DB, install into the working venv, or start a real user process.

## Validation and Acceptance

The local separate API and web should listen only on 127.0.0.1; same-origin web and /api/health should respond; existing preflight and E2E pass. Caddy remains the only host-published Docker entry point. The existing Docker CI job now builds web and makes a read-only HTTP request to `/today` from the private API container and requires HTTP 200, proving the container-only wildcard entry point can be reached over Compose DNS, in addition to the pre-existing API persistence and topology checks. No Docker daemon was running locally. Review acceptance and actual update of the user's running server are not part of this candidate.

## Idempotence and Recovery

All test-generated state is in a newly allocated scratch root using the existing isolated harness. Do not stop or change the real server. Rollback before rollout is simply not merging; after rollout revert the candidate and restart under separate owner approval; no DB migration. Repeat focused commands on the isolated checkout.

## Artifacts and Notes

Evidence will be recorded when available. Change set limited to entry points, documentation and tests.

## Interfaces and Dependencies

Existing Bash launcher, uvicorn CLI, Next CLI, npm and pytest; no new dependencies. Port overrides API_PORT and WEB_PORT and API_BASE_URL rewrite remain unchanged. Docker web explicit CLI command does not change public ports.

Revision 2026-12-23: recorded RED/GREEN and isolated E2E; extended existing Docker CI job with private web connectivity because the local Docker daemon is unavailable.
