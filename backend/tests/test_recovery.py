
import unittest

from app.schemas.run import RunConfig

from app.db.database import get_connection
from app.db.run_repository import (
    create_run,
    mark_run_started,
    recover_interrupted_runs,
)


class TestRecovery(unittest.TestCase):

    def test_interrupted_run_recovery(self):

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=100,
            concurrency=10,
            timeout_seconds=5,
            authorized_target=True,
        )

        # Simulate a previously running experiment.
        run_id = create_run(config)
        mark_run_started(run_id)

        # Simulate the next application startup.
        recovered_count = recover_interrupted_runs()

        with get_connection() as conn:

            run = conn.execute(
                "SELECT * FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertGreaterEqual(recovered_count, 1)

        self.assertEqual(run["status"], "failed")
        self.assertIsNotNone(run["finished_at"])

    def test_recovery_does_not_modify_completed_runs(self):

        with get_connection() as conn:

            completed_run = conn.execute(
                """
                SELECT id
                FROM runs
                WHERE status = 'completed'
                LIMIT 1
                """
            ).fetchone()

        if completed_run is None:
            self.skipTest("No completed run available")

        run_id = completed_run["id"]

        recover_interrupted_runs()

        with get_connection() as conn:

            run = conn.execute(
                "SELECT status FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(run["status"], "completed")


if __name__ == "__main__":
    unittest.main()
