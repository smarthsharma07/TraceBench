
from uuid import uuid4
from datetime import datetime, timezone

from app.db.database import get_connection
from app.schemas.run import RunConfig
from app.engine.models import RequestSample
from app.engine.metrics import RunMetrics


def create_run(config: RunConfig, user_id: str | None = None) -> str:
    """
    Create a new run record in SQLite.
    Returns the generated run UUID.
    """

    run_id = str(uuid4())

    created_at = datetime.now(timezone.utc).isoformat()

    # Persist only a sanitized target label.
    url = config.target_url
    host = url.host

    if ":" in host:
        host = f"[{host}]"

    if url.port is not None:
        host = f"{host}:{url.port}"

    target_label = f"{url.scheme}://{host}"

    with get_connection() as connection:

        connection.execute(
            """
            INSERT INTO runs (
                id,
                user_id,
                status,
                target_label,
                method,
                total_requests,
                concurrency,
                timeout_seconds,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
                user_id,
                "queued",
                target_label,
                config.method.value,
                config.total_requests,
                config.concurrency,
                config.timeout_seconds,
                created_at,
            ),
        )

    return run_id


def mark_run_started(run_id: str) -> None:
    """
    Transition a queued run into running state.
    """

    started_at = datetime.now(timezone.utc).isoformat()

    with get_connection() as connection:

        cursor = connection.execute(
            """
            UPDATE runs
            SET status = ?,
                started_at = ?
            WHERE id = ?
              AND status = ?
            """,
            (
                "running",
                started_at,
                run_id,
                "queued",
            ),
        )

        if cursor.rowcount != 1:
            raise ValueError(
                "Run does not exist or is not in queued state"
            )


def complete_run(
    run_id: str,
    metrics: RunMetrics,
    samples: list[RequestSample],
    duration_ms: float,
) -> None:
    """
    Atomically persist the final run metrics and request samples.
    Only a running run can be completed.
    """

    if duration_ms <= 0:
        raise ValueError("Duration must be positive")

    if len(samples) != metrics.completed_count:
        raise ValueError("Sample count does not match metrics")

    actual_success = sum(
        sample.outcome == "success" for sample in samples
    )

    actual_timeouts = sum(
        sample.outcome == "timeout" for sample in samples
    )

    if actual_success != metrics.success_count:
        raise ValueError("Success count mismatch")

    if actual_timeouts != metrics.timeout_count:
        raise ValueError("Timeout count mismatch")

    finished_at = datetime.now(timezone.utc).isoformat()

    with get_connection() as connection:

        # Update the parent run record.
        cursor = connection.execute(
            """
            UPDATE runs
            SET status = ?,
                finished_at = ?,
                duration_ms = ?,
                completed_count = ?,
                success_count = ?,
                failure_count = ?,
                timeout_count = ?,
                avg_latency_ms = ?,
                p50_ms = ?,
                p95_ms = ?,
                p99_ms = ?,
                throughput_rps = ?,
                error_rate = ?
            WHERE id = ?
              AND status = ?
            """,
            (
                "completed",
                finished_at,
                duration_ms,
                metrics.completed_count,
                metrics.success_count,
                metrics.failure_count,
                metrics.timeout_count,
                metrics.avg_latency_ms,
                metrics.p50_ms,
                metrics.p95_ms,
                metrics.p99_ms,
                metrics.throughput_rps,
                metrics.error_rate,
                run_id,
                "running",
            ),
        )

        if cursor.rowcount != 1:
            raise ValueError(
                "Run does not exist or is not running"
            )

        # Insert all request measurements in one batch.
        connection.executemany(
            """
            INSERT INTO request_samples (
                run_id,
                sequence_number,
                started_offset_ms,
                latency_ms,
                status_code,
                outcome,
                error_type
            )
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    run_id,
                    sample.sequence_number,
                    sample.started_offset_ms,
                    sample.latency_ms,
                    sample.status_code,
                    sample.outcome,
                    sample.error_type,
                )
                for sample in samples
            ],
        )
def mark_run_failed(run_id: str, duration_ms: float) -> None:
    """
    Mark a running experiment as failed.
    """

    finished_at = datetime.now(timezone.utc).isoformat()

    with get_connection() as connection:

        cursor = connection.execute(
            """
            UPDATE runs
            SET status = ?,
                finished_at = ?,
                duration_ms = ?
            WHERE id = ?
              AND status = ?
            """,
            (
                "failed",
                finished_at,
                duration_ms,
                run_id,
                "running",
            ),
        )

        if cursor.rowcount != 1:
            raise ValueError(
                "Run does not exist or is not running"
            )


