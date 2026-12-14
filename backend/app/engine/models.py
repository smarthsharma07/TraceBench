from dataclasses import dataclass
from typing import Literal

RequestOutcome = Literal[
    "success",
    "http_error",
    "timeout",
    "network_error"
]

@dataclass(frozen=True, slots=True)
class RequestSample:
    sequence_number: int
    started_offset_ms: float
    latency_ms: float
    status_code: int | None
    outcome: RequestOutcome
    error_type: str | None = None