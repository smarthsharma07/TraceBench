
import asyncio
import logging
import sqlite3

from contextlib import asynccontextmanager

from fastapi import (
    FastAPI,
    HTTPException,
    Query,
    Request,
    status,
)

# Database
from app.db.database import (
    get_connection,
    initialize_database,
)

from app.db.run_repository import (
    get_run,
    get_run_samples,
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
):
    """
    Create and asynchronously execute a new experiment.
    """

    manager: RunManager = request.app.state.run_manager

    try:

        run_id = await manager.start_run(config)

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
):
    """
    Retrieve paginated experiment history.
    """

    runs = await asyncio.to_thread(
        list_runs,
        limit,
        offset,
    )

    return runs


# SINGLE RUN DETAILS
@app.get(
    "/api/v1/runs/{run_id}",
    response_model=RunResponse,
    tags=["Runs"],
)
async def get_run_details(run_id: str):
    """
    Retrieve an individual experiment and its metrics.
    """

    run = await asyncio.to_thread(
        get_run,
        run_id,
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
):
    """
    Retrieve individual HTTP request measurements.
    """

    # Verify that the parent run exists.
    run = await asyncio.to_thread(
        get_run,
        run_id,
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
):
    """
    Request cancellation of an active experiment.
    """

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
