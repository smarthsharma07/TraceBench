
import json
from enum import Enum
from typing import Any, Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    HttpUrl,
    field_validator,
    model_validator,
)

from app.config import settings


FORBIDDEN_REQUEST_HEADERS = {
    "host",
    "x-forwarded-host",
    "x-host",
    "x-original-url",
    "x-rewrite-url",
    "forwarded",
    "proxy-authorization",
    "connection",
    "transfer-encoding",
    "te",
}


class HttpMethod(str, Enum):
    GET = "GET"
    POST = "POST"
    PUT = "PUT"
    PATCH = "PATCH"
    DELETE = "DELETE"
    HEAD = "HEAD"
    OPTIONS = "OPTIONS"


class RunConfig(BaseModel):

    model_config = ConfigDict(extra="forbid")

    target_url: HttpUrl

    method: HttpMethod = HttpMethod.GET

    headers: dict[str, str] = Field(
        default_factory=dict,
        max_length=30
    )

    body: dict[str, Any] | None = None

    total_requests: int = Field(
        default=100,
        ge=1,
        le=5000
    )

    concurrency: int = Field(
        default=10,
        ge=1,
        le=50
    )

    timeout_seconds: float = Field(
        default=10.0,
        gt=0,
        le=30
    )

    authorized_target: Literal[True]

    @field_validator("target_url")
    @classmethod
    def reject_url_credentials(cls, value: HttpUrl) -> HttpUrl:

        if value.username is not None or value.password is not None:
            raise ValueError("Credentials in URLs are not allowed")

        return value

    @field_validator("headers")
    @classmethod
    def validate_header_bytes(cls, value: dict[str, str]) -> dict[str, str]:
        for key in value:
            if key.strip().lower() in FORBIDDEN_REQUEST_HEADERS:
                raise ValueError(
                    f"Header '{key}' is not permitted because it can override routing or Host"
                )
        total_bytes = sum(
            len(k.encode("utf-8")) + len(v.encode("utf-8"))
            for k, v in value.items()
        )
        if total_bytes > settings.max_header_bytes:
            raise ValueError(
                f"Headers exceed maximum size of {settings.max_header_bytes} bytes"
            )
        return value

    @field_validator("body")
    @classmethod
    def validate_body_bytes(cls, value: dict[str, Any] | None) -> dict[str, Any] | None:
        if value is None:
            return value
        encoded = json.dumps(value, separators=(",", ":")).encode("utf-8")
        if len(encoded) > settings.max_request_body_bytes:
            raise ValueError(
                f"Request body exceeds maximum size of {settings.max_request_body_bytes} bytes"
            )
        return value

    @model_validator(mode="after")
    def validate_concurrency(self):

        if self.concurrency > self.total_requests:
            raise ValueError(
                "Concurrency cannot exceed total requests"
            )

        host = (self.target_url.host or "").lower().strip("[]")
        is_loopback_literal = host in {"127.0.0.1", "localhost", "::1"}
        if not is_loopback_literal:
            if self.total_requests > settings.max_external_requests:
                raise ValueError(
                    f"External targets are limited to {settings.max_external_requests} requests per run"
                )
            if self.concurrency > settings.max_external_concurrency:
                raise ValueError(
                    f"External targets are limited to concurrency {settings.max_external_concurrency}"
                )

        return self

class RunCreateResponse(BaseModel):
    id: str
    status: Literal["running"]

class RunResponse(BaseModel):

    id: str

    status: Literal[
        "queued",
        "running",
        "completed",
        "failed",
        "cancelled",
    ]

    target_label: str
    method: HttpMethod

    total_requests: int
    concurrency: int
    timeout_seconds: float

    created_at: str
    started_at: str | None = None
    finished_at: str | None = None

    duration_ms: float | None = None

    completed_count: int
    success_count: int
    failure_count: int
    timeout_count: int

    avg_latency_ms: float | None = None
    p50_ms: float | None = None
    p95_ms: float | None = None
    p99_ms: float | None = None

    throughput_rps: float | None = None
    error_rate: float | None = None

class RunCancelResponse(BaseModel):
    id: str
    status: Literal["cancelled"]

class RequestSampleResponse(BaseModel):
    sequence_number: int
    started_offset_ms: float
    latency_ms: float
    status_code: int | None = None
    outcome: Literal[
        "success",
        "http_error",
        "timeout",
        "network_error",
    ]
    error_type: str | None = None