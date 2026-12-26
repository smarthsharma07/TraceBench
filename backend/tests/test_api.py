import asyncio
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

from app.db.database import get_connection
from app.engine.metrics import calculate_metrics
from app.engine.models import RequestSample
from app.main import app


class TestAPI(unittest.TestCase):

    def setUp(self):
        self._temp_dir = tempfile.TemporaryDirectory()
        self._prev_db_path = os.environ.get("TRACEBENCH_DB_PATH")
        os.environ["TRACEBENCH_DB_PATH"] = str(
            Path(self._temp_dir.name) / "test_api_tracebench.db"
        )

    def tearDown(self):
        if self._prev_db_path is None:
            os.environ.pop("TRACEBENCH_DB_PATH", None)
        else:
            os.environ["TRACEBENCH_DB_PATH"] = self._prev_db_path
        self._temp_dir.cleanup()

    def test_health_check(self):

        with TestClient(app) as client:
            response = client.get("/api/v1/health")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json(),
            {"status": "ok", "database": "connected"},
        )

    def test_run_lifecycle_and_cancellation(self):

        execution_started = asyncio.Event()

        async def slow_execution(config):
            execution_started.set()
            await asyncio.Event().wait()

        with (
            patch("app.services.run_manager.execute_workload", new=slow_execution),
            TestClient(app) as client,
        ):
            create_resp = client.post(
                "/api/v1/runs",
                json={
                    "target_url": "http://127.0.0.1:9000/api/test",
                    "method": "GET",
                    "total_requests": 10,
                    "concurrency": 2,
                    "timeout_seconds": 5,
                    "authorized_target": True,
                },
            )
            self.assertEqual(create_resp.status_code, 202)
            run_id = create_resp.json()["id"]
            self.assertEqual(create_resp.json()["status"], "running")

            # Second active run must return 409.
            conflict_resp = client.post(
                "/api/v1/runs",
                json={
                    "target_url": "http://127.0.0.1:9000/api/test",
                    "authorized_target": True,
                },
            )
            self.assertEqual(conflict_resp.status_code, 409)

            # Cancel the active run.
            cancel_resp = client.post(f"/api/v1/runs/{run_id}/cancel")
            self.assertEqual(cancel_resp.status_code, 200)
            self.assertEqual(
                cancel_resp.json(),
                {"id": run_id, "status": "cancelled"},
            )

            # Cancelling an already-cancelled run must return 409.
            second_cancel = client.post(f"/api/v1/runs/{run_id}/cancel")
            self.assertEqual(second_cancel.status_code, 409)

            # Cancelling an unknown run must return 404.
            unknown_cancel = client.post("/api/v1/runs/does-not-exist/cancel")
            self.assertEqual(unknown_cancel.status_code, 404)

    def test_list_runs_pagination_and_samples(self):

        async def fast_execution(config):
            samples = [
                RequestSample(1, 0.0, 10.0, 200, "success"),
                RequestSample(2, 5.0, 20.0, 200, "success"),
                RequestSample(3, 10.0, 30.0, 500, "http_error"),
            ]
            return samples, calculate_metrics(samples, duration_ms=50.0), 50.0

        with (
            patch("app.services.run_manager.execute_workload", new=fast_execution),
            TestClient(app) as client,
        ):
            run_ids = []
            for _ in range(2):
                resp = client.post(
                    "/api/v1/runs",
                    json={
                        "target_url": "http://127.0.0.1:9000/api/test",
                        "total_requests": 3,
                        "concurrency": 1,
                        "authorized_target": True,
                    },
                )
                self.assertEqual(resp.status_code, 202)
                rid = resp.json()["id"]
                run_ids.append(rid)

                # Wait briefly for background task completion.
                for _ in range(50):
                    detail = client.get(f"/api/v1/runs/{rid}")
                    if detail.json()["status"] == "completed":
                        break
                    time.sleep(0.02)
                self.assertEqual(detail.json()["status"], "completed")

            # Pagination on /runs
            page1 = client.get("/api/v1/runs?limit=1&offset=0")
            page2 = client.get("/api/v1/runs?limit=1&offset=1")
            self.assertEqual(page1.status_code, 200)
            self.assertEqual(page2.status_code, 200)
            self.assertEqual(len(page1.json()), 1)
            self.assertEqual(len(page2.json()), 1)
            self.assertNotEqual(page1.json()[0]["id"], page2.json()[0]["id"])

            # Pagination on /runs/{id}/samples
            samples_page = client.get(
                f"/api/v1/runs/{run_ids[0]}/samples?limit=2&offset=0"
            )
            self.assertEqual(samples_page.status_code, 200)
            self.assertEqual(len(samples_page.json()), 2)
            self.assertEqual(
                [s["sequence_number"] for s in samples_page.json()],
                [1, 2],
            )

            # Unknown run IDs return 404
            self.assertEqual(client.get("/api/v1/runs/missing").status_code, 404)
            self.assertEqual(
                client.get("/api/v1/runs/missing/samples").status_code,
                404,
            )

    def test_invalid_configs_return_422(self):

        invalid_payloads = [
            {"target_url": "http://127.0.0.1:9000/api", "authorized_target": False},
            {"target_url": "http://user:pass@127.0.0.1:9000/api", "authorized_target": True},
            {"target_url": "http://user%40domain:pass%3Aword@127.0.0.1/api", "authorized_target": True},
            {
                "target_url": "http://127.0.0.1:9000/api",
                "total_requests": 2,
                "concurrency": 5,
                "authorized_target": True,
            },
            {"target_url": "https://example.com/api", "authorized_target": True},
            {"target_url": "http://", "authorized_target": True},
            {"target_url": "http://[::1", "authorized_target": True},
            {"target_url": "http://localhost.attacker.example/api", "authorized_target": True},
            {"target_url": "http://169.254.169.254/latest/meta-data/", "authorized_target": True},
        ]

        with TestClient(app) as client:
            for payload in invalid_payloads:
                resp = client.post("/api/v1/runs", json=payload)
                self.assertEqual(resp.status_code, 422, msg=f"Payload: {payload}")

    def test_sensitive_credentials_not_persisted(self):

        async def fast_execution(config):
            return [], calculate_metrics([], duration_ms=10.0), 10.0

        with (
            patch("app.services.run_manager.execute_workload", new=fast_execution),
            TestClient(app) as client,
        ):
            resp = client.post(
                "/api/v1/runs",
                json={
                    "target_url": "http://127.0.0.1:9000/private?token=supersecret",
                    "headers": {
                        "Authorization": "Bearer secret-jwt",
                        "X-Api-Key": "secret-api-key",
                    },
                    "body": {"password": "secret-password"},
                    "total_requests": 1,
                    "concurrency": 1,
                    "authorized_target": True,
                },
            )
            self.assertEqual(resp.status_code, 202)
            run_id = resp.json()["id"]

            for _ in range(50):
                detail = client.get(f"/api/v1/runs/{run_id}")
                if detail.json()["status"] == "completed":
                    break
                time.sleep(0.02)

            detail_text = detail.text
            for secret in ("supersecret", "secret-jwt", "secret-api-key", "secret-password"):
                self.assertNotIn(secret, detail_text)

            with get_connection() as conn:
                row = conn.execute(
                    "SELECT * FROM runs WHERE id = ?",
                    (run_id,),
                ).fetchone()
                sample_rows = conn.execute(
                    "SELECT * FROM request_samples WHERE run_id = ?",
                    (run_id,),
                ).fetchall()
            self.assertEqual(
                row["target_label"],
                "http://127.0.0.1:9000",
            )
            persisted_text = repr(dict(row)) + repr(
                [dict(sample) for sample in sample_rows]
            )
            for secret in (
                "supersecret",
                "secret-jwt",
                "secret-api-key",
                "secret-password",
            ):
                self.assertNotIn(secret, persisted_text)


if __name__ == "__main__":
    unittest.main()
