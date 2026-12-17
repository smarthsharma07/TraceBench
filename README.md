# TraceBench

TraceBench is a local-first API performance laboratory for running small, controlled HTTP experiments against services on your own machine. It records request-level timings, persists run summaries and samples in SQLite, and presents the results in a dashboard and per-run analytics page.

> **V1 target scope:** TraceBench only accepts `localhost`, `127.0.0.1`, and `::1` targets. External API testing is not supported. Keep the API bound to loopback; do not expose this development application to a network.

## Features

- Configure HTTP method, request count, concurrency, and per-request timeout.
- Execute asynchronous workloads with a bounded worker pool.
- Track run lifecycle, request outcomes, and cancellation.
- Persist completed run metrics and request samples in SQLite.
- Review run history, paginated request samples, and per-run charts:
  latency timeline, latency distribution, outcome/status-code breakdown,
  and request-start throughput.
- Poll active run status from the workspace.

## Screenshots

![TraceBench workspace dashboard](./docs/screenshots/workspace.png)

![TraceBench run details and analytics](./docs/screenshots/run-details.png)

## Architecture

```text
Browser (React / Vite)
  ├─ Workspace and run analytics
  └─ /api requests ── Vite proxy ──> FastAPI (127.0.0.1:8000)
                                      ├─ RunManager / asyncio tasks
                                      ├─ HTTPX bounded async worker pool
                                      └─ SQLite run and sample repository

Local test target (127.0.0.1:9000) <── HTTP requests from the executor
```

The frontend uses React, TypeScript, React Router, and Recharts. The backend
uses FastAPI, Pydantic, HTTPX, asyncio, and SQLite. A small sample target is
provided in `backend/dev_target.py`.

### Execution lifecycle

1. The API validates the experiment configuration and accepts only loopback
   target hosts.
2. The run is stored and marked `running`; the API returns its run ID.
3. `RunManager` schedules an asynchronous execution task. A bounded queue and
   worker pool keep request concurrency within the configured limit.
4. Each request records its sequence, start offset, latency, HTTP status, and
   outcome (`success`, `http_error`, `timeout`, or `network_error`).
5. On successful completion, summary metrics and all request samples are
   committed in one SQLite transaction. Failed and cancelled runs retain
   their terminal summary state but do not expose partial samples.
6. The workspace polls active status. The analytics page reads persisted
   samples after they are available.

Redirects are not followed. The HTTP client does not inherit environment proxy
settings. Only one active experiment is supported per backend process.

### Metrics

- A request is successful when its response status is 2xx. Other HTTP statuses
  are `http_error`; HTTP timeouts and other HTTPX request errors are recorded
  separately.
- Average latency is the arithmetic mean of completed request latencies.
- P50, P95, and P99 use linear interpolation over sorted request latencies at
  position `(sample_count - 1) × percentile`.
- Run throughput is completed requests divided by total execution duration in
  seconds.
- Error rate is failed requests divided by completed requests. The failure
  count includes HTTP errors, timeouts, and network errors.
- The analytics chart’s request-start throughput groups actual samples by
  their `started_offset_ms` into one-second intervals. It is not a
  server-side processing metric.

## Requirements

- Python 3.11 or newer.
- Node.js 20.19+ or 22.12+ (required by the Vite version in
  `frontend/package-lock.json`).
- npm.

## Installation

From the repository root, create and activate a Python environment, then
install backend dependencies:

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

## Run the three local services

Open three terminals from the repository root.

**1. TraceBench API**

```powershell
.\.venv\Scripts\Activate.ps1
Set-Location backend
python -m uvicorn app.main:app --host 127.0.0.1 --port 8000
```

**2. Sample target API**

```powershell
.\.venv\Scripts\Activate.ps1
Set-Location backend
python -m uvicorn dev_target:app --host 127.0.0.1 --port 9000
```

The sample target has `GET /api/test` and a five-second `GET /api/slow`
endpoint for local experiments.

**3. TraceBench frontend**

```powershell
Set-Location frontend
npm run dev -- --host 127.0.0.1 --port 5173
```

Open <http://127.0.0.1:5173>. Vite forwards `/api` requests to the local
backend at `127.0.0.1:8000`. The backend stores its SQLite database at
`backend/data/tracebench.db` by default; set `TRACEBENCH_DB_PATH` to use a
different local database file.

## Example experiment

The workspace form requires confirmation that you are authorized to test the
target. A matching request configuration for the included sample service is:

```json
{
  "target_url": "http://127.0.0.1:9000/api/test",
  "method": "GET",
  "total_requests": 100,
  "concurrency": 10,
  "timeout_seconds": 5,
  "authorized_target": true
}
```

The backend also accepts optional request headers and a JSON body. These are
used for the in-memory request only; run history stores a sanitized target
label and does not return credentials or request headers.

## Verification

Run the backend tests from the repository root:

```powershell
Set-Location backend
..\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Run frontend checks from `frontend`:

```powershell
npm run build
npm run lint
```

## Project structure

```text
backend/
  app/
    db/          SQLite schema, connections, and repository
    engine/      HTTP execution, request samples, and metrics
    schemas/     API request and response models
    services/    Run lifecycle and cancellation manager
  tests/         API, executor, metrics, persistence, and lifecycle tests
  dev_target.py  Local target service for development
frontend/
  src/
    components/  Landing page sections
    pages/       Workspace and run analytics pages
docs/
  screenshots/   Workspace and run analytics screenshots
```

## Current limitations

- **Loopback targets only.** `localhost`, `127.0.0.1`, and `::1` are the only
  accepted target hosts. External API support is intentionally unavailable.
- Only one active experiment is allowed per API process.
- Request samples are persisted after successful run completion. Failed and
  cancelled runs do not have partial sample timelines or histograms.
- The run-history endpoint and dashboard currently load at most the newest
  100 runs.
- The application has no user authentication or multi-user access controls.
  Keep all services bound to loopback and use only on a trusted local machine.
