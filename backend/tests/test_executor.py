import asyncio
import socket
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from unittest.mock import patch

import httpx
from pydantic import ValidationError

from app.engine.executor import execute_workload, validate_target
from app.schemas.run import RunConfig


def _config_for_target(target_url: str) -> RunConfig:
    return RunConfig(
        target_url=target_url,
        total_requests=1,
        concurrency=1,
        authorized_target=True,
    )


def _dns_result(address: str) -> tuple:
    if ":" in address:
        return (
            socket.AF_INET6,
            socket.SOCK_STREAM,
            socket.IPPROTO_TCP,
            "",
            (address, 0, 0, 0),
        )

    return (
        socket.AF_INET,
        socket.SOCK_STREAM,
        socket.IPPROTO_TCP,
        "",
        (address, 0),
    )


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
        requested_urls = []
        metadata_url = "http://169.254.169.254/latest/meta-data/"

        async def redirect_handler(request):
            requested_urls.append(str(request.url))
            return httpx.Response(
                302,
                headers={"Location": metadata_url},
                request=request,
            )

        transport = httpx.MockTransport(redirect_handler)
        original_async_client = httpx.AsyncClient

        class RedirectMockClient(original_async_client):
            def __init__(self, *args, **kwargs):
                super().__init__(*args, transport=transport, **kwargs)

        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/redirect",
            total_requests=2,
            concurrency=1,
            timeout_seconds=2.0,
            authorized_target=True,
        )

        with patch(
            "app.engine.executor.httpx.AsyncClient",
            RedirectMockClient,
        ):
            samples, metrics, _ = await execute_workload(config)

        self.assertEqual(metrics.failure_count, 2)
        self.assertTrue(
            all(
                sample.status_code == 302
                and sample.outcome == "http_error"
                for sample in samples
            )
        )
        self.assertEqual(len(requested_urls), 2)
        self.assertTrue(all(url.endswith("/redirect") for url in requested_urls))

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

    def test_validate_target_accepts_ipv4_and_ipv6_loopback(self):
        for target_url in (
            "http://127.0.0.1:9000/api",
            "http://[::1]:9000/api",
        ):
            with self.subTest(target_url=target_url):
                validate_target(_config_for_target(target_url))

    def test_validate_target_rejects_private_link_local_and_metadata_ips(self):
        target_urls = (
            "http://10.1.2.3/",
            "http://172.16.0.1/",
            "http://192.168.1.1/",
            "http://169.254.1.1/",
            "http://169.254.169.254/latest/meta-data/",
            "http://169.254.170.2/",
            "http://[fc00::1]/",
            "http://[fd00:ec2::254]/",
            "http://[fe80::1]/",
            "http://[::]/",
            "http://[2001:4860:4860::8888]/",
        )

        for target_url in target_urls:
            with self.subTest(target_url=target_url):
                with self.assertRaises(ValueError):
                    validate_target(_config_for_target(target_url))

    def test_validate_target_rejects_loopback_hostname_spoofing(self):
        target_urls = (
            "http://localhost.attacker.example/",
            "http://attacker-localhost.example/",
            "http://127.0.0.1.attacker.example/",
            "http://localhost./",
        )

        for target_url in target_urls:
            with self.subTest(target_url=target_url):
                with self.assertRaises(ValueError):
                    validate_target(_config_for_target(target_url))

    def test_validate_target_rejects_malformed_and_credential_urls(self):
        target_urls = (
            "not-a-url",
            "http://",
            "http://[::1",
            "ftp://localhost/",
            "http://user:password@127.0.0.1/",
            "http://user%40domain:pass%3Aword@127.0.0.1/",
        )

        for target_url in target_urls:
            with self.subTest(target_url=target_url):
                with self.assertRaises(ValidationError):
                    _config_for_target(target_url)

    def test_localhost_dns_must_resolve_only_to_loopback(self):
        config = _config_for_target("http://localhost:9000/api")
        loopback_answers = [
            _dns_result("127.0.0.1"),
            _dns_result("::1"),
        ]

        with patch(
            "app.engine.executor.socket.getaddrinfo",
            return_value=loopback_answers,
        ) as resolver:
            validate_target(config)

        resolver.assert_called_once_with(
            "localhost",
            config.target_url.port,
            type=socket.SOCK_STREAM,
        )

        unsafe_answers = (
            [_dns_result("10.0.0.5")],
            [_dns_result("127.0.0.1"), _dns_result("8.8.8.8")],
            [_dns_result("127.0.0.1"), _dns_result("169.254.169.254")],
            [],
        )
        for answers in unsafe_answers:
            with self.subTest(answers=answers):
                with (
                    patch(
                        "app.engine.executor.socket.getaddrinfo",
                        return_value=answers,
                    ),
                    self.assertRaises(ValueError),
                ):
                    validate_target(config)

    def test_localhost_dns_resolution_failure_is_rejected(self):
        config = _config_for_target("http://localhost:9000/api")
        with (
            patch(
                "app.engine.executor.socket.getaddrinfo",
                side_effect=socket.gaierror("synthetic resolver failure"),
            ),
            self.assertRaises(ValueError),
        ):
            validate_target(config)

    async def test_request_error_details_are_not_logged_or_persisted(self):
        secret = "synthetic-bearer-secret"
        config = RunConfig(
            target_url=f"http://127.0.0.1:{self.port}/ok",
            headers={"Authorization": f"Bearer {secret}"},
            total_requests=1,
            concurrency=1,
            timeout_seconds=1.0,
            authorized_target=True,
        )

        with (
            patch(
                "httpx.AsyncClient.request",
                side_effect=httpx.ConnectError(
                    f"connection failed with {secret}"
                ),
            ),
            self.assertNoLogs("app.engine.executor", level="DEBUG"),
        ):
            samples, _, _ = await execute_workload(config)

        self.assertEqual(samples[0].error_type, "ConnectError")
        self.assertNotIn(secret, repr(samples[0]))


if __name__ == "__main__":
    unittest.main()
