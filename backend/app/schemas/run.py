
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

    @model_validator(mode="after")
    def validate_concurrency(self):

        if self.concurrency > self.total_requests:
            raise ValueError(
                "Concurrency cannot exceed total requests"
            )

        return self

class RunCreateResponse(BaseModel):
    id: str
    status: Literal["queued"]