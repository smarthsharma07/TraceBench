# Abuse Prevention Design

**Status:** Design only. Google sign-in is an identity signal, not a bot or
abuse control. Public API execution remains disabled.

## Layered quotas

Retain the existing per-run hard ceilings (5,000 requests, concurrency 50,
30-second request timeout) as upper bounds, then add independent controls:

- Per-user active-run concurrency and run-start rate.
- Daily request/execution budgets and rolling short-window burst budgets.
- Per-user request bytes, response bytes, total wall-clock time, and target
  host count.
- Global active workers, outbound sockets, queue depth, bytes, and CPU/memory
  budgets. Global caps protect the service even when an attacker creates many
  accounts.
- Per-IP and per-session rate limits at both ingress and API, with an
  application-level check so a missing/misconfigured gateway is not the sole
  defense.

Make quotas atomic across workers using a transactional database counter,
lease, or distributed limiter. Return `429` with a bounded `Retry-After` for
rate limits and a stable machine-readable reason for quota exhaustion. Use an
idempotency key for retried run submissions to avoid duplicate workloads.
Quotas should be configurable by plan and enforced before enqueueing work.

## Account and bot signals

- Require verified Google identity before enabling paid/high-volume execution,
  but do not treat account age, verified email, or CAPTCHA as proof of benign
  behavior.
- Apply signup and sign-in velocity controls, per-IP/account creation limits,
  disposable-account signals where lawful, and anomaly detection for rapid
  runs, repeated denied targets, unusually high failure rates, and repeated
  credential/header changes.
- Use CAPTCHA or additional verification at account creation or when risk
  thresholds are exceeded, not on every normal run. Provide an accessible
  fallback and rate-limit challenge attempts.
- Use IP/ASN/device signals proportionally, retain them briefly, document
  purpose, and avoid treating shared NAT/VPN ranges as conclusive evidence.
- Create an abuse review and appeal path; separate automated throttling from
  account suspension. Keep an auditable record of policy decisions without
  storing request secrets.

## Resource and target controls

- Bound inbound JSON, header count and bytes, body bytes, response wire bytes,
  decompressed bytes, request duration, result samples, per-run memory, and
  total run duration.
- Stream response bodies and stop at the byte cap. Do not buffer arbitrary
  responses just to discard them.
- Enforce global and per-user connection pools, queue depth, worker count, and
  cancellation deadlines. Ensure a cancelled job releases reservations and
  sockets.
- Retain destination allow/block policy, DNS pinning, redirect validation, and
  network egress controls described in
  `external-api-security-design.md`.
- Add circuit breakers for repeated target timeouts and service-wide
  back-pressure. Fail closed if quota state or abuse-control storage is
  unavailable; do not silently allow unmetered runs.

## Validation and operations

Test quota races across concurrent API workers, time-window rollover,
idempotent retries, cross-account isolation, queue saturation, large and
compressed responses, cancellation cleanup, and limiter-store failures.
Monitor aggregate counts, latency, denial reasons, queue age, response bytes,
and worker memory; exclude full URLs, headers, cookies, bodies, and tokens from
metrics and logs. Alert on global saturation and unusual denial/creation
patterns.

Human decisions are still required for initial quotas, CAPTCHA trigger
thresholds, privacy/retention periods, appeal policy, and whether free accounts
may run any external target workload.
