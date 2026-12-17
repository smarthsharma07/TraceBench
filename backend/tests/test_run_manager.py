import asyncio
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.engine.metrics import calculate_metrics
from app.engine.models import RequestSample
from app.schemas.run import RunConfig
from app.services.run_manager import (
    RunManager,
    RunAlreadyActiveError,
)
from app.db.database import get_connection, initialize_database


class TestRunManager(unittest.IsolatedAsyncioTestCase):

    async def asyncSetUp(self):
        self._temp_dir = tempfile.TemporaryDirectory()
        self._prev_db_path = os.environ.get("TRACEBENCH_DB_PATH")
        os.environ["TRACEBENCH_DB_PATH"] = str(
            Path(self._temp_dir.name) / "test_tracebench.db"
        )
        initialize_database()

    async def asyncTearDown(self):
        if self._prev_db_path is None:
            os.environ.pop("TRACEBENCH_DB_PATH", None)
        else:
            os.environ["TRACEBENCH_DB_PATH"] = self._prev_db_path
        self._temp_dir.cleanup()

    async def test_start_run(self):

        manager = RunManager()

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=20,
            concurrency=5,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def mock_execution(cfg):
            samples = [
                RequestSample(i, float(i), 10.0, 200, "success")
                for i in range(1, cfg.total_requests + 1)
            ]
            return samples, calculate_metrics(samples, duration_ms=50.0), 50.0

        with patch(
            "app.services.run_manager.execute_workload",
            new=mock_execution,
        ):
            run_id = await manager.start_run(config)

            self.assertIsNotNone(run_id)
            self.assertEqual(manager.active_run_id, run_id)

            # Wait for the background task to finish.
            task = manager._tasks[run_id]
            await task

        self.assertIsNone(manager.active_run_id)

        with get_connection() as conn:

            run = conn.execute(
                "SELECT * FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

            sample_count = conn.execute(
                """
                SELECT COUNT(*) AS total
                FROM request_samples
                WHERE run_id = ?
                """,
                (run_id,),
            ).fetchone()["total"]

        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["completed_count"], 20)
        self.assertEqual(sample_count, 20)

    async def test_reject_second_active_run(self):

        manager = RunManager()

        execution_started = asyncio.Event()
        release_execution = asyncio.Event()

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=100,
            concurrency=5,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def mock_execution(config):

            execution_started.set()

            # Hold the first run open until the test releases it.
            await release_execution.wait()

            return (
                [],
                calculate_metrics([], duration_ms=10),
                10.0,
            )

        with patch(
            "app.services.run_manager.execute_workload",
            new=mock_execution,
        ):

            run_id = await manager.start_run(config)

            try:

                # Ensure the first run is actually executing.
                await asyncio.wait_for(
                    execution_started.wait(),
                    timeout=2,
                )

                # A second run must be rejected.
                with self.assertRaises(RunAlreadyActiveError):
                    await manager.start_run(config)

            finally:

                # Release and clean up the first task.
                release_execution.set()

                task = manager._tasks.get(run_id)

                if task is not None:
                    await asyncio.wait_for(task, timeout=2)

        self.assertIsNone(manager.active_run_id)


    async def test_cancel_run(self):

        manager = RunManager()

        execution_started = asyncio.Event()

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=100,
            concurrency=5,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def mock_execution(config):

            execution_started.set()

            # Wait indefinitely until the manager cancels this task.
            await asyncio.Event().wait()

        with patch(
            "app.services.run_manager.execute_workload",
            new=mock_execution,
        ):

            run_id = await manager.start_run(config)

            # Wait until the mocked execution actually starts.
            await asyncio.wait_for(
                execution_started.wait(),
                timeout=2,
            )

            # Cancel the experiment.
            cancelled = await manager.cancel_run(run_id)

            self.assertTrue(cancelled)

            self.assertIsNone(manager.active_run_id)

            self.assertNotIn(run_id, manager._tasks)

        # Verify the database state.
        with get_connection() as conn:

            run = conn.execute(
                "SELECT * FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(run["status"], "cancelled")
        self.assertIsNotNone(run["finished_at"])
        self.assertIsNotNone(run["duration_ms"])

    async def test_cancel_run_before_executor_starts(self):

        manager = RunManager()
        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            total_requests=5,
            concurrency=1,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def mock_execution(cfg):
            await asyncio.Event().wait()

        with patch(
            "app.services.run_manager.execute_workload",
            new=mock_execution,
        ):
            run_id = await manager.start_run(config)
            cancelled = await manager.cancel_run(run_id)

        self.assertTrue(cancelled)
        self.assertIsNone(manager.active_run_id)
        self.assertNotIn(run_id, manager._tasks)

        with get_connection() as conn:
            run = conn.execute(
                "SELECT status, finished_at, duration_ms FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(run["status"], "cancelled")
        self.assertIsNotNone(run["finished_at"])
        self.assertIsNotNone(run["duration_ms"])

    async def test_shutdown_before_executor_starts_marks_cancelled(self):

        manager = RunManager()
        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            total_requests=5,
            concurrency=1,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def mock_execution(cfg):
            await asyncio.Event().wait()

        with patch(
            "app.services.run_manager.execute_workload",
            new=mock_execution,
        ):
            run_id = await manager.start_run(config)
            await manager.shutdown()

        self.assertIsNone(manager.active_run_id)
        self.assertNotIn(run_id, manager._tasks)

        with get_connection() as conn:
            run = conn.execute(
                "SELECT status, finished_at FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(run["status"], "cancelled")
        self.assertIsNotNone(run["finished_at"])

    
    async def test_shutdown_cancels_active_run(self):

        manager = RunManager()

        execution_started = asyncio.Event()

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=100,
            concurrency=5,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def mock_execution(config):

            execution_started.set()

            await asyncio.Event().wait()

        with patch(
            "app.services.run_manager.execute_workload",
            new=mock_execution,
        ):

            run_id = await manager.start_run(config)

            await asyncio.wait_for(
                execution_started.wait(),
                timeout=2,
            )

            await manager.shutdown()

        self.assertIsNone(manager.active_run_id)
        self.assertNotIn(run_id, manager._tasks)

        with get_connection() as conn:

            run = conn.execute(
                "SELECT status FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(run["status"], "cancelled")

    async def test_concurrent_start_run_only_allows_one(self):

        manager = RunManager()
        release_execution = asyncio.Event()

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=10,
            concurrency=2,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def mock_execution(cfg):
            await release_execution.wait()
            return [], calculate_metrics([], duration_ms=10.0), 10.0

        with patch(
            "app.services.run_manager.execute_workload",
            new=mock_execution,
        ):
            results = await asyncio.gather(
                manager.start_run(config),
                manager.start_run(config),
                return_exceptions=True,
            )

            run_ids = [r for r in results if isinstance(r, str)]
            errors = [r for r in results if isinstance(r, RunAlreadyActiveError)]

            self.assertEqual(len(run_ids), 1)
            self.assertEqual(len(errors), 1)

            release_execution.set()
            task = manager._tasks.get(run_ids[0])
            if task is not None:
                await asyncio.wait_for(task, timeout=2)

        self.assertIsNone(manager.active_run_id)

    async def test_cancel_during_finalization_returns_false(self):

        import threading

        manager = RunManager()
        loop = asyncio.get_running_loop()
        finalizing_started = asyncio.Event()
        release_finalize = threading.Event()

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=2,
            concurrency=1,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def mock_execution(cfg):
            return [], calculate_metrics([], duration_ms=10.0), 10.0

        from app.db import run_repository as repo

        original_complete = repo.complete_run

        def blocking_complete(*args, **kwargs):
            loop.call_soon_threadsafe(finalizing_started.set)
            release_finalize.wait(timeout=5)
            return original_complete(*args, **kwargs)

        with (
            patch("app.services.run_manager.execute_workload", new=mock_execution),
            patch("app.services.run_manager.complete_run", side_effect=blocking_complete),
        ):
            run_id = await manager.start_run(config)
            await asyncio.wait_for(finalizing_started.wait(), timeout=2)

            cancelled = await manager.cancel_run(run_id)
            self.assertFalse(cancelled)

            release_finalize.set()
            task = manager._tasks.get(run_id)
            if task is not None:
                await asyncio.wait_for(task, timeout=2)

        with get_connection() as conn:
            run = conn.execute(
                "SELECT status FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(run["status"], "completed")
        self.assertIsNone(manager.active_run_id)

    async def test_execution_failure_marks_run_failed(self):

        manager = RunManager()

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=5,
            concurrency=1,
            timeout_seconds=5,
            authorized_target=True,
        )

        async def failing_execution(cfg):
            raise RuntimeError("Simulated execution failure")

        with patch(
            "app.services.run_manager.execute_workload",
            new=failing_execution,
        ):
            run_id = await manager.start_run(config)
            task = manager._tasks[run_id]
            await asyncio.wait_for(task, timeout=2)

        self.assertIsNone(manager.active_run_id)
        self.assertNotIn(run_id, manager._tasks)

        with get_connection() as conn:
            run = conn.execute(
                "SELECT status, duration_ms FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(run["status"], "failed")
        self.assertIsNotNone(run["duration_ms"])



if __name__ == "__main__":
    unittest.main()
