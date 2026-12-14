
import sqlite3
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi import status

from app.schemas.run import RunConfig, RunCreateResponse
from app.db.run_repository import create_run

from app.db.database import (
    get_connection,
    initialize_database,
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Initialize resources when the application starts."""

    initialize_database()

    yield

    # Application shutdown logic will go here later.


app = FastAPI(
    title="TraceBench API",
    description="API Reliability and Performance Laboratory",
    version="0.1.0",
    lifespan=lifespan,
)


@app.get("/api/v1/health", tags=["Health"])
def health_check():
    """Check application and database availability."""

    try:
        with get_connection() as connection:
            connection.execute("SELECT 1").fetchone()

    except sqlite3.Error as exc:
        raise HTTPException(
            status_code=503,
            detail="Database unavailable",
        ) from exc

    return {
        "status": "ok",
        "database": "connected",
    }

@app.post(
    "/api/v1/runs",
    response_model=RunCreateResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Runs"],
)
def create_test_run(config: RunConfig):

    run_id = create_run(config)

    return RunCreateResponse(
        id=run_id,
        status="queued"
    )