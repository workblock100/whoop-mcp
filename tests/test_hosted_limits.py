"""Hosted mode's https check on PUBLIC_URL and its limit on attempts at the connector secret.

Synthetic credentials only. No test here gets past the connector secret to a tool, so WHOOP is
never called.
"""
import os
import secrets
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

from mcp.types import LATEST_PROTOCOL_VERSION
from starlette.testclient import TestClient

from whoop_mcp import hosted

PUBLIC_URL = "https://whoop.example"
SECRET = "synthetic-connector-secret-for-tests"
LIMIT = hosted.ATTEMPT_LIMIT
WINDOW = hosted.ATTEMPT_WINDOW


def wrong_secret(client, **kwargs):
    return client.post("/auth", data={"secret": "not-the-secret"}, **kwargs)


def right_secret(client, **kwargs):
    return client.post("/auth", data={"secret": SECRET}, **kwargs)


class SettingsTestCase(unittest.TestCase):
    """app_from_env with every setting in the environment and no .env file."""

    def setUp(self):
        folder = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.settings = {
            "WHOOP_CLIENT_ID": "test-client",
            "WHOOP_CLIENT_SECRET": "test-client-secret",
            "PUBLIC_URL": PUBLIC_URL,
            "MCP_SECRET": secrets.token_urlsafe(32),
            "TOKEN_STORE_PATH": str(folder / "tokens.json"),
            "WHOOP_REFRESH_TOKEN": "",
            "CLIENT_IP_HEADER": "",
            "FLY_APP_NAME": "",
        }
        self.enterContext(patch("dotenv.load_dotenv"))

    def app_from(self, **changes):
        with patch.dict(os.environ, {**self.settings, **changes}):
            return hosted.app_from_env()

    def refusal(self, **changes):
        with self.assertRaises(SystemExit) as caught:
            self.app_from(**changes)
        return str(caught.exception)


class PublicUrlTests(SettingsTestCase):
    def test_an_http_public_url_is_refused_outside_local_development(self):
        # Over plain http the connector secret, typed at /auth, and WHOOP's authorization code
        # cross the network unencrypted, and the state cookie can't be Secure or __Host-.
        for value in (
            "http://whoop.example",
            "http://whoop.example:8080",
            "http://192.168.1.20:8080",
            "http://127.0.0.2:8080",
            "http://localhost.whoop.example",
            "http://localhost@whoop.example",
        ):
            with self.subTest(value):
                message = self.refusal(PUBLIC_URL=value)
                self.assertIn("PUBLIC_URL must start with https://", message)
                self.assertIn("localhost, 127.0.0.1 or [::1]", message)

    def test_http_on_this_machine_is_accepted_for_local_development(self):
        for value in (
            "http://localhost:8080",
            "http://LOCALHOST:8080",
            "http://localhost",
            "http://127.0.0.1:8080",
            "http://[::1]:8080",
        ):
            with self.subTest(value):
                client = TestClient(self.app_from(PUBLIC_URL=value), base_url=value, follow_redirects=False)
                self.addCleanup(client.close)
                reply = client.post("/auth", data={"secret": self.settings["MCP_SECRET"]})
                self.assertEqual(reply.status_code, 303, reply.text)
                redirect_uri = parse_qs(urlsplit(reply.headers["location"]).query)["redirect_uri"]
                self.assertEqual(redirect_uri, [f"{value}/auth/callback"])


class ConnectorAuthSettingTests(SettingsTestCase):
    def test_unsupported_or_blank_modes_never_enable_path_auth(self):
        for value in ("", "none", "bearr"):
            with self.subTest(value):
                self.assertIn("MCP_AUTH_MODE", self.refusal(MCP_AUTH_MODE=value))

    def test_bearer_keys_must_fit_a_single_header_value(self):
        for suffix in (" invalid", ",second", "\nnext", "é"):
            secret = self.settings["MCP_SECRET"] + suffix
            with self.subTest(suffix=suffix):
                message = self.refusal(MCP_AUTH_MODE="bearer", MCP_SECRET=secret)
                self.assertIn("MCP_SECRET", message)
                self.assertNotIn(secret, message)

    def test_environment_selects_exactly_one_endpoint(self):
        secret = self.settings["MCP_SECRET"]
        for mode, path_status, header_status in (("path", 200, 404), (" Bearer ", 404, 401)):
            with self.subTest(mode=mode), TestClient(
                self.app_from(MCP_AUTH_MODE=mode), base_url=PUBLIC_URL, follow_redirects=False
            ) as client:
                headers = {"Accept": "application/json, text/event-stream"}
                initialize = {
                    "jsonrpc": "2.0", "id": 1, "method": "initialize",
                    "params": {"protocolVersion": LATEST_PROTOCOL_VERSION, "capabilities": {},
                               "clientInfo": {"name": "probe", "version": "1"}},
                }
                response = client.post(f"/{secret}/mcp", headers=headers, json=initialize)
                self.assertEqual(response.status_code, path_status)
                self.assertEqual(client.post("/mcp", headers=headers, json=initialize).status_code, header_status)
                if header_status == 401:
                    headers["Authorization"] = f"bearer {secret}"
                    self.assertEqual(client.post("/mcp", headers=headers, json=initialize).status_code, 200)


