"""Regression tests for hosted mode's sign-in pages and startup settings. Synthetic credentials only."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import httpx
from mcp.types import LATEST_PROTOCOL_VERSION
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

    def test_setup_form_refuses_big_or_unexpected_bodies(self):
        # Anyone can post to /auth. Starlette's default limits let one request hold about 1 GB
        # of form fields in memory, or upload a file of any size, before the secret is checked.
        browser = self.browser()
        refused = {
            "a large extra field": {"data": {"secret": SECRET, "extra": "x" * 100_000}},
            "a secret longer than the field limit": {"data": {"secret": "x" * 5000}},
            "many fields": {"data": {"secret": SECRET, **{f"field{i}": "x" for i in range(50)}}},
            "a file upload": {"data": {"secret": SECRET}, "files": {"upload": ("a.bin", b"x" * 1000)}},
        }
        for name, kwargs in refused.items():
            with self.subTest(name):
                reply = browser.post("/auth", **kwargs)
                self.assertEqual(reply.status_code, 400)
                self.assertNotIn("location", reply.headers)
        # The setup page's own form still works.
        self.start_sign_in(browser)


class StartupSettingsTests(unittest.TestCase):
    """app_from_env: settings as an env file or a secret store delivers them."""

    def setUp(self):
        self.folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = {
            "WHOOP_CLIENT_ID": "test-client",
            "WHOOP_CLIENT_SECRET": "test-client-secret",
            "PUBLIC_URL": PUBLIC_URL,
            "MCP_SECRET": SECRET,
            "TOKEN_STORE_PATH": str(self.folder / "tokens.json"),
            "WHOOP_REFRESH_TOKEN": "",
        }
        self.enterContext(patch("dotenv.load_dotenv"))  # no .env from the working folder

    def app_from(self, **changes):
        with patch.dict(os.environ, {**self.settings, **changes}):
            return hosted.app_from_env()

    def refusal(self, **changes):
        with self.assertRaises(SystemExit) as caught:
            self.app_from(**changes)
        return str(caught.exception)

    def test_spaces_and_newlines_around_settings_are_ignored(self):
        # A trailing newline (as `echo secret > file` leaves for a secret store) or spaces in
        # MCP_SECRET used to become part of the connector path and of the /auth password.
        app = self.app_from(
            WHOOP_CLIENT_ID=" test-client\n",
            PUBLIC_URL=f"  {PUBLIC_URL}/\n",
            MCP_SECRET=f" {SECRET}\n",
        )
        with TestClient(app, base_url=PUBLIC_URL, follow_redirects=False) as client:
            reply = client.post("/auth", data={"secret": SECRET})
            self.assertEqual(reply.status_code, 303, reply.text)
            params = parse_qs(urlsplit(reply.headers["location"]).query)
            self.assertEqual(params["client_id"], ["test-client"])
            self.assertEqual(params["redirect_uri"], [f"{PUBLIC_URL}/auth/callback"])
            initialize = {
                "jsonrpc": "2.0", "id": 1, "method": "initialize",
                "params": {"protocolVersion": LATEST_PROTOCOL_VERSION, "capabilities": {},
                           "clientInfo": {"name": "probe", "version": "1"}},
            }
            headers = {"Accept": "application/json, text/event-stream"}
            reply = client.post(f"/{SECRET}/mcp", json=initialize, headers=headers)
            self.assertEqual(reply.status_code, 200, reply.text)

    def test_public_url_without_a_scheme_is_refused(self):
        # WHOOP would be sent "whoop.example/auth/callback", which matches no redirect URL.
        for value in ("whoop.example", "whoop.example/", "//whoop.example", "ftp://whoop.example"):
            with self.subTest(value):
                self.assertIn("PUBLIC_URL", self.refusal(PUBLIC_URL=value))

    def test_a_token_store_that_cannot_be_written_stops_the_start(self):
        # Otherwise the server starts, and the sign-in callback fails with a bare server error
        # or a refreshed token is kept only in memory, lost at the next restart.
        not_a_folder = self.folder / "not-a-folder"
        not_a_folder.write_text("", encoding="utf-8")
        cases = {
            "a file in place of the folder": not_a_folder / "tokens.json",
            "a folder in place of the file": self.folder,
            "an empty setting": "",
        }
        if os.name == "posix" and os.geteuid() != 0:
            read_only = self.folder / "read-only"
            read_only.mkdir(mode=0o500)
            self.addCleanup(read_only.chmod, 0o700)
            cases["a read-only folder"] = read_only / "tokens.json"
        for name, path in cases.items():
            with self.subTest(name):
                self.assertIn("TOKEN_STORE_PATH", self.refusal(TOKEN_STORE_PATH=str(path)))
        # A writable folder passes, and the check leaves nothing behind in it.
        self.app_from()
        self.assertEqual(sorted(p.name for p in self.folder.iterdir()), sorted(
            ["not-a-folder"] + (["read-only"] if "a read-only folder" in cases else [])
        ))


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