def mark_run_cancelled(run_id: str, duration_ms: float) -> None:
    """
    Mark an active run as cancelled.
    """

    finished_at = datetime.now(timezone.utc).isoformat()

    with get_connection() as connection:

        cursor = connection.execute(
            """
            UPDATE runs
            SET status = ?,
                finished_at = ?,
                duration_ms = ?
            WHERE id = ?
              AND status = ?
            """,
            (
                "cancelled",
                finished_at,
                duration_ms,
                run_id,
                "running",
            ),
        )

        if cursor.rowcount != 1:
            raise ValueError(
                "Run does not exist or is not running"
            )

def get_run(run_id: str, user_id: str | None = None) -> dict | None:
    """
    Retrieve a single run by its UUID, optionally scoped to a user.
    """

    with get_connection() as connection:
        if user_id is not None:
            row = connection.execute(
                """
                SELECT *
                FROM runs
                WHERE id = ? AND user_id = ?
                """,
                (run_id, user_id),
            ).fetchone()
        else:
            row = connection.execute(
                """
                SELECT *
                FROM runs
                WHERE id = ?
                """,
                (run_id,),
            ).fetchone()

    return dict(row) if row is not None else None


def list_runs(
    limit: int = 20,
    offset: int = 0,
    user_id: str | None = None,
) -> list[dict]:
    """
    Retrieve paginated run history.
    Newest runs appear first.
    """

    if not 1 <= limit <= 100:
        raise ValueError("Limit must be between 1 and 100")

    if offset < 0:
        raise ValueError("Offset cannot be negative")

    with get_connection() as connection:
        if user_id is not None:
            rows = connection.execute(
                """
                SELECT *
                FROM runs
                WHERE user_id = ?
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                OFFSET ?
                """,
                (user_id, limit, offset),
            ).fetchall()
        else:
            rows = connection.execute(
                """
                SELECT *
                FROM runs
                ORDER BY created_at DESC, id DESC
                LIMIT ?
                OFFSET ?
                """,
                (limit, offset),
            ).fetchall()

    return [dict(row) for row in rows]


def get_user_daily_request_count(user_id: str) -> int:
    """
    Return the total number of requests scheduled by this user in the last 24 hours.
    """
    cutoff = datetime.fromtimestamp(
        datetime.now(timezone.utc).timestamp() - 86400,
        tz=timezone.utc,
    ).isoformat()

    with get_connection() as connection:
        row = connection.execute(
            """
            SELECT COALESCE(SUM(total_requests), 0) AS total
            FROM runs
            WHERE user_id = ? AND created_at >= ?
            """,
            (user_id, cutoff),
        ).fetchone()

    return int(row["total"]) if row is not None else 0

def get_run_samples(
    run_id: str,
    limit: int = 100,
    offset: int = 0,
) -> list[dict]:

    if not 1 <= limit <= 1000:
        raise ValueError("Limit must be between 1 and 1000")

    if offset < 0:
        raise ValueError("Offset cannot be negative")

    with get_connection() as connection:

        rows = connection.execute(
            """
            SELECT
                sequence_number,
                started_offset_ms,
                latency_ms,
                status_code,
                outcome,
                error_type
            FROM request_samples
            WHERE run_id = ?
            ORDER BY sequence_number ASC
            LIMIT ?
            OFFSET ?
            """,
            (run_id, limit, offset),
        ).fetchall()

    return [dict(row) for row in rows]


def recover_interrupted_runs() -> int:
    """
    Mark queued/running experiments from a previous
    application process as failed.

    Returns the number of recovered runs.
    """

    now = datetime.now(timezone.utc)
    finished_at = now.isoformat()

    with get_connection() as connection:

        interrupted_runs = connection.execute(
            """
            SELECT id, started_at
            FROM runs
            WHERE status IN ('queued', 'running')
            """
        ).fetchall()

        recovered_count = 0

        for run in interrupted_runs:

            duration_ms = None

            if run["started_at"] is not None:

                try:

                    started_at = datetime.fromisoformat(
                        run["started_at"]
                    )

                    if started_at.tzinfo is None:
                        started_at = started_at.replace(
                            tzinfo=timezone.utc
                        )

                    duration_ms = max(
                        0.0,
                        (now - started_at).total_seconds() * 1000,
                    )

                except ValueError:
                    duration_ms = None

            cursor = connection.execute(
                """
                UPDATE runs
                SET status = ?,
                    finished_at = ?,
                    duration_ms = ?
                WHERE id = ?
                  AND status IN ('queued', 'running')
                """,
                (
                    "failed",
                    finished_at,
                    duration_ms,
                    run["id"],
                ),
            )

            recovered_count += cursor.rowcount

    return recovered_count
