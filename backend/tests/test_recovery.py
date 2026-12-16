
import os
import tempfile
import unittest
from pathlib import Path

from app.schemas.run import RunConfig

from app.db.database import get_connection, initialize_database
from app.db.run_repository import (
    complete_run,
    create_run,
    mark_run_started,
    recover_interrupted_runs,
)
from app.engine.metrics import calculate_metrics
from app.engine.models import RequestSample


class TestRecovery(unittest.TestCase):

    def setUp(self):
        self._temp_dir = tempfile.TemporaryDirectory()
        self._prev_db_path = os.environ.get("TRACEBENCH_DB_PATH")
        os.environ["TRACEBENCH_DB_PATH"] = str(
            Path(self._temp_dir.name) / "test_tracebench.db"
        )
        initialize_database()

    def tearDown(self):
        if self._prev_db_path is None:
            os.environ.pop("TRACEBENCH_DB_PATH", None)
        else:
            os.environ["TRACEBENCH_DB_PATH"] = self._prev_db_path
        self._temp_dir.cleanup()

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

        self.assertEqual(recovered_count, 1)

        self.assertEqual(run["status"], "failed")
        self.assertIsNotNone(run["finished_at"])

    def test_recovery_does_not_modify_completed_runs(self):

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            method="GET",
            total_requests=2,
            concurrency=1,
            timeout_seconds=5,
            authorized_target=True,
        )

        run_id = create_run(config)
        mark_run_started(run_id)

        samples = [
            RequestSample(1, 0.0, 10.0, 200, "success"),
            RequestSample(2, 10.0, 15.0, 200, "success"),
        ]
        metrics = calculate_metrics(samples, duration_ms=50.0)
        complete_run(run_id, metrics, samples, duration_ms=50.0)

        recovered_count = recover_interrupted_runs()

        with get_connection() as conn:

            run = conn.execute(
                "SELECT status FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

        self.assertEqual(recovered_count, 0)
        self.assertEqual(run["status"], "completed")


if __name__ == "__main__":
    unittest.main()
