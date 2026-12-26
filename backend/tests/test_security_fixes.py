import os
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from app.auth.session import create_session, create_signed_token, upsert_google_user
from app.config import settings, validate_startup_secrets
from app.db.crypto import decrypt_field
from app.db.database import get_connection, initialize_database
from app.engine.executor import PinnedAsyncHTTPTransport, validate_target
from app.main import app
from app.schemas.run import RunConfig


class TestSecurityFixes(unittest.TestCase):
    def test_validate_target_accepts_public_domain_and_rejects_blocked_targets(self):
        with patch("app.engine.executor.socket.getaddrinfo") as mock_dns:
            mock_dns.return_value = [
                (2, 1, 6, "", ("93.184.216.34", 443)),
            ]
            allowed_cfg = RunConfig(
                target_url="https://api.example.com/v1/health",
                authorized_target=True,
            )
            self.assertEqual(validate_target(allowed_cfg), ["93.184.216.34"])

            # Optional explicit allowlist still restricts when configured
            prev_domains = settings.allowed_external_domains
            try:
                settings.allowed_external_domains = {"httpbin.org"}
                with self.assertRaises(ValueError):
                    validate_target(allowed_cfg)
            finally:
                settings.allowed_external_domains = prev_domains

        for bad_url in [
            "https://93.184.216.34/api",
            "https://irs.gov/taxes",
            "https://mybank.com/login",
            "https://httpbin.org/reset-password?token=abc",
            "https://bit.ly/3xyz",
            "http://10.0.0.1/internal",
            "http://169.254.169.254/latest/meta-data/",
            "http://[::ffff:169.254.169.254]/",
        ]:
            cfg = RunConfig(target_url=bad_url, authorized_target=True)
            with self.assertRaises(ValueError, msg=f"Should reject {bad_url}"):
                validate_target(cfg)

    def test_forbidden_headers_and_external_ddos_caps(self):
        with self.assertRaises(ValueError):
            RunConfig(
                target_url="https://httpbin.org/get",
                headers={"Host": "spoofed.example"},
                authorized_target=True,
            )

        with self.assertRaises(ValueError):
            RunConfig(
                target_url="https://httpbin.org/get",
                headers={"X-Forwarded-Host": "spoofed.example"},
                authorized_target=True,
            )

        with self.assertRaises(ValueError):
            RunConfig(
                target_url="https://httpbin.org/get",
                total_requests=settings.max_external_requests + 1,
                concurrency=1,
                authorized_target=True,
            )

        with self.assertRaises(ValueError):
            RunConfig(
                target_url="https://httpbin.org/get",
                total_requests=20,
                concurrency=settings.max_external_concurrency + 1,
                authorized_target=True,
            )

    def test_payload_byte_limits(self):
        oversized_headers = {"X-Pad": "a" * (settings.max_header_bytes + 1)}
        with self.assertRaises(ValueError):
            RunConfig(
                target_url="http://127.0.0.1:8000",
                headers=oversized_headers,
                authorized_target=True,
            )

        oversized_body = {"data": "b" * (settings.max_request_body_bytes + 1)}
        with self.assertRaises(ValueError):
            RunConfig(
                target_url="http://127.0.0.1:8000",
                method="POST",
                body=oversized_body,
                authorized_target=True,
            )

    def test_pinned_transport_sets_host_and_sni(self):
        transport = PinnedAsyncHTTPTransport(
            pinned_ip="93.184.216.34",
            original_host="example.com",
            original_port=8443,
        )
        captured = {}

        async def fake_super(self_arg, request: httpx.Request) -> httpx.Response:
            captured["url"] = str(request.url)
            captured["host"] = request.headers.get("Host")
            captured["sni"] = request.extensions.get("sni_hostname")
            return httpx.Response(200, request=request)

        with patch.object(httpx.AsyncHTTPTransport, "handle_async_request", fake_super):
            import asyncio

            req = httpx.Request("GET", "https://example.com:8443/v1/ping")
            asyncio.run(transport.handle_async_request(req))

        self.assertEqual(captured["url"], "https://93.184.216.34:8443/v1/ping")
        self.assertEqual(captured["host"], "example.com:8443")
        self.assertEqual(captured["sni"], "example.com")


