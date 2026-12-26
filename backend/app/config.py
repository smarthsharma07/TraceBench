import os
import secrets


def _env_bool(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None:
        return default
    return int(raw)


class Settings:
    # Target network policy
    allow_external_targets: bool = _env_bool("TRACEBENCH_ALLOW_EXTERNAL_TARGETS", True)
    allow_loopback_targets: bool = _env_bool("TRACEBENCH_ALLOW_LOOPBACK_TARGETS", True)
    allowed_external_domains: set[str] = {
        d.strip().lower()
        for d in os.getenv("TRACEBENCH_ALLOWED_DOMAINS", "").split(",")
        if d.strip()
    }

    # Anti-DDoS external target caps
    max_external_requests: int = _env_int("TRACEBENCH_MAX_EXTERNAL_REQUESTS", 100)
    max_external_concurrency: int = _env_int("TRACEBENCH_MAX_EXTERNAL_CONCURRENCY", 10)

    # Error reporting
    report_recipient_email: str = os.getenv(
        "TRACEBENCH_REPORT_EMAIL",
        "smarthsharmasharma@gmail.com",
    )
    smtp_host: str = os.getenv("TRACEBENCH_SMTP_HOST", "")
    smtp_port: int = _env_int("TRACEBENCH_SMTP_PORT", 587)
    smtp_user: str = os.getenv("TRACEBENCH_SMTP_USER", "")
    smtp_password: str = os.getenv("TRACEBENCH_SMTP_PASSWORD", "")

    # Payload & response bounds
    max_header_bytes: int = _env_int("TRACEBENCH_MAX_HEADER_BYTES", 16 * 1024)
    max_request_body_bytes: int = _env_int("TRACEBENCH_MAX_REQUEST_BODY_BYTES", 1024 * 1024)
    max_response_bytes: int = _env_int("TRACEBENCH_MAX_RESPONSE_BYTES", 10 * 1024 * 1024)

    # Environment & secret management
    env: str = os.getenv("TRACEBENCH_ENV", "development").strip().lower()
    auth_enabled: bool = _env_bool("TRACEBENCH_AUTH_ENABLED", True)
    session_secret: str = os.getenv("TRACEBENCH_SESSION_SECRET") or secrets.token_urlsafe(32)
    db_encryption_key: str = os.getenv("TRACEBENCH_DB_ENCRYPTION_KEY", "")
    session_cookie_name: str = os.getenv("TRACEBENCH_SESSION_COOKIE_NAME", "tracebench_session")
    session_ttl_seconds: int = _env_int("TRACEBENCH_SESSION_TTL_SECONDS", 60 * 60 * 24 * 7)
    cookie_secure: bool = _env_bool("TRACEBENCH_COOKIE_SECURE", True)

    # Google OAuth2 / OIDC
    google_client_id: str = os.getenv("GOOGLE_CLIENT_ID", "")
    google_client_secret: str = os.getenv("GOOGLE_CLIENT_SECRET", "")
    google_redirect_uri: str = os.getenv(
        "GOOGLE_REDIRECT_URI",
        "http://localhost:8000/api/auth/callback",
    )
    frontend_url: str = os.getenv("TRACEBENCH_FRONTEND_URL", "/app")
    cors_origins: list[str] = [
        origin.strip()
        for origin in os.getenv(
            "TRACEBENCH_CORS_ORIGINS",
            "http://localhost:5173,http://127.0.0.1:5173,http://localhost:8000,http://127.0.0.1:8000",
        ).split(",")
        if origin.strip()
    ]

    # Abuse prevention / quotas
    user_daily_request_quota: int = _env_int("TRACEBENCH_USER_DAILY_REQUEST_QUOTA", 20000)


settings = Settings()


def validate_startup_secrets() -> None:
    """
    Fail closed in production if required cryptographic secrets are missing.
    """
    if settings.env == "production":
        if settings.auth_enabled and not os.getenv("TRACEBENCH_SESSION_SECRET"):
            raise RuntimeError(
                "TRACEBENCH_SESSION_SECRET must be set when TRACEBENCH_ENV=production"
            )
        if not os.getenv("TRACEBENCH_DB_ENCRYPTION_KEY"):
            raise RuntimeError(
                "TRACEBENCH_DB_ENCRYPTION_KEY must be set when TRACEBENCH_ENV=production"
            )
        if not settings.cookie_secure:
            raise RuntimeError(
                "TRACEBENCH_COOKIE_SECURE must be true when TRACEBENCH_ENV=production"
            )
