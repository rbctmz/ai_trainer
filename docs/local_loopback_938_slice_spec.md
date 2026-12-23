# Local loopback-only launch — #938

- Issue: #938; author: Dot; independent checker and merge owner: pending owner review; date 2026-12-23; candidate head: pending.
- Class A (security boundary); review budget 0/2; native maintainer-triggered review after stable CI per loop_engineering_instruction.md, no duplicate; external independent checker may review but does not replace native gate; acceptance head pending.

## Scope / non-goals

Local launcher and manual npm dev/start default to IPv4 loopback; custom ports remain supported. Caddy-authenticated container deployment retains internal wildcard listener in private network, not host-published web/API. No change to network/firewall, data, providers, external API/schema, current running server or credentials. No LAN exposure mode is added.

## Definition of done and contracts

CLI defaults change compatibly for local callers, but access from another machine is deliberately removed. Explicit local dev host flags in package scripts, explicit backend host in launcher; Docker calls Next directly with internal host and port. API/TS/persistence and UI unchanged. Docker compose topology unchanged. Documentation names IPv4 URL and boundary. Owner separately authorizes merge and rollout; isolated checkout retained for review.

## Failure, reset, rollback, idempotency

No persistent state added. Existing busy/invalid port checks and cleanup preserved. Revert commit to restore former behavior (not recommended); no schema rollback. Local restart only after owner approval. If local host cannot be listened on, fail rather than opening another interface. Unknown/wrong data ownership is out of scope; tests use owned isolated scratch only. No external credentials.

## State boundaries and evidence matrix

N/A for new domain identity/provenance or data state; this is a launch configuration boundary. Network cases: local defaults and custom ports should bind 127.0.0.1; Docker web binds 0.0.0.0 internally, Caddy remains only published service; no unauthenticated LAN testing with live user data.

## RED/GREEN matrix

| Invariant | RED probe | GREEN evidence |
|---|---|---|
| Local npm dev/start use loopback defaults | deployment config test checks explicit CLI hostname | same test + isolated actual listener |
| Local API explicit loopback | launcher command contract | same test + isolated actual listener |
| Docker internal listener is intentionally separate from localhost scripts | Docker command contract | same test + unchanged edge topology smoke; Docker CI builds web and verifies HTTP over private Compose network |
| Health, UI and proxy work on custom ports | existing web E2E and real isolated stack | same checks; no live data |

## ASR / ADR traceability

ASR-SEC-2 (local access boundary versus authenticated self-hosted edge); ASR-DEP-1 (Docker startup), ADR-0001/0011 web only. Existing deployment model retained, no new ADR required. Tactic: explicit least-exposure binding.

## Delivery slice

One configuration-only slice. Pin defaults with tests before introducing change; run local checks and isolated stack: 3 RED, then 11 GREEN, Ruff, web lint/build and 3 E2E passed. Docker daemon not running locally, private web connectivity added to existing CI job. Independent reviewer/CI pending.
