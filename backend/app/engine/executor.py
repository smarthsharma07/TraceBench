
import asyncio
import time

import httpx

from app.engine.models import RequestSample
from app.engine.metrics import calculate_metrics

from app.db.run_repository import (
    create_run,
    mark_run_started,
    complete_run,
    mark_run_failed,
)

from app.schemas.run import RunConfig


# --------------------------------------------------
# SECURITY: Development-stage destination restriction
# --------------------------------------------------

def validate_target(config: RunConfig) -> None:
    """
    During development, allow only loopback destinations.
    External target support will require additional safeguards.
    """

    allowed_hosts = {
        "127.0.0.1",
        "localhost",
        "::1",
    }

    if not config.target_url.host:
        raise ValueError("Target URL must include a valid host.")

    host = config.target_url.host.lower()

    if host not in allowed_hosts:
        raise ValueError(
            "Development mode only permits localhost targets."
        )


# --------------------------------------------------
# ASYNC WORKER
# --------------------------------------------------

async def worker(
    queue: asyncio.Queue[int | None],
    client: httpx.AsyncClient,
    samples: list[RequestSample],
    run_started_at: float,
    config: RunConfig,
) -> None:

    while True:

        job_id = await queue.get()

        try:

            # Shutdown signal
            if job_id is None:
                return

            request_started_at = time.perf_counter()

            started_offset_ms = (
                request_started_at - run_started_at
            ) * 1000

            status_code = None
            error_type = None

            try:

                response = await client.request(
                    method=config.method.value,
                    url=str(config.target_url),
                    headers=config.headers or None,
                    json=config.body,
                )

                status_code = response.status_code

                if 200 <= status_code < 300:
                    outcome = "success"
                else:
                    outcome = "http_error"

            except httpx.TimeoutException as exc:

                outcome = "timeout"
                error_type = type(exc).__name__

            except httpx.RequestError as exc:

                outcome = "network_error"
                error_type = type(exc).__name__

            latency_ms = (
                time.perf_counter() - request_started_at
            ) * 1000

            sample = RequestSample(
                sequence_number=job_id,
                started_offset_ms=started_offset_ms,
                latency_ms=latency_ms,
                status_code=status_code,
                outcome=outcome,
                error_type=error_type,
            )

            samples.append(sample)

        finally:
            # Every retrieved queue item must be acknowledged.
            queue.task_done()


# --------------------------------------------------
# JOB PRODUCER
# --------------------------------------------------

async def produce_jobs(
    queue: asyncio.Queue[int | None],
    total_requests: int,
    worker_count: int,
) -> None:

    # Generate request jobs.
    for job_id in range(1, total_requests + 1):
        await queue.put(job_id)

    # Wait until every request has been processed.
    await queue.join()

    # Gracefully terminate workers.
    for _ in range(worker_count):
        await queue.put(None)


# --------------------------------------------------
# EXECUTION ENGINE
# --------------------------------------------------

async def execute_workload(
    config: RunConfig,
):
    """
    Execute an HTTP workload using a bounded async worker pool.

    Returns:
        samples, metrics, duration_ms
    """

    validate_target(config)

    total_requests = config.total_requests
    concurrency = config.concurrency

    queue_capacity = concurrency * 2

    queue: asyncio.Queue[int | None] = asyncio.Queue(
        maxsize=queue_capacity
    )

    samples: list[RequestSample] = []

    limits = httpx.Limits(
        max_connections=concurrency,
        max_keepalive_connections=concurrency,
    )

    async with httpx.AsyncClient(
        timeout=config.timeout_seconds,
        limits=limits,
        follow_redirects=False,
        trust_env=False,
    ) as client:

        run_started_at = time.perf_counter()

        # TaskGroup supervises all workers and the producer.
        # An unexpected worker exception cancels the group
        # instead of leaving queue.join() waiting indefinitely.

        async with asyncio.TaskGroup() as task_group:

            for _ in range(concurrency):

                task_group.create_task(
                    worker(
                        queue=queue,
                        client=client,
                        samples=samples,
                        run_started_at=run_started_at,
                        config=config,
                    )
                )

            task_group.create_task(
                produce_jobs(
                    queue=queue,
                    total_requests=total_requests,
                    worker_count=concurrency,
                )
            )

        run_finished_at = time.perf_counter()

    duration_ms = (
        run_finished_at - run_started_at
    ) * 1000

    # Deterministic sample ordering.
    samples.sort(
        key=lambda sample: sample.sequence_number
    )

    metrics = calculate_metrics(
        samples=samples,
        duration_ms=duration_ms,
    )

    return samples, metrics, duration_ms


# --------------------------------------------------
# RUN ORCHESTRATION
# --------------------------------------------------

async def main():

    # Example configuration.
    # Eventually this will come directly from the API.

    config = RunConfig(
        target_url="http://127.0.0.1:9000/api/test",
        method="GET",
        total_requests=100,
        concurrency=10,
        timeout_seconds=5,
        authorized_target=True,
    )

    # Validate before creating a database record.
    validate_target(config)

    # Register the run.
    run_id = create_run(config)

    print(f"Created run: {run_id}")

    mark_run_started(run_id)

    execution_started_at = time.perf_counter()

    try:

        samples, metrics, duration_ms = await execute_workload(
            config
        )

        # Persist the summary and samples transactionally.
        complete_run(
            run_id=run_id,
            metrics=metrics,
            samples=samples,
            duration_ms=duration_ms,
        )

    except Exception:

        failed_duration_ms = (
            time.perf_counter() - execution_started_at
        ) * 1000

        mark_run_failed(
            run_id=run_id,
            duration_ms=failed_duration_ms,
        )

        raise

    # --------------------------------------------------
    # FINAL REPORT
    # --------------------------------------------------

    print("\n========== TRACEBENCH RUN ==========")

    print(f"Run ID:          {run_id}")
    print(f"Status:          completed")

    print(f"\nTotal completed: {metrics.completed_count}")
    print(f"Successful:      {metrics.success_count}")
    print(f"Failed:          {metrics.failure_count}")
    print(f"Timeouts:        {metrics.timeout_count}")

    print(f"\nDuration:        {duration_ms:.2f} ms")

    print(
        f"Average latency: "
        f"{metrics.avg_latency_ms:.2f} ms"
        if metrics.avg_latency_ms is not None
        else "Average latency: N/A"
    )

    print(
        f"P50 latency:     {metrics.p50_ms:.2f} ms"
        if metrics.p50_ms is not None else "P50 latency: N/A"
    )

    print(
        f"P95 latency:     {metrics.p95_ms:.2f} ms"
        if metrics.p95_ms is not None else "P95 latency: N/A"
    )

    print(
        f"P99 latency:     {metrics.p99_ms:.2f} ms"
        if metrics.p99_ms is not None else "P99 latency: N/A"
    )

    print(f"\nThroughput:      {metrics.throughput_rps:.2f} req/s")
    print(f"Error rate:      {metrics.error_rate:.2f}%")

    print("\nFirst five request samples:")

    for sample in samples[:5]:
        print(sample)

    print("\nResults successfully persisted to SQLite!")


if __name__ == "__main__":
    asyncio.run(main())
