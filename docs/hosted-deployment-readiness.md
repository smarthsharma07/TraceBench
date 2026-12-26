# Hosted Deployment Readiness

**Status:** Preparation only. TraceBench remains a loopback-only local
application; do not expose the current services publicly.

## Current architecture and blockers

- `RunManager` stores task IDs, active run ID, finalization state, and locks in
  process memory. Its single-active-run rule applies only inside one process.
  Multiple Uvicorn workers could each accept a run, and a worker restart loses
  its task registry.
- At startup, the API recovers every persisted queued/running row as failed.
  With multiple workers, one worker could mark another worker's live job
  failed. Recovery is only safe for the current single-process local mode.
- Runs execute as in-process background `asyncio` tasks. There is no durable
  job queue, lease, heartbeat, or cross-process cancellation channel. A
  process crash can stop work between state transitions; restart recovery
  cannot resume the workload.
- SQLite is a local file with WAL and foreign keys. WAL improves local
  reader/writer coexistence but is not a multi-host coordination mechanism;
  sharing the file across containers or network filesystems is unsafe for the
  intended multi-worker deployment.
- The Vite configuration proxies `/api` to `127.0.0.1:8000` for development.
  There is no hosted frontend/API base-URL configuration, deployment
  container, or Docker Compose setup in the repository.
- API endpoints have no authentication, sessions, user identity, ownership,
  or per-user authorization. The current loopback target guard and lack of
  public egress support must remain in force.

## Required hosted architecture

1. Put a TLS-terminating ingress in front of a same-origin frontend/API where
   practical. Configure trusted forwarded headers, strict CORS, secure cookies,
   CSRF checks, request-size limits, health/readiness probes, and deployment
   secrets. Never rely on the Vite development proxy in production.
2. Move persistence to PostgreSQL with versioned migrations, backups, restore
   drills, connection pooling, transaction timeouts, and owner-scoped indexes.
   Do not attempt to coordinate multiple workers through SQLite WAL.
3. Separate API request handling from execution workers. Persist a run and an
   enqueue/outbox record transactionally, then let workers claim jobs using
   leases with expiry, heartbeats, and fencing/version tokens.
4. Make execution idempotent at the persistence boundary. Model retries
   explicitly because HTTP experiments may repeat side effects at the target.
   Use durable cancellation requests checked by workers and a defined
   finalization protocol.
5. Enforce per-user and global run limits in shared transactional/distributed
   state. Per-process locks are insufficient once more than one API worker
   exists.
6. Keep target resolution, address pinning, redirects, TLS, egress restrictions,
   and response limits in a dedicated worker boundary. Do not let an API
   process with broad internal network access execute arbitrary user-supplied
   requests.
7. Add graceful worker drain, job lease recovery, retry/poison-job policy,
   queue age alerts, structured redacted logs, metrics, and audited admin
   operations.

## Rollout sequence

1. Decide deployment topology, trust boundaries, session origin/cookie policy,
   database, queue, and data-retention requirements.
2. Implement migrations and legacy local-run ownership/backfill in a separate
   reviewed change.
3. Implement OIDC/session/CSRF and repository-level owner filters; pass
   cross-user authorization tests before hosted users are enabled.
4. Introduce the durable job lifecycle and shared quotas while still running
   the existing loopback-only target policy.
5. Add container images and environment-based frontend/backend configuration;
   verify non-root execution, pinned dependencies, health checks, graceful
   shutdown, backup restore, and rollback.
6. Only after independent security review and egress controls should the team
   decide whether public API targets are enabled. That decision is explicitly
   outside this preparation task.

## Deployment checklist

- [ ] No public listener without approved authentication and ownership.
- [ ] No multi-worker deployment with the current in-memory manager or startup
  recovery behavior.
- [ ] No shared SQLite database across hosts/containers.
- [ ] Frontend API origin and trusted proxy settings are explicit.
- [ ] TLS, cookies, CSRF, CORS, ingress request limits, and secrets are tested.
- [ ] Background queue, lease, cancellation, retry, and worker-drain behavior
  are durable and observable.
- [ ] Egress policy prevents access to private, link-local, loopback, metadata,
  and control-plane destinations.
- [ ] Database migration, backup, restore, deletion, and retention have
  operational runbooks.
