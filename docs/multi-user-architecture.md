# Google Sign-In and Multi-User Architecture

**Status:** Design only. No authentication, session, user, or run-owner schema
changes are made in this preparation task. Local-first V1 remains unchanged.

## Identity and Google OIDC

- Use Google's OpenID Connect authorization-code flow with PKCE. The backend
  owns the callback and exchanges the code; do not accept a browser-supplied
  profile as proof of identity.
- Validate the ID token signature from Google's rotating JWKS and verify
  issuer, configured audience/client ID, expiry, issued-at, nonce, and
  authorization `state`. Cache keys with bounded refresh and fail closed
  during verification failures.
- Use the stable Google `sub` claim as the external identity key. Email and
  display name are mutable profile attributes; require `email_verified` for
  product policy but never use email as the primary identity.
- Store the provider and `sub` in a unique external-identity record linked to
  an internal immutable user UUID. Do not store Google access/refresh tokens
  unless a separately approved product feature needs them. Sign-out should
  revoke the application session.

## Application sessions and CSRF

- On successful OIDC callback, issue a cryptographically random opaque
  application session ID; store only a hash of it in a server-side session
  store. Rotate it at login and privilege changes; support revocation, idle
  expiry, absolute expiry, and logout.
- Cookie attributes: `HttpOnly`, `Secure`, `SameSite=Lax` (or stricter after
  OAuth callback testing), `Path=/`, and no broad `Domain`. Never put session
  IDs or provider tokens in local storage, URLs, analytics, or logs.
- Use a synchronizer CSRF token for state-changing requests, validate
  `Origin`/`Referer` on unsafe methods, and keep `SameSite` as defense in
  depth. CORS should allow only explicitly configured application origins.
- Terminate TLS at a trusted ingress and configure forwarded headers only
  from that ingress. Reject insecure cookie settings in hosted mode.

## Users, ownership, and isolation

Proposed logical records (not an immediate migration):

- `users`: internal UUID, lifecycle state, created/updated/deleted timestamps,
  and only necessary profile fields.
- `external_identities`: provider, stable subject, user foreign key, verified
  profile metadata, and uniqueness on `(provider, subject)`.
- `sessions`: hashed opaque ID, user foreign key, created/expiry/revocation
  timestamps, and minimal risk metadata.
- `runs`: non-null `owner_user_id` foreign key, indexed with creation time.
  Samples remain children of runs; do not duplicate user IDs on every sample
  unless query performance later demonstrates a need.

Every API route must derive the user from a verified server session. Creation
assigns ownership server-side. History, detail, cancellation, and sample
queries must constrain by both run ID and current owner in the database
statement. Never load a run globally and rely on a frontend check. Return a
consistent not-found response for unknown and other-user IDs to avoid
existence leaks. Add cross-user tests for every route, including pagination,
cancellation races, and sample retrieval.

Account lifecycle should cover account disablement, session revocation,
identity unlinking, data export/deletion, and retention/legal holds. Define
what happens to a run when its user is deleted; avoid silently transferring
ownership. Support explicit account linking only after reauthentication of
both identities.

## Database migration path

1. Add versioned schema migrations and backup/restore procedures before hosted
   data. The current schema uses `CREATE TABLE IF NOT EXISTS` and has no user
   or owner columns.
2. Create users, external identities, and sessions tables; add a nullable
   owner column and indexes to runs in an additive migration.
3. Create a designated local-owner account and backfill existing local V1 runs
   to that owner. Validate every run/sample relationship and counts.
4. Deploy code that writes and filters by owner while the nullable legacy
   state is still handled explicitly; test rollback and recovery.
5. After backfill verification, enforce `NOT NULL` and foreign-key constraints,
   and add indexes such as `(owner_user_id, created_at, id)`. Keep authorization
   predicates in repository methods.
6. For PostgreSQL, use versioned SQL migrations or a reviewed migration
   framework, explicit transactions where supported, connection pooling,
   statement timeouts, and backup/restore rehearsals. Move data from SQLite
   from a consistent snapshot, compare run/sample counts and aggregates, then
   cut over with a rollback window. Do not share a SQLite WAL file between
   containers or workers.

No schema edits should be made until ownership semantics, local-user
backfill, deletion behavior, and hosted database operations are approved.