class TestAuthAndIsolation(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.tmp_dir.name, "test.db")
        self.prev_db = os.environ.get("TRACEBENCH_DB_PATH")
        os.environ["TRACEBENCH_DB_PATH"] = self.db_path
        initialize_database()

    def tearDown(self):
        if self.prev_db is None:
            os.environ.pop("TRACEBENCH_DB_PATH", None)
        else:
            os.environ["TRACEBENCH_DB_PATH"] = self.prev_db
        self.tmp_dir.cleanup()

    def test_unauthenticated_rejected_and_user_isolation(self):
        with TestClient(app) as client:
            res = client.get("/api/v1/runs")
            self.assertEqual(res.status_code, 401)

            user_a = upsert_google_user("sub-a", "a@example.com", "User A")
            user_b = upsert_google_user("sub-b", "b@example.com", "User B")

            sid_a = create_session(user_a.id)
            sid_b = create_session(user_b.id)
            token_a = create_signed_token({"uid": user_a.id, "sid": sid_a}, 3600)
            token_b = create_signed_token({"uid": user_b.id, "sid": sid_b}, 3600)

            client.cookies.set(settings.session_cookie_name, token_a)
            me_res = client.get("/api/auth/me")
            self.assertEqual(me_res.status_code, 200)
            self.assertEqual(me_res.json()["email"], "a@example.com")
            self.assertEqual(me_res.headers.get("X-Frame-Options"), "DENY")
            self.assertEqual(me_res.headers.get("X-Content-Type-Options"), "nosniff")

            # Cross-origin POST is blocked by CSRF origin check
            csrf_res = client.post(
                "/api/v1/runs",
                headers={"Origin": "https://evil.example"},
                json={},
            )
            self.assertEqual(csrf_res.status_code, 403)

            # User A creates a run (mocking start_run to avoid real HTTP)
            with patch.object(
                app.state.run_manager,
                "start_run",
                return_value="run-a-1",
            ):
                create_res = client.post(
                    "/api/v1/runs",
                    json={
                        "target_url": "https://httpbin.org/get",
                        "total_requests": 1,
                        "concurrency": 1,
                        "authorized_target": True,
                    },
                )
                self.assertEqual(create_res.status_code, 202)

            # Sanitized error report targets configured recipient without leaking internals
            rep_res = client.post(
                "/api/v1/reports",
                json={"message": "Something is not working", "context": "Workspace"},
            )
            self.assertEqual(rep_res.status_code, 200)
            rep_data = rep_res.json()
            self.assertEqual(rep_data["recipient"], "smarthsharmasharma@gmail.com")
            self.assertIn("mailto:smarthsharmasharma@gmail.com", rep_data["mailto_url"])

            # User B cannot see User A's run
            client.cookies.set(settings.session_cookie_name, token_b)
            list_b = client.get("/api/v1/runs")
            self.assertEqual(list_b.status_code, 200)
            self.assertEqual(list_b.json(), [])

            # Logout revokes session server-side even if old cookie is replayed
            logout_res = client.post("/api/auth/logout")
            self.assertEqual(logout_res.status_code, 200)
            client.cookies.set(settings.session_cookie_name, token_b)
            self.assertEqual(client.get("/api/auth/me").status_code, 401)

            # OAuth callback error redirects cleanly instead of 422
            err_cb = client.get("/api/auth/callback?error=access_denied", follow_redirects=False)
            self.assertEqual(err_cb.status_code, 302)

            # Verify PII and error_reports are encrypted at rest in SQLite
            with get_connection() as conn:
                user_row = conn.execute(
                    "SELECT google_sub, email, name FROM users WHERE id = ?",
                    (user_a.id,),
                ).fetchone()
                self.assertNotEqual(user_row["google_sub"], "sub-a")
                self.assertTrue(user_row["email"].startswith("enc:v1:"))
                self.assertEqual(decrypt_field(user_row["email"]), "a@example.com")

                rep_row = conn.execute(
                    "SELECT user_message, safe_summary FROM error_reports ORDER BY created_at DESC LIMIT 1"
                ).fetchone()
                self.assertTrue(rep_row["user_message"].startswith("enc:v1:"))
                self.assertTrue(rep_row["safe_summary"].startswith("enc:v1:"))

    def test_production_startup_fails_closed_without_secrets(self):
        prev_env = settings.env
        try:
            settings.env = "production"
            with patch.dict(os.environ, {}, clear=True):
                with self.assertRaises(RuntimeError):
                    validate_startup_secrets()
        finally:
            settings.env = prev_env
