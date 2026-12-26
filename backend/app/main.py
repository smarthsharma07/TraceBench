
import asyncio
import logging
import secrets
import smtplib
import sqlite3
import uuid
from datetime import datetime, timezone
from email.message import EmailMessage
from pathlib import Path
from urllib.parse import quote, urlparse

from contextlib import asynccontextmanager

import httpx
from pydantic import BaseModel, Field
from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Query,
    Request,
    Response,
    status,
)
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from app.auth import (
    User,
    create_session,
    create_signed_token,
    get_current_user,
    revoke_session,
    upsert_google_user,
    verify_signed_token,
)
from app.auth.oidc import (
    build_google_auth_url,
    exchange_code_for_userinfo,
    generate_pkce_pair,
)
from app.config import settings, validate_startup_secrets
from app.db.crypto import encrypt_field

# Database
from app.db.database import (
    get_connection,
    initialize_database,
)

from app.db.run_repository import (
    get_run,
    get_run_samples,
    get_user_daily_request_count,
    list_runs,
    recover_interrupted_runs,
)

# Schemas
from app.schemas.run import (
    RunConfig,
    RunCreateResponse,
    RunResponse,
    RunCancelResponse,
    RequestSampleResponse,
)

# Services
from app.services.run_manager import (
    RunManager,
    RunAlreadyActiveError,
)



logger = logging.getLogger(__name__)


# APPLICATION LIFESPAN

@asynccontextmanager
async def lifespan(app: FastAPI):
    """
    Initialize application resources on startup
    and gracefully clean them up on shutdown.
    """

    # Validate required secrets in production (fail-closed).
    validate_startup_secrets()

    # Initialize database.
    initialize_database()

    # Recover interrupted runs from previous processes.
    recovered_count = await asyncio.to_thread(
        recover_interrupted_runs
    )

    if recovered_count:
        logger.warning(
            "Recovered %s interrupted experiment(s)",
            recovered_count,
        )

    # Create one shared Run Manager.
    manager = RunManager()
    app.state.run_manager = manager

    logger.info("TraceBench API started successfully")

    try:
        yield

    finally:
        # Gracefully stop active experiments.
        await manager.shutdown()

        logger.info("TraceBench API shut down successfully")


# FASTAPI APPLICATION
app = FastAPI(
    title="TraceBench API",
    description="API Reliability and Performance Laboratory",
    version="0.1.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type"],
)


@app.middleware("http")
async def security_and_csrf_middleware(request: Request, call_next):
    # CSRF protection: validate Origin/Referer on state-changing API requests.
    if request.method in {"POST", "PUT", "PATCH", "DELETE"} and request.url.path.startswith("/api/"):
        origin = request.headers.get("origin")
        if not origin:
            referer = request.headers.get("referer")
            if referer:
                parsed = urlparse(referer)
                if parsed.scheme and parsed.netloc:
                    origin = f"{parsed.scheme}://{parsed.netloc}"

        if origin and origin not in settings.cors_origins:
            return JSONResponse(
                status_code=status.HTTP_403_FORBIDDEN,
                content={"detail": "Cross-origin request blocked"},
            )

    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    if settings.cookie_secure:
        response.headers["Strict-Transport-Security"] = "max-age=31536000; includeSubDomains"
    return response


# HEALTH ROUTES
@app.get(
    "/api/v1/health",
    tags=["Health"],
)
def health_check():
    """
    Check application and database availability.
    """

    try:

        with get_connection() as connection:
            connection.execute("SELECT 1").fetchone()

    except sqlite3.Error as exc:

        logger.exception("Database health check failed")

        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Database unavailable",
        ) from exc

    return {
        "status": "ok",
        "database": "connected",
    }


# AUTHENTICATION (Google OIDC)
@app.get("/api/auth/login", tags=["Auth"])
async def auth_login():
    if not settings.google_client_id or not settings.google_client_secret:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Google OAuth is not configured",
        )
    state = secrets.token_urlsafe(32)
    verifier, challenge = generate_pkce_pair()
    auth_url = build_google_auth_url(state=state, code_challenge=challenge)

    oauth_cookie = create_signed_token(
        {"state": state, "verifier": verifier},
        ttl_seconds=600,
    )
    response = RedirectResponse(url=auth_url, status_code=status.HTTP_302_FOUND)
    response.set_cookie(
        key="tracebench_oauth",
        value=oauth_cookie,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=600,
    )
    return response


