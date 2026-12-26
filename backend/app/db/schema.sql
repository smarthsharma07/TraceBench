CREATE TABLE IF NOT EXISTS users (

    id TEXT PRIMARY KEY,

    google_sub TEXT UNIQUE NOT NULL,

    email TEXT NOT NULL,

    name TEXT,

    picture TEXT,

    created_at TEXT NOT NULL

);


CREATE TABLE IF NOT EXISTS sessions (

    id TEXT PRIMARY KEY,

    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,

    created_at TEXT NOT NULL,

    expires_at TEXT NOT NULL,

    revoked_at TEXT

);


CREATE INDEX IF NOT EXISTS idx_sessions_user_id
ON sessions(user_id);


CREATE TABLE IF NOT EXISTS runs (

    id TEXT PRIMARY KEY,

    user_id TEXT REFERENCES users(id),

    status TEXT NOT NULL DEFAULT 'queued'
        CHECK (
            status IN (
                'queued',
                'running',
                'completed',
                'failed',
                'cancelled'
            )
        ),

    target_label TEXT NOT NULL,

    method TEXT NOT NULL
        CHECK (
            method IN (
                'GET', 'POST', 'PUT',
                'PATCH', 'DELETE', 'HEAD', 'OPTIONS'
            )
        ),

    total_requests INTEGER NOT NULL
        CHECK (total_requests > 0 AND total_requests <= 5000),

    concurrency INTEGER NOT NULL
        CHECK (
            concurrency > 0
            AND concurrency <= 50
            AND concurrency <= total_requests
        ),

    timeout_seconds REAL NOT NULL
        CHECK (timeout_seconds > 0 AND timeout_seconds <= 30),

    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,

    duration_ms REAL,

    completed_count INTEGER NOT NULL DEFAULT 0,
    success_count INTEGER NOT NULL DEFAULT 0,
    failure_count INTEGER NOT NULL DEFAULT 0,
    timeout_count INTEGER NOT NULL DEFAULT 0,

    avg_latency_ms REAL,
    p50_ms REAL,
    p95_ms REAL,
    p99_ms REAL,

    throughput_rps REAL,
    error_rate REAL,

    CHECK (completed_count <= total_requests),
    CHECK (success_count + failure_count = completed_count),
    CHECK (timeout_count <= failure_count)

);


CREATE TABLE IF NOT EXISTS request_samples (

    id INTEGER PRIMARY KEY AUTOINCREMENT,

    run_id TEXT NOT NULL,

    sequence_number INTEGER NOT NULL,

    started_offset_ms REAL NOT NULL,
    latency_ms REAL NOT NULL,

    status_code INTEGER,

    outcome TEXT NOT NULL
        CHECK (
            outcome IN (
                'success',
                'http_error',
                'timeout',
                'network_error'
            )
        ),

    error_type TEXT,

    FOREIGN KEY (run_id)
        REFERENCES runs(id)
        ON DELETE CASCADE,

    UNIQUE (run_id, sequence_number)

);


CREATE INDEX IF NOT EXISTS idx_samples_run_id
ON request_samples(run_id);


CREATE TABLE IF NOT EXISTS error_reports (

    id TEXT PRIMARY KEY,

    user_id TEXT REFERENCES users(id) ON DELETE SET NULL,

    run_id TEXT,

    user_message TEXT NOT NULL,

    safe_summary TEXT NOT NULL,

    created_at TEXT NOT NULL

);


CREATE INDEX IF NOT EXISTS idx_runs_created_at
ON runs(created_at);