import asyncio
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

from app.engine.executor import execute_workload, validate_target
from app.schemas.run import RunConfig


class _TestHandler(BaseHTTPRequestHandler):

    def do_GET(self):
        if self.path == "/ok":
            body = b'{"status":"ok"}'
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        elif self.path == "/error":
            self.send_response(500)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/slow":
            time.sleep(0.25)
            self.send_response(200)
            self.send_header("Content-Length", "0")
            self.end_headers()
        elif self.path == "/redirect":
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1/ok")
            self.send_header("Content-Length", "0")
            self.end_headers()
        else:
            self.send_response(404)
            self.send_header("Content-Length", "0")
            self.end_headers()

    def log_message(self, format, *args):
        return


def _get_unused_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class TestExecutor(unittest.IsolatedAsyncioTestCase):

    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), _TestHandler)
        cls.port = cls.server.server_address[1]
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join(timeout=2)

    async def test_execute_workload_success_and_sequence_numbers(self):

        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/ok",
            total_requests=10,
            concurrency=3,
            timeout_seconds=2.0,
            authorized_target=True,
        )

        samples, metrics, duration_ms = await execute_workload(config)

        self.assertGreater(duration_ms, 0)
        self.assertEqual(len(samples), 10)
        self.assertEqual([s.sequence_number for s in samples], list(range(1, 11)))
        self.assertEqual(metrics.completed_count, 10)
        self.assertEqual(metrics.success_count, 10)
        self.assertEqual(metrics.failure_count, 0)

    async def test_execute_workload_http_error(self):

        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/error",
            total_requests=4,
            concurrency=2,
            timeout_seconds=2.0,
            authorized_target=True,
        )

        samples, metrics, _ = await execute_workload(config)

        self.assertEqual(metrics.completed_count, 4)
        self.assertEqual(metrics.success_count, 0)
        self.assertEqual(metrics.failure_count, 4)
        self.assertTrue(all(s.outcome == "http_error" and s.status_code == 500 for s in samples))

    async def test_execute_workload_timeout_classification(self):

        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/slow",
            total_requests=2,
            concurrency=2,
            timeout_seconds=0.05,
            authorized_target=True,
        )

        samples, metrics, _ = await execute_workload(config)

        self.assertEqual(metrics.completed_count, 2)
        self.assertEqual(metrics.timeout_count, 2)
        self.assertEqual(metrics.failure_count, 2)
        self.assertTrue(all(s.outcome == "timeout" for s in samples))

    async def test_execute_workload_network_error_classification(self):

        import httpx

        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/ok",
            total_requests=2,
            concurrency=1,
            timeout_seconds=1.0,
            authorized_target=True,
        )

        with patch(
            "httpx.AsyncClient.request",
            side_effect=httpx.ConnectError("connection refused"),
        ):
            samples, metrics, _ = await execute_workload(config)

        self.assertEqual(metrics.completed_count, 2)
        self.assertEqual(metrics.failure_count, 2)
        self.assertEqual(metrics.timeout_count, 0)
        self.assertTrue(all(s.outcome == "network_error" for s in samples))

    async def test_execute_workload_does_not_follow_redirects(self):

        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/redirect",
            total_requests=2,
            concurrency=1,
            timeout_seconds=2.0,
            authorized_target=True,
        )

        samples, metrics, _ = await execute_workload(config)

        self.assertEqual(metrics.failure_count, 2)
        self.assertTrue(all(s.status_code == 302 and s.outcome == "http_error" for s in samples))

    async def test_execute_workload_cancellation_cleans_up(self):

        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/slow",
            total_requests=10,
            concurrency=2,
            timeout_seconds=2.0,
            authorized_target=True,
        )

        task = asyncio.create_task(execute_workload(config))
        await asyncio.sleep(0.05)
        task.cancel()

        with self.assertRaises(asyncio.CancelledError):
            await asyncio.wait_for(task, timeout=2.0)

    async def test_worker_exception_propagates_without_hanging(self):

        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/ok",
            total_requests=4,
            concurrency=2,
            timeout_seconds=2.0,
            authorized_target=True,
        )

        with patch("httpx.AsyncClient.request", side_effect=RuntimeError("unexpected boom")):
            with self.assertRaises(ExceptionGroup):
                await asyncio.wait_for(execute_workload(config), timeout=2.0)

    def test_validate_target_rejects_non_localhost(self):

        config = RunConfig(
            target_url="https://example.com/api",
            total_requests=1,
            concurrency=1,
            authorized_target=True,
        )

        with self.assertRaises(ValueError):
            validate_target(config)


if __name__ == "__main__":
    unittest.main()
