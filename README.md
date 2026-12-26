# TraceBench

> **Live Demo:** [https://tracebench.onrender.com](https://tracebench.onrender.com)

TraceBench is an authenticated API performance laboratory for running controlled HTTP experiments against local services and allowlisted external APIs. It records request-level timings, persists per-user run summaries and samples in SQLite, and presents latency, throughput, and error analytics in a React dashboard.

---

## Features

- **Google OIDC + PKCE Authentication:** Passwordless sign-in via Google with `HttpOnly`, `SameSite=Lax` cookies backed by a revocable server-side `sessions` table.
- **Multi-User Isolation & Quotas:** Runs, samples, and cancellation are scoped per authenticated user, with a configurable 24-hour request quota (`TRACEBENCH_USER_DAILY_REQUEST_QUOTA`).
- **Local + Safe External Targets:** Supports loopback targets in local dev and public HTTP/HTTPS APIs (with a `LOCAL ONLY` ↔ `LOCAL + EXTERNAL` workspace toggle, plus optional `TRACEBENCH_ALLOWED_DOMAINS` allowlist).
- **SSRF & DNS-Rebinding Protection:** Rejects private, link-local, cloud-metadata, `.gov`/`.mil`, banking/financial, IP-tracker/shortener, and password-reset URLs; pins TCP connections to validated IPs while preserving `Host` and TLS SNI.
- **Anti-DDoS & Payload Bounds:** Caps external runs (`100` requests, concurrency `10`), inbound headers (`16 KB`), JSON bodies (`1 MB`), and streamed responses (`10 MB`).
- **Field-Level Encryption & Safe Reporting:** Encrypts user PII and issue reports in SQLite using Fernet (AES-128-CBC + HMAC-SHA256) with an HMAC blind index for `google_sub`, redacts internal stack traces, and provides a one-click **Report issue** workflow.
- **Analytics Dashboard:** Latency timeline, P50/P95/P99 distribution, status/outcome breakdown, and request-start throughput.

---

## Screenshots

![TraceBench workspace dashboard](./docs/screenshots/workspace.png)

![TraceBench run details and analytics](./docs/screenshots/run-details.png)

---

## Architecture

```mermaid
flowchart LR
    Browser["Browser (React / Vite)"]
    Proxy["TLS Reverse Proxy (Caddy / HTTPS)"]
    Google["Google OIDC + PKCE"]
    API["FastAPI Backend (127.0.0.1:8000)"]
    SecMW["Security Middleware (CORS, CSRF Origin, Headers)"]
    Auth["Auth & Sessions (HMAC Cookie + Revocation)"]
    RM["RunManager + Daily Quota Guard"]
    Exec["Executor (PinnedAsyncHTTPTransport + SSRF Guard)"]
    DB[("SQLite (Fernet PII Encryption + WAL)")]
    Ext["Allowlisted External APIs"]
    Local["Local Dev Target (127.0.0.1:9000)"]

    Browser <-->|"HTTPS (TLS 1.2/1.3)"| Proxy
    Browser <-->|"OAuth2 Redirect"| Google
    Proxy <-->|"HTTP (Loopback)"| API
    API --> SecMW --> Auth
    API --> SecMW --> RM
    Auth <-->|"Token Exchange"| Google
    Auth <-->|"Blind Index + Encrypted PII"| DB
    RM -->|"Enqueue & Persist"| DB
    RM --> Exec
    Exec -->|"Pinned IP + Forced Host + TLS SNI"| Ext
    Exec -->|"Loopback (Dev)"| Local
```

### Execution & Security Lifecycle

1. **Authentication:** Users sign in via `/api/auth/login` (Google OIDC + PKCE). `/api/auth/callback` verifies `state` and `email_verified`, stores encrypted user PII (`users`), creates a server-side session (`sessions`), and sets an `HttpOnly` signed session cookie.
2. **Request Validation:** `POST /api/v1/runs` checks `Origin`/`Referer` (CSRF), validates user quota, strips/rejects `Host`-overwriting headers, and enforces header/body byte caps and external anti-DDoS limits.
3. **Target & Connection Pinning:** `validate_target()` checks the domain allowlist and blocklists, resolves DNS, rejects non-public IPs, and `PinnedAsyncHTTPTransport` pins the TCP connection to the validated IP while preserving `Host` and TLS SNI.
4. **Bounded Execution:** `RunManager` executes the workload with `follow_redirects=False`, `trust_env=False`, and a `10 MB` streamed response cap, then commits summary metrics and samples in one SQLite transaction.

---

## Requirements

- Python 3.11 or newer
- Node.js 20.19+ or 22.12+
- npm
- (Production) Caddy or another TLS-terminating reverse proxy

---

## Installation

From the repository root, create and activate a Python environment, then install backend dependencies:

```powershell
py -3.11 -m venv .venv
.\.venv\Scripts\Activate.ps1
python -m pip install -r backend\requirements.txt
```

Install the frontend dependencies:

```powershell
Set-Location frontend
npm ci
Set-Location ..
```

---

## Running Locally

Open three terminals from the repository root.

**1. TraceBench API**

For local HTTP development with Google Auth:

```powershell
.\.venv\Scripts\Activate.ps1
Set-Location backend
$env:TRACEBENCH_AUTH_ENABLED="true"
$env:TRACEBENCH_COOKIE_SECURE="false"
$env:TRACEBENCH_FRONTEND_URL="http://localhost:5173/app"
$env:GOOGLE_CLIENT_ID="your-client-id.apps.googleusercontent.com"
$env:GOOGLE_CLIENT_SECRET="your-client-secret"
$env:GOOGLE_REDIRECT_URI="http://localhost:8000/api/auth/callback"
$env:TRACEBENCH_SESSION_SECRET="dev-session-secret"
$env:TRACEBENCH_DB_ENCRYPTION_KEY="dev-db-encryption-key"
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

*(To test locally without Google OAuth credentials, set `TRACEBENCH_AUTH_ENABLED="false"`.)*

**2. Sample target API (optional local target)**

```powershell
.\.venv\Scripts\Activate.ps1
Set-Location backend
python -m uvicorn dev_target:app --host 127.0.0.1 --port 9000
```

**3. TraceBench frontend**

```powershell
Set-Location frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Open <http://localhost:5173/app>.

---

## Production Deployment (TLS + Fail-Closed Secrets)

1. Copy `.env.production.example` to `.env`, set `TRACEBENCH_ENV=production`, `TRACEBENCH_COOKIE_SECURE=true`, and generate strong random values for `TRACEBENCH_SESSION_SECRET` and `TRACEBENCH_DB_ENCRYPTION_KEY`.
2. Build the frontend (`cd frontend && npm run build`).
3. Keep Uvicorn bound to `127.0.0.1:8000` and run Caddy with the included `Caddyfile` (or deploy as a single Render Web Service where FastAPI automatically serves `frontend/dist`).

### Hosted Demo Notes (Render Free Tier vs. Running Locally)

If you use a hosted deployment on **Render's Free Tier** (`0.1 CPU`, `512 MB RAM`), you may notice a few platform limitations that **do not happen when running TraceBench locally on your own machine**:

- **Cold Starts:** Free Render instances spin down after ~15 minutes of inactivity, so the first request after idle time may take 30–60 seconds to wake up.
- **Ephemeral Storage:** Render's free tier has no persistent disk, so SQLite run history and sessions reset whenever the service restarts or redeploys.
- **Loopback Targets Disabled:** In hosted production (`TRACEBENCH_ALLOW_LOOPBACK_TARGETS=false`), `localhost` / `127.0.0.1` targets are blocked for security.

When you **run TraceBench locally** (`uvicorn` + `npm run dev`), there are **no cold starts**, your **SQLite database persists** on disk across restarts, and you can benchmark **both local (`localhost` / `127.0.0.1`) and safe external APIs**.

---

## Verification

Run the backend tests from `backend/`:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Run the security & encryption test suite specifically:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m unittest tests.test_security_fixes -v
```

Run frontend build & lint checks from `frontend/`:

```powershell
npm run build
npm run lint
```

---

## Project Structure

```text
Caddyfile                    TLS reverse proxy configuration for production
.env.production.example      Production environment variable template
backend/
  app/
    auth/                    Google OIDC + PKCE and server-side session management
    db/                      SQLite schema, Fernet field encryption, and repository
    engine/                  SSRF-guarded executor, connection pinning, and metrics
    schemas/                 Pydantic request/response models and byte/rate limits
    services/                Run lifecycle, cancellation, and redacted logging
    config.py                Environment configuration and fail-closed startup checks
    main.py                  FastAPI routes, CORS/CSRF/security-header middleware
  tests/                     Security, encryption, API, executor, and lifecycle tests
  dev_target.py              Local target service for development
frontend/
  src/
    components/              Landing page sections
    pages/                   Workspace (with mode toggle & issue reporting) and RunDetails
docs/
  screenshots/               Workspace and run analytics screenshots
```

---

## Security Fixtures & Operational Safeguards

The following limits and controls are intentionally enforced as security patches to prevent misuse, DDoS amplification, SSRF, and loophole exploitation:

- **Anti-DDoS External Limits:** External targets are capped at `100` total requests and `10` simultaneous connections per run (`TRACEBENCH_MAX_EXTERNAL_REQUESTS`, `TRACEBENCH_MAX_EXTERNAL_CONCURRENCY`), alongside a `20,000` requests/24h per-user quota (`TRACEBENCH_USER_DAILY_REQUEST_QUOTA`) and a single active run per backend process.
- **High-Risk Target & Loophole Blocking:** While any safe public domain is permitted (unless restricted via `TRACEBENCH_ALLOWED_DOMAINS`), private/link-local/metadata IPs, raw external IP literals, `.gov`/`.mil` domains, banking/financial domains, IP-tracking/shortener/tunnel domains, and password-reset/auth-sensitive URLs are blocked.
- **Header & Redirect Hardening:** `Host`-overwriting and routing headers (`Host`, `X-Forwarded-Host`, `Forwarded`, etc.) are rejected/stripped, redirects are disabled, and `PinnedAsyncHTTPTransport` pins connections to validated IPs.
- **Data Minimization & Encryption:** Request samples are persisted only after successful completion (failed/cancelled runs retain summary metadata only). User PII and error reports are encrypted at rest with Fernet (`TRACEBENCH_DB_ENCRYPTION_KEY`), and `google_sub` is stored as an HMAC-SHA256 blind index.