class ClientIpHeaderSettingTests(SettingsTestCase):
    def test_only_the_headers_known_proxies_set_are_accepted(self):
        for value in ("X-Real-IP", "Forwarded", "True-Client-IP", "Fly-Client-IP, CF-Connecting-IP"):
            with self.subTest(value):
                self.assertIn("CLIENT_IP_HEADER", self.refusal(CLIENT_IP_HEADER=value))

    def test_attempts_are_counted_per_address_in_the_proxys_header(self):
        cases = {
            "Fly.io, where Fly-Client-IP is the default": ({"FLY_APP_NAME": "whoop-mcp-test"}, "Fly-Client-IP"),
            "a Cloudflare tunnel": ({"CLIENT_IP_HEADER": "CF-Connecting-IP"}, "CF-Connecting-IP"),
            "Caddy or nginx": ({"CLIENT_IP_HEADER": "x-forwarded-for"}, "X-Forwarded-For"),
        }
        for name, (settings, header) in cases.items():
            with self.subTest(name):
                client = TestClient(self.app_from(**settings), base_url=PUBLIC_URL, follow_redirects=False)
                self.addCleanup(client.close)
                guesser, owner = {header: "198.51.100.1"}, {header: "198.51.100.2"}
                for _ in range(LIMIT):
                    self.assertEqual(wrong_secret(client, headers=guesser).status_code, 403)
                self.assertEqual(wrong_secret(client, headers=guesser).status_code, 429)
                owner_reply = client.post("/auth", data={"secret": self.settings["MCP_SECRET"]}, headers=owner)
                self.assertEqual(owner_reply.status_code, 303)

    def test_without_a_proxy_a_client_cannot_choose_the_address_it_is_counted_against(self):
        # With no CLIENT_IP_HEADER and not on Fly.io, a header the client sends is its own
        # invention: changing it for each guess must not start a new count.
        client = TestClient(self.app_from(), base_url=PUBLIC_URL, follow_redirects=False)
        self.addCleanup(client.close)
        for attempt in range(LIMIT):
            invented = f"203.0.113.{attempt}"
            headers = {"Fly-Client-IP": invented, "CF-Connecting-IP": invented, "X-Forwarded-For": invented}
            self.assertEqual(wrong_secret(client, headers=headers).status_code, 403)
        self.assertEqual(wrong_secret(client, headers={"CF-Connecting-IP": "203.0.113.250"}).status_code, 429)