@app.get("/api/auth/callback", tags=["Auth"])
async def auth_callback(
    request: Request,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    if error or not code or not state:
        response = RedirectResponse(url=settings.frontend_url, status_code=status.HTTP_302_FOUND)
        response.delete_cookie("tracebench_oauth")
        return response

    oauth_cookie = request.cookies.get("tracebench_oauth")
    payload = verify_signed_token(oauth_cookie) if oauth_cookie else None
    if not payload or not secrets.compare_digest(str(payload.get("state", "")), state):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid OAuth state",
        )

    try:
        userinfo = await exchange_code_for_userinfo(
            code=code,
            code_verifier=str(payload["verifier"]),
        )
    except httpx.HTTPError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Failed to verify Google identity",
        ) from exc

    if userinfo.get("email_verified") is not True:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Google account email is not verified",
        )

    user = await asyncio.to_thread(
        upsert_google_user,
        str(userinfo["sub"]),
        str(userinfo["email"]),
        userinfo.get("name"),
        userinfo.get("picture"),
    )

    session_id = await asyncio.to_thread(create_session, user.id)
    session_token = create_signed_token(
        {"uid": user.id, "sid": session_id},
        ttl_seconds=settings.session_ttl_seconds,
    )
    response = RedirectResponse(url=settings.frontend_url, status_code=status.HTTP_302_FOUND)
    response.delete_cookie("tracebench_oauth")
    response.set_cookie(
        key=settings.session_cookie_name,
        value=session_token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        max_age=settings.session_ttl_seconds,
    )
    return response


@app.post("/api/auth/logout", tags=["Auth"])
async def auth_logout(request: Request, response: Response):
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        payload = verify_signed_token(token)
        if payload and "sid" in payload:
            await asyncio.to_thread(revoke_session, str(payload["sid"]))
    response.delete_cookie(settings.session_cookie_name)
    return {"status": "logged_out"}


@app.get("/api/auth/me", tags=["Auth"])
async def auth_me(current_user: User = Depends(get_current_user)):
    used_today = await asyncio.to_thread(
        get_user_daily_request_count,
        current_user.id,
    )
    return {
        "id": current_user.id,
        "email": current_user.email,
        "name": current_user.name,
        "picture": current_user.picture,
        "auth_enabled": settings.auth_enabled,
        "daily_requests_used": used_today,
        "daily_request_quota": settings.user_daily_request_quota,
    }


# RUN CREATION
@app.post(
    "/api/v1/runs",
    response_model=RunCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Runs"],
)
async def create_test_run(
    config: RunConfig,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """
    Create and asynchronously execute a new experiment.
    """

    used_today = await asyncio.to_thread(
        get_user_daily_request_count,
        current_user.id,
    )
    if used_today + config.total_requests > settings.user_daily_request_quota:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Daily request quota exceeded",
        )

    manager: RunManager = request.app.state.run_manager

    try:

        run_id = await manager.start_run(config, user_id=current_user.id)

    except RunAlreadyActiveError as exc:

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
        ) from exc

    except ValueError as exc:

        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=str(exc),
        ) from exc

    return RunCreateResponse(
        id=run_id,
        status="running",
    )


# RUN HISTORY

@app.get(
    "/api/v1/runs",
    response_model=list[RunResponse],
    tags=["Runs"],
)
async def get_run_history(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
):
    """
    Retrieve paginated experiment history.
    """

    runs = await asyncio.to_thread(
        list_runs,
        limit,
        offset,
        current_user.id,
    )

    return runs


# SINGLE RUN DETAILS
@app.get(
    "/api/v1/runs/{run_id}",
    response_model=RunResponse,
    tags=["Runs"],
)
async def get_run_details(
    run_id: str,
    current_user: User = Depends(get_current_user),
):
    """
    Retrieve an individual experiment and its metrics.
    """

    run = await asyncio.to_thread(
        get_run,
        run_id,
        current_user.id,
    )

    if run is None:

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )

    return run


# REQUEST SAMPLES
@app.get(
    "/api/v1/runs/{run_id}/samples",
    response_model=list[RequestSampleResponse],
    tags=["Runs"],
)
async def get_samples(
    run_id: str,
    limit: int = Query(default=100, ge=1, le=1000),
    offset: int = Query(default=0, ge=0),
    current_user: User = Depends(get_current_user),
):
    """
    Retrieve individual HTTP request measurements.
    """

    # Verify that the parent run exists and belongs to the user.
    run = await asyncio.to_thread(
        get_run,
        run_id,
        current_user.id,
    )

    if run is None:

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )

    samples = await asyncio.to_thread(
        get_run_samples,
        run_id,
        limit,
        offset,
    )

    return samples


