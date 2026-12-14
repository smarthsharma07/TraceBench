from dataclasses import dataclass
from statistics import fmean

from app.engine.models import RequestSample

@dataclass(frozen=True, slots=True)
class RunMetrics:
    completed_count: int
    success_count: int
    failure_count: int
    timeout_count: int

    avg_latency_ms: float | None
    p50_ms: float | None
    p95_ms: float | None
    p99_ms: float | None

    throughput_rps: float
    error_rate: float

def calculate_percentile(
    sorted_values: list[float],
    percentile: float
) -> float:

    if not sorted_values:
        return 0.0

    if not 0 <= percentile <= 1:
        raise ValueError("Percentile must be between 0 and 1")

    position = (len(sorted_values) - 1) * percentile

    lower_index = int(position)
    upper_index = min(lower_index + 1, len(sorted_values) - 1)

    fraction = position - lower_index

    lower_value = sorted_values[lower_index]
    upper_value = sorted_values[upper_index]

    return lower_value + (
        (upper_value - lower_value) * fraction
    )

def calculate_metrics(
    samples: list[RequestSample],
    duration_ms: float
) -> RunMetrics:

    if duration_ms <= 0:
        raise ValueError("Duration must be positive")

    if not samples:
        return RunMetrics(
            completed_count=0,
            success_count=0,
            failure_count=0,
            timeout_count=0,
            avg_latency_ms=None,
            p50_ms=None,
            p95_ms=None,
            p99_ms=None,
            throughput_rps=0.0,
            error_rate=0.0,
        )

    completed_count = len(samples)

    success_count = sum(
        sample.outcome == "success"
        for sample in samples
    )

    timeout_count = sum(
        sample.outcome == "timeout"
        for sample in samples
    )

    failure_count = completed_count - success_count

    latencies = sorted(
        sample.latency_ms for sample in samples
    )

    avg_latency = fmean(latencies)

    throughput = completed_count / (duration_ms / 1000)

    error_rate = (
        failure_count / completed_count
    ) * 100

    return RunMetrics(
        completed_count=completed_count,
        success_count=success_count,
        failure_count=failure_count,
        timeout_count=timeout_count,

        avg_latency_ms=avg_latency,
        p50_ms=calculate_percentile(latencies, 0.50),
        p95_ms=calculate_percentile(latencies, 0.95),
        p99_ms=calculate_percentile(latencies, 0.99),

        throughput_rps=throughput,
        error_rate=error_rate,
    )