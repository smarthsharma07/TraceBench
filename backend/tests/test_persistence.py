import os
import sqlite3
import tempfile
import unittest
from pathlib import Path

from app.schemas.run import RunConfig
from app.db.database import get_connection, initialize_database
from app.db.run_repository import (
    create_run,
    mark_run_started,
    complete_run,
    get_run,
    get_run_samples,
)
from app.engine.models import RequestSample
from app.engine.metrics import calculate_metrics


class TestPersistence(unittest.TestCase):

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

    def test_complete_run(self):

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            total_requests=4,
            concurrency=2,
            authorized_target=True,
        )

        run_id = create_run(config)
        mark_run_started(run_id)

        samples = [
            RequestSample(1, 0, 10, 200, "success"),
            RequestSample(2, 5, 20, 200, "success"),
            RequestSample(3, 10, 30, 500, "http_error"),
            RequestSample(4, 15, 40, None, "timeout"),
        ]

        metrics = calculate_metrics(samples, 2000)

        complete_run(
            run_id,
            metrics,
            samples,
            duration_ms=2000,
        )

        with get_connection() as conn:

            run = conn.execute(
                "SELECT * FROM runs WHERE id = ?",
                (run_id,),
            ).fetchone()

            stored_samples = conn.execute(
                """
                SELECT *
                FROM request_samples
                WHERE run_id = ?
                """,
                (run_id,),
            ).fetchall()

        self.assertEqual(run["status"], "completed")
        self.assertEqual(run["completed_count"], 4)
        self.assertEqual(run["success_count"], 2)
        self.assertEqual(run["failure_count"], 2)
        self.assertEqual(run["timeout_count"], 1)
        self.assertEqual(len(stored_samples), 4)

    def test_transaction_rollback_on_duplicate_sequence_number(self):

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            total_requests=2,
            concurrency=1,
            authorized_target=True,
        )

        run_id = create_run(config)
        mark_run_started(run_id)

        duplicate_samples = [
            RequestSample(1, 0, 10, 200, "success"),
            RequestSample(1, 5, 20, 200, "success"),
        ]

        metrics = calculate_metrics(duplicate_samples, 100)

        with self.assertRaises(sqlite3.IntegrityError):
            complete_run(run_id, metrics, duplicate_samples, duration_ms=100)

        run = get_run(run_id)
        samples = get_run_samples(run_id)

        self.assertEqual(run["status"], "running")
        self.assertEqual(samples, [])

    def test_foreign_key_enforcement_and_cascade_delete(self):

        with self.assertRaises(sqlite3.IntegrityError):
            with get_connection() as conn:
                conn.execute(
                    """
                    INSERT INTO request_samples (
                        run_id,
                        sequence_number,
                        started_offset_ms,
                        latency_ms,
                        status_code,
                        outcome,
                        error_type
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    ("non-existent-run-id", 1, 0.0, 10.0, 200, "success", None),
                )

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            total_requests=1,
            concurrency=1,
            authorized_target=True,
        )
        run_id = create_run(config)
        mark_run_started(run_id)
        samples = [RequestSample(1, 0, 10, 200, "success")]
        metrics = calculate_metrics(samples, 50)
        complete_run(run_id, metrics, samples, duration_ms=50)

        with get_connection() as conn:
            conn.execute("DELETE FROM runs WHERE id = ?", (run_id,))

        self.assertIsNone(get_run(run_id))
        self.assertEqual(get_run_samples(run_id), [])

    def test_complete_run_rejects_mismatched_counts(self):

        config = RunConfig(
            target_url="http://127.0.0.1:9000/api/test",
            total_requests=2,
            concurrency=1,
            authorized_target=True,
        )
        run_id = create_run(config)
        mark_run_started(run_id)

        samples = [RequestSample(1, 0, 10, 200, "success")]
        other_metrics = calculate_metrics(
            [
                RequestSample(1, 0, 10, 200, "success"),
                RequestSample(2, 5, 15, 200, "success"),
            ],
            duration_ms=50,
        )

        with self.assertRaises(ValueError):
            complete_run(run_id, other_metrics, samples, duration_ms=50)


if __name__ == "__main__":
    unittest.main()
