"""Regression tests for hosted mode's sign-in pages. Synthetic credentials only."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from starlette.testclient import TestClient

from whoop_mcp import hosted

PUBLIC_URL = "https://whoop.example"
SECRET = "test-only-placeholder-secret-value"


class HostedSignInTests(unittest.TestCase):
    def setUp(self):
        self.token_path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tokens.json"
        self.exchanges = []

        def whoop(request):
            if request.url.path == "/oauth/oauth2/token":
                self.exchanges.append(request)
                return httpx.Response(200, json={
                    "access_token": "synthetic-access",
                    "refresh_token": "synthetic-refresh",
                    "expires_in": 3600,
                })
            raise AssertionError(f"Unexpected WHOOP API path: {request.url.path}")

        mock = httpx.AsyncClient(transport=httpx.MockTransport(whoop))
        with patch.object(httpx, "AsyncClient", return_value=mock):
            self.app = hosted.build_app(
                client_id="test-client",
                client_secret="test-client-secret",
                public_url=PUBLIC_URL,
                mcp_secret=SECRET,
                token_store_path=str(self.token_path),
            )

    def browser(self):
        """A separate cookie jar, like a separate browser. Skips the lifespan: no MCP calls here."""
        client = TestClient(self.app, base_url=PUBLIC_URL, follow_redirects=False)
        self.addCleanup(client.close)
        return client

    def start_sign_in(self, browser):
        reply = browser.post("/auth", data={"secret": SECRET})
        self.assertEqual(reply.status_code, 303)
        state = parse_qs(urlsplit(reply.headers["location"]).query)["state"][0]
        return reply, state

    def test_state_cookie_is_host_only_secure_and_http_only(self):
        reply, state = self.start_sign_in(self.browser())
        cookie = reply.headers["set-cookie"]
        self.assertTrue(cookie.startswith(f"__Host-{hosted.STATE_COOKIE}={state};"), cookie)
        for attribute in ("HttpOnly", "Secure", "Path=/", "SameSite=lax"):
            self.assertIn(attribute, cookie)
        self.assertNotIn("Domain=", cookie)

    def test_callback_from_another_browser_is_refused(self):
        _, state = self.start_sign_in(self.browser())
        stranger = self.browser()  # no cookie from the sign-in above
        reply = stranger.get("/auth/callback", params={"code": "synthetic-code", "state": state})
        self.assertEqual(reply.status_code, 400)
        self.assertEqual(self.exchanges, [])
        self.assertFalse(self.token_path.exists())

    def test_owner_browser_completes_sign_in_once(self):
        owner = self.browser()
        _, state = self.start_sign_in(owner)
        callback = {"code": "synthetic-code", "state": state}
        reply = owner.get("/auth/callback", params=callback)
        self.assertEqual(reply.status_code, 200)
        self.assertIn("Max-Age=0", reply.headers["set-cookie"])  # the state cookie is cleared
        self.assertEqual(len(self.exchanges), 1)
        self.assertEqual(owner.get("/auth/callback", params=callback).status_code, 400)

    def test_setup_pages_cannot_be_framed(self):
        browser = self.browser()
        for reply in (browser.get("/auth"), browser.post("/auth", data={"secret": "wrong"})):
            self.assertEqual(reply.headers["x-frame-options"], "DENY")
            self.assertEqual(reply.headers["x-content-type-options"], "nosniff")


class ConnectorSecretTests(unittest.TestCase):
    def test_secret_with_route_braces_is_refused(self):
        # Starlette would read "{token}" in the mount path as a wildcard path parameter.
        braced = "{token}" + "a" * 30
        with self.assertRaises(ValueError):
            hosted.build_app("id", "secret", PUBLIC_URL, braced, "unused.json")
        env = {
            "WHOOP_CLIENT_ID": "test-client",
            "WHOOP_CLIENT_SECRET": "test-client-secret",
            "PUBLIC_URL": PUBLIC_URL,
            "MCP_SECRET": braced,
        }
        with patch.dict(os.environ, env), patch("dotenv.load_dotenv"):
            with self.assertRaises(SystemExit):
                hosted.app_from_env()


if __name__ == "__main__":
    unittest.main()