class AttemptLimitTests(unittest.TestCase):
    """build_app with a limiter on a clock the test moves."""

    def setUp(self):
        self.token_path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tokens.json"
        self.now = 1000.0

    def start(self, client_ip_header=None, auth_mode="path", **limits):
        self.limiter = hosted.AttemptLimiter(clock=lambda: self.now, **limits)
        app = hosted.build_app(
            client_id="test-client",
            client_secret="test-client-secret",
            public_url=PUBLIC_URL,
            mcp_secret=SECRET,
            token_store_path=str(self.token_path),
            client_ip_header=client_ip_header,
            auth_mode=auth_mode,
            limiter=self.limiter,
        )
        client = TestClient(app, base_url=PUBLIC_URL, follow_redirects=False)
        self.addCleanup(client.close)
        return client

    def assert_blocked(self, reply, seconds):
        self.assertEqual(reply.status_code, 429, reply.text)
        self.assertEqual(reply.headers["retry-after"], str(seconds))
        self.assertIn("no-store", reply.headers["cache-control"])
        self.assertIn("Too many attempts at the connector secret", reply.text)

    def test_rejected_bearer_keys_and_sign_in_share_the_limit(self):
        client = self.start(auth_mode="bearer", limit=2)
        # Discovery without a key is allowed to get a challenge without spending an attempt.
        for _ in range(3):
            self.assertEqual(client.post("/mcp").status_code, 401)
        self.assertEqual(wrong_secret(client).status_code, 403)
        self.assertEqual(client.get("/mcp", headers={"Authorization": "Bearer wrong"}).status_code, 401)
        self.assert_blocked(client.post("/mcp", headers={"Authorization": f"Bearer {SECRET}"}), WINDOW)
        self.assert_blocked(right_secret(client), WINDOW)
        self.assertEqual(client.get("/health").json(), {"ok": True})
        self.now += WINDOW
        self.assertEqual(right_secret(client).status_code, 303)

    def test_the_limit_trips_spares_health_and_the_callback_and_lifts_after_the_window(self):
        client = self.start()
        for _ in range(LIMIT):
            self.assertEqual(wrong_secret(client).status_code, 403)
        # Every path answers 429 now, the right secret and the right connector URL included:
        # a guesser who still got through with the right one could tell it from wrong ones.
        self.assert_blocked(right_secret(client), WINDOW)
        self.assertIn(f"Try again in {WINDOW // 60} minutes.", right_secret(client).text)
        self.assert_blocked(client.get("/auth"), WINDOW)
        self.assert_blocked(client.get("/"), WINDOW)
        self.assert_blocked(client.post(f"/{SECRET}/mcp", json={}), WINDOW)
        # The platform's health checks and a sign-in already past the secret still get answers.
        self.assertEqual(client.get("/health").json(), {"ok": True})
        callback = client.get("/auth/callback", params={"code": "synthetic-code", "state": "synthetic-state"})
        self.assertEqual(callback.status_code, 400)
        self.now += WINDOW - 59.5
        reply = right_secret(client)
        self.assert_blocked(reply, 60)
        self.assertIn("Try again in 1 minute.", reply.text)
        self.now += 59.5
        self.assertEqual(right_secret(client).status_code, 303)

    def test_guessed_connector_urls_count_and_other_unknown_paths_dont(self):
        client = self.start()
        # Paths too short to be a connector secret, and wrong paths under the right one: a
        # browser's favicon request, OAuth discovery, scanners, a mistyped tool path.
        noise = [
            "/favicon.ico",
            "/robots.txt",
            "/.well-known/oauth-protected-resource",
            "/.well-known/oauth-authorization-server",
            "/wp-login.php",
            f"/auth/{SECRET}x",
            f"/{SECRET}/not-mcp",
        ]
        for _ in range(LIMIT):
            for path in noise:
                self.assertEqual(client.get(path).status_code, 404, path)
        self.assertEqual(self.limiter.windows, {})
        guesses = [SECRET[:-1], SECRET + "x", "x" + SECRET, SECRET.swapcase(), secrets.token_urlsafe(32)]
        for attempt in range(LIMIT):
            path = f"/{guesses[attempt % len(guesses)]}/mcp"
            self.assertEqual(client.post(path, json={}).status_code, 404)
        self.assert_blocked(client.post(f"/{secrets.token_urlsafe(32)}/mcp", json={}), WINDOW)
        self.assert_blocked(client.get("/favicon.ico"), WINDOW)

    def test_each_client_address_has_its_own_count(self):
        client = self.start(client_ip_header="CF-Connecting-IP")
        visitor = {"CF-Connecting-IP": "203.0.113.7"}
        with self.assertLogs("whoop_mcp", "WARNING") as logs:
            for _ in range(LIMIT):
                self.assertEqual(wrong_secret(client, headers=visitor).status_code, 403)
        self.assertEqual(len(logs.records), 1)
        self.assertNotIn("203.0.113.7", logs.output[0])  # the log names no address
        self.assert_blocked(wrong_secret(client, headers=visitor), WINDOW)
        self.assertEqual(right_secret(client, headers={"CF-Connecting-IP": "203.0.113.8"}).status_code, 303)
        # No header, or one with no address in it: counted against the connection's address.
        self.assertEqual(right_secret(client).status_code, 303)
        self.assertEqual(right_secret(client, headers={"CF-Connecting-IP": "unknown"}).status_code, 303)
        self.assertIn("testclient", self.limiter.windows)
        # One IPv6 client usually holds a whole /64, so the /64 is what is counted.
        for _ in range(LIMIT):
            wrong_secret(client, headers={"CF-Connecting-IP": "2001:db8:5:6::1"})
        self.assert_blocked(right_secret(client, headers={"CF-Connecting-IP": "2001:db8:5:6:ffff::2"}), WINDOW)
        self.assertEqual(right_secret(client, headers={"CF-Connecting-IP": "2001:db8:5:7::1"}).status_code, 303)

    def test_x_forwarded_for_counts_the_address_the_proxy_added(self):
        # Caddy replaces the header with the client's address; nginx with
        # $proxy_add_x_forwarded_for appends it to whatever the client sent. Either way the
        # last entry is the proxy's, and entries before it are the client's to invent.
        client = self.start(client_ip_header="X-Forwarded-For")
        for attempt in range(LIMIT):
            invented = {"X-Forwarded-For": f"198.51.100.{attempt}, 203.0.113.9"}
            self.assertEqual(wrong_secret(client, headers=invented).status_code, 403)
        self.assert_blocked(right_secret(client, headers={"X-Forwarded-For": "203.0.113.9"}), WINDOW)
        neighbour = {"X-Forwarded-For": "203.0.113.9, 203.0.113.10"}
        self.assertEqual(right_secret(client, headers=neighbour).status_code, 303)

    def test_the_number_of_tracked_addresses_stays_within_the_cap(self):
        client = self.start(client_ip_header="CF-Connecting-IP", max_addresses=50)
        for number in range(400):
            address = f"10.0.{number // 250}.{number % 250 + 1}"
            self.assertEqual(wrong_secret(client, headers={"CF-Connecting-IP": address}).status_code, 403)
            self.assertLessEqual(len(self.limiter.windows), 50)
        # The newest addresses are the ones kept.
        self.assertEqual(list(self.limiter.windows)[-1], "10.0.1.150")
        # Windows that have ended are dropped before live ones.
        self.now += WINDOW
        self.limiter.record("192.0.2.1")
        self.assertEqual(list(self.limiter.windows), ["192.0.2.1"])


if __name__ == "__main__":
    unittest.main()
