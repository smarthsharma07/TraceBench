
import asyncio
import ipaddress
import socket
import time

import httpx

from app.config import settings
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
# SECURITY: SSRF & DNS-rebinding protection
# --------------------------------------------------

class ResponseTooLargeError(httpx.RequestError):
    """Raised when a target response exceeds the configured byte limit."""


BLOCKED_GOV_TLDS = (".gov", ".mil")
BLOCKED_FINANCIAL_KEYWORDS = (
    "bank",
    "banking",
    "chase",
    "wellsfargo",
    "bankofamerica",
    "citibank",
    "hsbc",
    "barclays",
    "paypal",
    "stripe",
    "venmo",
    "robinhood",
    "coinbase",
    "binance",
    "visa",
    "mastercard",
    "amex",
    "fintech",
)
BLOCKED_TRACKER_DOMAINS = (
    "iplogger.org",
    "grabify.link",
    "bit.ly",
    "tinyurl.com",
    "canarytokens.com",
    "interact.sh",
    "oastify.com",
    "burpcollaborator.net",
    "ngrok.io",
    "ngrok-free.app",
)
SENSITIVE_PATH_PATTERNS = (
    "password",
    "reset-password",
    "forgot-password",
    "passwd",
    "reset_token",
    "magic-link",
    "verify-email",
    "2fa",
    "otp",
    "token=",
)


def _is_raw_ip(host: str) -> bool:
    try:
        ipaddress.ip_address(host)
        return True
    except ValueError:
        return False


def _validate_target_policy(config: RunConfig, host: str) -> None:
    is_loopback_host = host in {"127.0.0.1", "localhost", "::1"}
    if is_loopback_host:
        if not settings.allow_loopback_targets:
            raise ValueError("Loopback targets are disabled by server policy.")
        return

    if not settings.allow_external_targets:
        raise ValueError("External targets are disabled by server policy.")

    if _is_raw_ip(host):
        raise ValueError("Direct IP addresses are not permitted for external targets.")

    labels = host.split(".")
    if any(f".{lbl}" in BLOCKED_GOV_TLDS for lbl in labels[-2:]):
        raise ValueError("Government and military domains are not permitted.")

    if any(keyword in host for keyword in BLOCKED_FINANCIAL_KEYWORDS) or host.endswith(".bank"):
        raise ValueError("Banking and financial domains are not permitted.")

    if any(host == d or host.endswith(f".{d}") for d in BLOCKED_TRACKER_DOMAINS):
        raise ValueError("IP-tracking, shortener, and tunnel domains are not permitted.")

    full_path_and_query = f"{config.target_url.path or ''}?{config.target_url.query or ''}".lower()
    if any(pattern in full_path_and_query for pattern in SENSITIVE_PATH_PATTERNS):
        raise ValueError("Password-reset and authentication-sensitive URLs are not permitted.")

    if settings.allowed_external_domains and host not in settings.allowed_external_domains:
        raise ValueError(
            f"Target host '{host}' is not in the allowed external domain list."
        )


def _is_ip_allowed(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped

    if ip.is_loopback:
        return settings.allow_loopback_targets

    if (
        ip.is_private
        or ip.is_link_local
        or ip.is_multicast
        or ip.is_reserved
        or ip.is_unspecified
    ):
        return False

    return settings.allow_external_targets


def validate_target(config: RunConfig) -> list[str]:
    """
    Resolve and validate the target host against the network policy.
    Returns a deduplicated list of validated IP addresses for connection pinning.
    """
    if not config.target_url.host:
        raise ValueError("Target URL must include a valid host.")

    host = config.target_url.host.lower()
    if host.startswith("[") and host.endswith("]"):
        host = host[1:-1]

    _validate_target_policy(config, host)

    port = config.target_url.port or (
        443 if config.target_url.scheme == "https" else 80
    )

    try:
        resolved_addresses = socket.getaddrinfo(
            host,
            port,
            type=socket.SOCK_STREAM,
        )
    except OSError as exc:
        raise ValueError(f"Could not resolve target host: {host}") from exc

    pinned_ips: list[str] = []
    seen: set[str] = set()

    for result in resolved_addresses:
        raw_ip = result[4][0]
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise ValueError("Target resolved to an invalid IP address.") from exc

        if not _is_ip_allowed(ip_obj):
            raise ValueError(
                f"Target IP {ip_obj} is not permitted by network policy."
            )

        ip_str = str(ip_obj)
        if ip_str not in seen:
            seen.add(ip_str)
            pinned_ips.append(ip_str)

    if not pinned_ips:
        raise ValueError("Target host did not resolve to any valid IP addresses.")

    return pinned_ips


class PinnedAsyncHTTPTransport(httpx.AsyncHTTPTransport):
    """
    HTTPX transport that pins TCP connections to a pre-validated IP address
    while preserving the original Host header and TLS SNI hostname.
    """

    def __init__(
        self,
        pinned_ip: str,
        original_host: str,
        original_port: int | None = None,
        **kwargs,
    ) -> None:
        super().__init__(**kwargs)
        self.pinned_ip = pinned_ip
        self.original_host = original_host
        self.original_port = original_port

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        host_header = (
            f"{self.original_host}:{self.original_port}"
            if self.original_port is not None
            else self.original_host
        )
        # Always enforce the validated Host header and strip routing overrides.
        for forbidden in ("host", "x-forwarded-host", "x-host", "x-original-url", "x-rewrite-url", "forwarded"):
            if forbidden in request.headers:
                del request.headers[forbidden]
        request.headers["Host"] = host_header

        request.extensions["sni_hostname"] = self.original_host
        request.url = request.url.copy_with(host=self.pinned_ip)
        return await super().handle_async_request(request)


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

                async with client.stream(
                    method=config.method.value,
                    url=str(config.target_url),
                    headers=config.headers or None,
                    json=config.body,
                ) as response:
                    bytes_read = 0
                    async for chunk in response.aiter_bytes():
                        bytes_read += len(chunk)
                        if bytes_read > settings.max_response_bytes:
                            raise ResponseTooLargeError(
                                "Response exceeded maximum allowed size.",
                                request=response.request,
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

    pinned_ips = validate_target(config)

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

    original_host = (config.target_url.host or "").lower()
    if original_host.startswith("[") and original_host.endswith("]"):
        original_host = original_host[1:-1]

    transport = PinnedAsyncHTTPTransport(
        pinned_ip=pinned_ips[0],
        original_host=original_host,
        original_port=config.target_url.port,
        limits=limits,
    )

    async with httpx.AsyncClient(
        timeout=config.timeout_seconds,
        limits=limits,
        transport=transport,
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
