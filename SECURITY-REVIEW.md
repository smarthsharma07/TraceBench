# TraceBench Security Review — V1.1 Preparation

**Scope:** Read-only review of the V1 backend and its tests, followed by
deterministic test hardening and a loopback DNS-answer check. This work does
not add authentication, change the database schema, or enable public targets.
No tests send requests to public, private-network, link-local, or metadata
addresses.

## Executive summary

TraceBench is intentionally a local-only experiment runner. The executor
accepts only loopback literals and `localhost`; URL user information is
rejected; redirect following and environment proxy inheritance are disabled;
HTTPX certificate verification remains enabled by default; and request
credentials and bodies are not part of persisted run records.

The API itself has no authentication or ownership checks. That is a
deployment blocker if the API is reachable by untrusted clients; the current
local workflow must remain bound to loopback. The `localhost` check now rejects
resolver answers containing any non-loopback address, but HTTPX performs the
connection resolution separately. This check is **not** DNS-rebinding
protection because the connected peer is not pinned to the validated answer.

## Findings

| # | Severity | Finding | Evidence and confidence |
|---|----------|---------|-------------------------|
| 1 | 🟠 HIGH (conditional) | Run creation, run listing/details, samples, and cancellation have no authentication or per-user authorization. Anyone who can reach the API can inspect or cause loopback requests. | `backend/app/main.py` routes at lines 128-134, 170-175, 193-198, 219-224, and 257-262; application setup at 89. Confirmed absence of controls; high severity only if exposed beyond the trusted local boundary. Confidence 10/10. |
| 2 | 🟡 MEDIUM | The executor does not pin the actual connection to the `localhost` address it validated. A later resolution by HTTPX could differ. | `backend/app/engine/executor.py` validates resolver answers at lines 49-73, then constructs a normal HTTPX client at lines 209-214. This establishes a missing rebinding defense, not a demonstrated exploit in the normal loopback setup. Confidence 9/10. |
| 3 | 🟡 MEDIUM | Request body/header byte sizes and response body size are not bounded. HTTPX's non-streaming request path reads response content before the executor discards it, so a large local response can consume memory across concurrent workers. | `backend/app/schemas/run.py` lines 33-38 bounds header count but not bytes and permits an arbitrary JSON body; `backend/app/engine/executor.py` lines 110-118 consumes a normal `client.request()` response. Risk requires a reachable API and a large submitted payload or local response. Confidence 9/10. |
| 4 | ⚪ LOW (conditional) | Unexpected execution exceptions are logged with traceback and exception text; no current evidence shows request credentials in these messages, and ordinary HTTPX request errors are reduced to exception class names. | `backend/app/services/run_manager.py` lines 164-174. Redact or classify exception messages before hosted use and add a manager-level regression test if exception sources change. Confidence 7/10. |

## Existing protections

- `RunConfig` parses an HTTP URL, rejects embedded username/password, restricts
  methods, requires an explicit authorization confirmation, and caps runs at
  5,000 requests, concurrency 50, and a 30-second per-request timeout
  (`backend/app/schemas/run.py`).
- `validate_target()` permits only `127.0.0.1`, `::1`, and `localhost`.
  IPv6 URL brackets are normalized for the check. For `localhost`, every
  resolver answer must now be a loopback address. This is a useful fail-closed
  check, but **does not pin the subsequent HTTP connection**.
- HTTPX sets `follow_redirects=False`, `trust_env=False`, finite connection
  limits, and a timeout. No `verify=False` override is present, so HTTPX's
  default TLS certificate verification remains enabled
  (`backend/app/engine/executor.py`).
- The executor records only the HTTP error class for request failures; it does
  not persist response bodies. Run records store a sanitized scheme/host/port
  label, not URL path/query, headers, or the submitted JSON body
  (`backend/app/db/run_repository.py`).
- SQLite statements use bound parameters; database operations use
  transaction-scoped connections, foreign keys, WAL, and startup recovery of
  interrupted runs (`backend/app/db/database.py`,
  `backend/app/db/run_repository.py`).
- `RunManager` serializes operations within one process and permits one active
  run per process. Cancellation and shutdown races have regression coverage.

## Test coverage added

`backend/tests/test_executor.py` now covers IPv4/IPv6 loopback acceptance;
private, link-local, and cloud-metadata address rejection; hostname spoofing;
malformed and credential-bearing URLs; mocked `localhost` DNS answers
(loopback, private, mixed, and empty/error answers); redirect responses to a
metadata URL through a mock transport; and exception-message redaction for
request errors. `backend/tests/test_api.py` extends credential persistence
checks to complete run/sample records and includes malformed/spoofed target
payloads.

These deterministic resolver tests verify validation policy only. A future
rebinding test must observe the actual connected peer and prove it is the
validated address; DNS-answer tests alone are insufficient.

## Verification

The complete backend test suite passed: 41 tests. Test output included
third-party Starlette deprecation warnings; there were no test failures.

## Recommended next actions

1. Keep the API bound to loopback until authentication, ownership checks, and
   CSRF/session controls are implemented and reviewed.
2. Before any hosted target execution, implement a transport that connects to
   validated IPs while retaining the original HTTP Host and TLS SNI/certificate
   hostname. Revalidate each redirect and each new connection.
3. Bound inbound JSON/header bytes and stream/cap response bytes, including
   decompressed content; add deterministic oversized-body tests.
4. Add self-signed HTTPS and proxy-environment tests to explicitly preserve
   TLS verification and `trust_env=False`.
5. Add manager-level log-redaction tests for unexpected exceptions before
   logging untrusted exception details.
6. Do not treat authentication as abuse prevention; add quotas and global
   resource budgets separately.

See `docs/external-api-security-design.md`,
`docs/multi-user-architecture.md`, `docs/abuse-prevention.md`, and
`docs/hosted-deployment-readiness.md` for the deferred architecture.