# RUN CANCELLATION
@app.post(
    "/api/v1/runs/{run_id}/cancel",
    response_model=RunCancelResponse,
    tags=["Runs"],
)
async def cancel_test_run(
    run_id: str,
    request: Request,
    current_user: User = Depends(get_current_user),
):
    """
    Request cancellation of an active experiment.
    """

    run = await asyncio.to_thread(get_run, run_id, current_user.id)
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )

    manager: RunManager = request.app.state.run_manager

    cancelled = await manager.cancel_run(run_id)

    if cancelled:

        return RunCancelResponse(
            id=run_id,
            status="cancelled",
        )

    # Determine why cancellation was unsuccessful.
    run = await asyncio.to_thread(
        get_run,
        run_id,
    )

    if run is None:

        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Run not found",
        )

    if run["status"] != "running":

        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                "Run cannot be cancelled. "
                f"Current status: {run['status']}"
            ),
        )

    raise HTTPException(
        status_code=status.HTTP_409_CONFLICT,
        detail="Run is not cancellable or is currently finalizing.",
    )


class ErrorReportRequest(BaseModel):
    run_id: str | None = Field(default=None, max_length=64)
    message: str = Field(..., min_length=1, max_length=1000)
    context: str | None = Field(default=None, max_length=500)


def _save_and_send_error_report(
    user: User,
    payload: ErrorReportRequest,
) -> dict:
    report_id = str(uuid.uuid4())
    created_at = datetime.now(timezone.utc).isoformat()

    safe_parts = [f"Report ID: {report_id}", f"User: {user.email}"]
    if payload.run_id:
        run = get_run(payload.run_id, user.id)
        if run is not None:
            safe_parts.append(
                f"Run: {run['id']} ({run['method']} {run['target_label']}, status={run['status']})"
            )
    if payload.context:
        safe_parts.append(f"Context: {payload.context}")
    safe_parts.append(f"Description: {payload.message}")
    safe_summary = "\n".join(safe_parts)

    with get_connection() as conn:
        conn.execute(
            """
            INSERT INTO error_reports (id, user_id, run_id, user_message, safe_summary, created_at)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                report_id,
                user.id,
                payload.run_id,
                encrypt_field(payload.message),
                encrypt_field(safe_summary),
                created_at,
            ),
        )

    emailed = False
    if settings.smtp_host:
        try:
            msg = EmailMessage()
            msg["Subject"] = f"[TraceBench Issue Report] {report_id[:8]}"
            msg["From"] = settings.smtp_user or settings.report_recipient_email
            msg["To"] = settings.report_recipient_email
            msg.set_content(safe_summary)
            with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=5) as server:
                server.starttls()
                if settings.smtp_user and settings.smtp_password:
                    server.login(settings.smtp_user, settings.smtp_password)
                server.send_message(msg)
            emailed = True
        except Exception:
            logger.warning("Failed to send SMTP error report %s", report_id)

    mailto_url = None
    if not emailed:
        subject = quote(f"[TraceBench Issue Report] {report_id[:8]}")
        body = quote(safe_summary)
        mailto_url = f"mailto:{settings.report_recipient_email}?subject={subject}&body={body}"

    return {
        "report_id": report_id,
        "emailed": emailed,
        "mailto_url": mailto_url,
        "recipient": settings.report_recipient_email,
        "message": "Something went wrong. Your sanitized report has been recorded.",
    }


@app.post("/api/v1/reports", tags=["Reports"])
async def submit_error_report(
    payload: ErrorReportRequest,
    current_user: User = Depends(get_current_user),
):
    """
    Record and forward a sanitized issue report without exposing internal stack traces or secrets.
    """
    return await asyncio.to_thread(_save_and_send_error_report, current_user, payload)


FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"

if FRONTEND_DIST.is_dir():
    assets_dir = FRONTEND_DIST / "assets"
    if assets_dir.is_dir():
        app.mount("/assets", StaticFiles(directory=assets_dir), name="assets")

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str):
        if full_path.startswith("api/"):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
        candidate = (FRONTEND_DIST / full_path).resolve()
        if (
            full_path
            and candidate.is_relative_to(FRONTEND_DIST.resolve())
            and candidate.is_file()
        ):
            return FileResponse(candidate)
        return FileResponse(FRONTEND_DIST / "index.html")
