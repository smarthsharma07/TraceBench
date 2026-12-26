import asyncio
import logging
import time

from app.schemas.run import RunConfig

from app.engine.executor import (
    execute_workload,
    validate_target,
)

from app.db.run_repository import (
    create_run,
    mark_run_started,
    complete_run,
    mark_run_failed,
    mark_run_cancelled,
    get_run,
)


logger = logging.getLogger(__name__)


class RunAlreadyActiveError(Exception):
    """Raised when another experiment is already running."""


class RunManager:

    def __init__(self):

        # Maps run IDs to their asyncio tasks.
        self._tasks: dict[str, asyncio.Task] = {}
        self._run_started_at: dict[str, float] = {}

        # Only one active run is allowed initially.
        self._active_run_id: str | None = None
        self._finalizing: set[str] = set()

        # Protects scheduling and registry modifications.
        self._lock = asyncio.Lock()
        

    @property
    def active_run_id(self) -> str | None:
        return self._active_run_id

    async def start_run(self, config: RunConfig, user_id: str | None = None) -> str:
        """
        Register a run and schedule its execution.
        Returns immediately after scheduling.
        """

        # Validate destination before creating a database record.
        validate_target(config)

        async with self._lock:

            # Check whether another run is active.
            if self._active_run_id is not None:

                active_task = self._tasks.get(
                    self._active_run_id
                )

                if active_task is not None and not active_task.done():
                    raise RunAlreadyActiveError(
                        "Another experiment is already running."
                    )

                # Clean up any stale registry entry.
                self._tasks.pop(self._active_run_id, None)
                self._active_run_id = None

            # SQLite operations are synchronous.
            # Run them in a worker thread to avoid blocking
            # the FastAPI event loop.
            run_id = await asyncio.to_thread(
                create_run,
                config,
                user_id,
            )

            await asyncio.to_thread(
                mark_run_started,
                run_id,
            )

            self._run_started_at[run_id] = time.perf_counter()

            # Schedule the actual execution.
            task = asyncio.create_task(
                self._execute_run(run_id, config),
                name=f"tracebench-run-{run_id}",
            )

            self._tasks[run_id] = task
            self._active_run_id = run_id

            logger.info("Started run: %s", run_id)

            return run_id

    async def _execute_run(
        self,
        run_id: str,
        config: RunConfig,
    ) -> None:
        """
        Execute and persist a run in the background.
        """

        execution_started_at = time.perf_counter()

        try:

            samples, metrics, duration_ms = await execute_workload(
                config
            )
            async with self._lock:
                self._finalizing.add(run_id)

            # Persist the completed experiment.
            await asyncio.to_thread(
                complete_run,
                run_id,
                metrics,
                samples,
                duration_ms,
            )

            logger.info(
                "Run %s completed successfully",
                run_id,
            )

        except asyncio.CancelledError:

            elapsed_ms = (
                time.perf_counter() - execution_started_at
            ) * 1000

            try:
                await asyncio.to_thread(
                    mark_run_cancelled,
                    run_id,
                    elapsed_ms,
                )

                logger.info(
                    "Run %s was cancelled",
                    run_id,
                )

            except Exception:
                logger.exception(
                    "Could not persist cancellation for run %s",
                    run_id,
                )

            raise

        except Exception as exc:

            elapsed_ms = (
                time.perf_counter() - execution_started_at
            ) * 1000

            logger.error(
                "Run %s failed during execution (%s)",
                run_id,
                type(exc).__name__,
            )

            try:
                await asyncio.to_thread(
                    mark_run_failed,
                    run_id,
                    elapsed_ms,
                )
            except Exception:
                logger.exception(
                    "Could not mark run %s as failed",
                    run_id,
                )

        finally:
            async with self._lock:

                self._tasks.pop(run_id, None)
                self._run_started_at.pop(run_id, None)

                self._finalizing.discard(run_id)

                if self._active_run_id == run_id:
                    self._active_run_id = None

    async def _mark_cancelled_if_still_running(self, run_id: str) -> None:
        run = await asyncio.to_thread(get_run, run_id)
        if run is None or run["status"] != "running":
            return

        started_at = self._run_started_at.get(run_id, time.perf_counter())
        duration_ms = max(0.0, (time.perf_counter() - started_at) * 1000)
        await asyncio.to_thread(mark_run_cancelled, run_id, duration_ms)

    
    async def cancel_run(self, run_id: str) -> bool:
        """
        Request cancellation of an active run.

        Returns True if the task was successfully cancelled.
        Returns False if the run cannot be cancelled.
        """

        async with self._lock:

            task = self._tasks.get(run_id)

            if task is None or task.done():
                return False

            # Do not interrupt an ongoing database finalization.
            if run_id in self._finalizing:
                return False

            cancellation_requested = task.cancel()

            if not cancellation_requested:
                return False

        # Important: await outside the lock.
        # The execution task needs the same lock during cleanup.
        try:
            await task

        except asyncio.CancelledError:
            pass

        if task.cancelled():
            try:
                await self._mark_cancelled_if_still_running(run_id)
            finally:
                async with self._lock:
                    if self._tasks.get(run_id) is task:
                        self._tasks.pop(run_id, None)
                    self._run_started_at.pop(run_id, None)
                    if self._active_run_id == run_id:
                        self._active_run_id = None

        return task.cancelled()

    
    async def shutdown(self) -> None:
        """
        Gracefully stop active experiments during application shutdown.
        """

        async with self._lock:

            pending_tasks = list(self._tasks.items())

            for run_id, task in pending_tasks:

                if task.done():
                    continue

                # Allow an ongoing database finalization to finish.
                if run_id in self._finalizing:
                    logger.info(
                        "Run %s is finalizing; allowing completion",
                        run_id,
                    )
                else:
                    logger.info(
                        "Cancelling run %s during shutdown",
                        run_id,
                    )

                    task.cancel()

        # Wait outside the lock because execution cleanup
        # also needs access to the manager lock.
        if pending_tasks:
            await asyncio.gather(
                *(task for _, task in pending_tasks),
                return_exceptions=True,
            )

        for run_id, task in pending_tasks:
            if task.cancelled():
                await self._mark_cancelled_if_still_running(run_id)

        # Ensure the in-memory registry is clean.
        async with self._lock:

            for run_id, task in pending_tasks:

                if task.done():
                    self._tasks.pop(run_id, None)
                    self._run_started_at.pop(run_id, None)

                    if self._active_run_id == run_id:
                        self._active_run_id = None

        logger.info("Run Manager shutdown complete")




# One shared manager for the application process.
run_manager = RunManager()
