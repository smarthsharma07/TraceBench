import asyncio
import unittest
from unittest.mock import patch
from app.engine.metrics import calculate_metrics
from app.schemas.run import RunConfig
from app.services.run_manager import (
    RunManager,
    RunAlreadyActiveError,
)
from app.db.database import get_connection


class TestRunManager(unittest.IsolatedAsyncioTestCase):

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



if __name__ == "__main__":
    unittest.main()
