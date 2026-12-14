
from uuid import uuid4
from datetime import datetime, timezone

from app.db.database import get_connection
from app.schemas.run import RunConfig
from app.engine.models import RequestSample
from app.engine.metrics import RunMetrics
from datetime import datetime, timezone 


def create_run(config: RunConfig) -> str:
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
                status,
                target_label,
                method,
                total_requests,
                concurrency,
                timeout_seconds,
                created_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                run_id,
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