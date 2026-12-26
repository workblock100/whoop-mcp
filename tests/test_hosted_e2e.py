"""End-to-end tests for hosted mode (Streamable HTTP), with WHOOP's OAuth and API faked.

Each test builds the app with `whoop_mcp.hosted.build_app` and drives it through Starlette's
TestClient the way the owner's browser and an MCP client would. Every request the server sends
to WHOOP is answered by `FakeWhoop` through `httpx.MockTransport`, so nothing leaves the
machine. After every test, each response the server sent and each log record it wrote are
searched for the client secret, the connector secret and every code and token FakeWhoop issued.
"""
import asyncio
import contextlib
import itertools
import json
import logging
import os
import secrets
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, parse_qsl, urlsplit

import httpx
from mcp.types import LATEST_PROTOCOL_VERSION
from starlette.testclient import TestClient

from whoop_mcp import hosted
from whoop_mcp.client import DEFAULT_SCOPES
from whoop_mcp.tools import CYCLE, INSTRUCTIONS, RECOVERY, SLEEP, WORKOUT

PUBLIC_HOST = "connector.example"
PUBLIC_URL = f"https://{PUBLIC_HOST}"
REDIRECT_URI = f"{PUBLIC_URL}/auth/callback"
CLIENT_ID = "synthetic-client-id"
PROFILE_PATH = "/developer/v2/user/profile/basic"
HOUR = 3_600_000

# Synthetic records in the shape of WHOOP's v2 API.
PROFILE = {"user_id": 10129, "email": "athlete@example.com", "first_name": "Synthetic", "last_name": "Athlete"}
CYCLE_RECORD = {
    "id": 93845, "start": "2026-01-05T04:00:00.000Z", "end": None, "score_state": "SCORED",
    "score": {"strain": 11.2, "kilojoule": 8288.3, "average_heart_rate": 68, "max_heart_rate": 141},
}
RECOVERY_RECORD = {
    "cycle_id": 93845, "sleep_id": "sleep-1", "created_at": "2026-01-05T11:25:44.774Z",
    "score_state": "SCORED",
    "score": {"recovery_score": 72, "resting_heart_rate": 52, "hrv_rmssd_milli": 61.5},
}
SLEEP_RECORD = {
    "id": "sleep-1", "start": "2026-01-05T03:10:00.000Z", "nap": False, "score_state": "SCORED",
    "score": {
        "stage_summary": {
            "total_light_sleep_time_milli": 4 * HOUR,
            "total_slow_wave_sleep_time_milli": 2 * HOUR,
            "total_rem_sleep_time_milli": int(1.5 * HOUR),
        },
        "sleep_performance_percentage": 91,
    },
}
WORKOUT_RECORD = {
    "id": "workout-1", "start": "2026-01-05T17:00:00.000Z", "sport_name": "running",
    "score_state": "SCORED", "score": {"strain": 8.4},
}
API_DATA = {
    PROFILE_PATH: PROFILE,
    CYCLE: {"records": [CYCLE_RECORD], "next_token": None},
    RECOVERY: {"records": [RECOVERY_RECORD], "next_token": None},
    SLEEP: {"records": [SLEEP_RECORD], "next_token": None},
    WORKOUT: {"records": [WORKOUT_RECORD], "next_token": None},
}
# Three workouts, one to a page, for a call that makes three requests one after another.
WORKOUT_PAGES = [[dict(WORKOUT_RECORD, id=f"workout-{n}")] for n in (1, 2, 3)]
# A standard OAuth 2.0 error body (RFC 6749, section 5.2). WHOOP's docs don't show theirs.
INVALID_GRANT = {
    "error": "invalid_grant",
    "error_description": "The provided authorization grant or refresh token is invalid, expired or revoked.",
}
LOG_FORMAT = logging.Formatter("%(levelname)s %(name)s %(message)s")


class FakeWhoop:
    """WHOOP's token endpoint and v2 API, as hosted mode uses them.

    As developer.whoop.com describes: a refresh returns a new refresh token and the old one
    stops working, and an API request with an expired or invalid access token gets a 401.
    """

    def __init__(self, client_id, client_secret):
        self.client_id = client_id
        self.client_secret = client_secret
        self.expires_in = 3600
        self.token_delay = 0.0  # seconds the token endpoint takes to answer
        self.unreachable = False
        self.codes = {}  # unused authorization code -> the redirect_uri it was issued for
        self.valid_access = set()
        self.valid_refresh = set()
        self.access_issued = []  # every access token, oldest first
        self.refresh_issued = []  # every refresh token, oldest first
        self.labels = {}  # every code and token issued -> a name to report a leak by
        self.token_requests = []  # form fields of each token endpoint request
        self.api_requests = []  # (path, bearer token, status) of each API request
        self.pages = {}  # path -> its records in pages, served in place of API_DATA's one page

    def _new(self, kind):
        value = f"synthetic-{kind}-{secrets.token_hex(12)}"
        self.labels[value] = f"{kind} #{sum(1 for v in self.labels.values() if v.startswith(kind)) + 1}"
        return value

    def issue_code(self, redirect_uri=REDIRECT_URI):
        code = self._new("authorization-code")
        self.codes[code] = redirect_uri
        return code

    def add_refresh_token(self):
        token = self._new("refresh-token")
        self.valid_refresh.add(token)
        self.refresh_issued.append(token)
        return token

    def grants(self, grant_type):
        return [form for form in self.token_requests if form.get("grant_type") == grant_type]

    def api_tokens(self):
        return [token for _, token, _ in self.api_requests]

    async def __call__(self, request):
        if self.unreachable:
            raise httpx.ConnectError("WHOOP is unreachable", request=request)
        if request.url.host != "api.prod.whoop.com":
            raise AssertionError(f"Request to a host other than WHOOP's API: {request.url.host}")
        if request.url.path == "/oauth/oauth2/token":
            await asyncio.sleep(self.token_delay)
            return self._token(request)
        return self._api(request)

    def _token(self, request):
        form = dict(parse_qsl(request.content.decode()))
        self.token_requests.append(form)
        if (form.get("client_id"), form.get("client_secret")) != (self.client_id, self.client_secret):
            return httpx.Response(401, json={"error": "invalid_client"})
        if form.get("grant_type") == "authorization_code":
            if self.codes.pop(form.get("code"), None) != form.get("redirect_uri"):
                return httpx.Response(400, json=INVALID_GRANT)
        elif form.get("grant_type") == "refresh_token":
            if form.get("refresh_token") not in self.valid_refresh:
                return httpx.Response(400, json=INVALID_GRANT)
            self.valid_refresh.discard(form["refresh_token"])
        else:
            return httpx.Response(400, json={"error": "unsupported_grant_type"})
        access = self._new("access-token")
        self.valid_access.add(access)
        self.access_issued.append(access)
        return httpx.Response(200, json={
            "access_token": access,
            "refresh_token": self.add_refresh_token(),
            "expires_in": self.expires_in,
            "scope": " ".join(DEFAULT_SCOPES),
            "token_type": "bearer",
        })

    def _api(self, request):
        authorization = request.headers.get("Authorization", "")
        token = authorization.removeprefix("Bearer ")
        if not authorization.startswith("Bearer ") or token not in self.valid_access:
            self.api_requests.append((request.url.path, token, 401))
            return httpx.Response(401, json={"error": "unauthorized"})
        self.api_requests.append((request.url.path, token, 200))
        if request.url.path in self.pages:
            pages = self.pages[request.url.path]
            index = int(request.url.params.get("nextToken", "0"))
            next_token = str(index + 1) if index + 1 < len(pages) else None
            return httpx.Response(200, json={"records": pages[index], "next_token": next_token})
        if request.url.path not in API_DATA:
            return httpx.Response(404, json={"error": "not found"})
        return httpx.Response(200, json=API_DATA[request.url.path])


class McpSession:
    """A minimal MCP client for the Streamable HTTP transport, on top of TestClient."""

    def __init__(self, client, endpoint):
        self.client = client
        self.endpoint = endpoint
        self.headers = {"Accept": "application/json, text/event-stream"}
        self._ids = itertools.count(1)

    def post(self, message):
        return self.client.post(self.endpoint, json=message, headers=self.headers)

    def request(self, method, params=None):
        """Send a JSON-RPC request. Returns the HTTP reply and the matching message, or None."""
        request_id = next(self._ids)
        message = {"jsonrpc": "2.0", "id": request_id, "method": method}
        if params is not None:
            message["params"] = params
        reply = self.post(message)
        return reply, read_message(reply, request_id)

    def result(self, method, params=None):
        reply, message = self.request(method, params)
        if reply.status_code != 200 or not message or "result" not in message:
            raise AssertionError(f"{method} failed: {reply.status_code} {reply.text}")
        return message["result"]

    def initialize(self):
        reply, message = self.request("initialize", {
            "protocolVersion": LATEST_PROTOCOL_VERSION,
            "capabilities": {},
            "clientInfo": {"name": "hosted-e2e-test", "version": "1"},
        })
        if reply.status_code != 200 or not message or "result" not in message:
            raise AssertionError(f"initialize failed: {reply.status_code} {reply.text}")
        self.headers["Mcp-Session-Id"] = reply.headers["mcp-session-id"]
        self.headers["Mcp-Protocol-Version"] = message["result"]["protocolVersion"]
        reply = self.post({"jsonrpc": "2.0", "method": "notifications/initialized"})
        if reply.status_code != 202:
            raise AssertionError(f"notifications/initialized failed: {reply.status_code} {reply.text}")
        return message["result"]

    def call_tool(self, name, arguments=None):
        return self.result("tools/call", {"name": name, "arguments": arguments or {}})


def read_message(reply, request_id):
    """The JSON-RPC message answering request_id, from a JSON or an SSE reply."""
    if reply.headers.get("content-type", "").startswith("application/json"):
        messages = [reply.json()]
    else:
        messages = [json.loads(line[5:]) for line in reply.text.splitlines() if line.startswith("data:")]
    return next((m for m in messages if isinstance(m, dict) and m.get("id") == request_id), None)


def tool_text(result):
    return " ".join(item.get("text", "") for item in result.get("content", []))


class _LaterClock(datetime):
    """hosted.py's clock, moved just past the OAuth state's time limit."""

    @classmethod
    def now(cls, tz=None):
        return datetime.now(tz) + timedelta(seconds=hosted.OAUTH_STATE_TTL + 1)


class _ListHandler(logging.Handler):
    def __init__(self):
        super().__init__(logging.DEBUG)
        self.records = []

    def emit(self, record):
        self.records.append(record)


@contextlib.contextmanager
def capture_logs():
    """Collect every log record, at every level, that reaches the root logger."""
    handler = _ListHandler()
    root = logging.getLogger()
    saved_handlers, saved_level = root.handlers[:], root.level
    root.handlers = [handler]
    root.setLevel(logging.DEBUG)
    try:
        yield handler.records
    finally:
        root.handlers = saved_handlers
        root.setLevel(saved_level)


class HostedTestCase(unittest.TestCase):
    def setUp(self):
        self.logs = self.enterContext(capture_logs())
        self.token_path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tokens.json"
        self.client_secret = f"synthetic-client-secret-{secrets.token_hex(12)}"
        self.mcp_secret = secrets.token_urlsafe(32)
        self.endpoint = f"/{self.mcp_secret}/mcp"
        self.fake = FakeWhoop(CLIENT_ID, self.client_secret)
        self.responses = []
        # Registered before any TestClient, so it runs after their shutdown and sees its logs.
        self.addCleanup(self.assert_nothing_leaked)

    def start(self, **kwargs):
        """Keep this instance running until test cleanup."""
        return self.enterContext(self.new_client(**kwargs))

    def new_client(self, bootstrap_refresh_token=None, raise_server_exceptions=True, extra_hosts=(),
                   extra_origins=(), auth_mode="path"):
        """Build a fresh hosted app with the same token path and fake WHOOP backend."""
        real_async_client = httpx.AsyncClient

        def whoop_http(*args, **kwargs):
            kwargs["transport"] = httpx.MockTransport(self.fake)
            return real_async_client(*args, **kwargs)

        with patch.object(httpx, "AsyncClient", side_effect=whoop_http) as factory:
            app = hosted.build_app(
                client_id=CLIENT_ID,
                client_secret=self.client_secret,
                public_url=PUBLIC_URL + "/",
                mcp_secret=self.mcp_secret,
                token_store_path=str(self.token_path),
                bootstrap_refresh_token=bootstrap_refresh_token,
                extra_hosts=extra_hosts,
                extra_origins=extra_origins,
                auth_mode=auth_mode,
            )
        self.assertTrue(factory.called, "the WHOOP HTTP client was not created with the fake")
        client = TestClient(
            app,
            base_url=PUBLIC_URL,
            follow_redirects=False,
            raise_server_exceptions=raise_server_exceptions,
        )
        client.event_hooks = {"request": [], "response": [self.responses.append]}
        return client

    def begin_sign_in(self, client):
        """Submit the connector secret at /auth and return the OAuth state from the redirect."""
        reply = client.post("/auth", data={"secret": self.mcp_secret})
        self.assertEqual(reply.status_code, 303, reply.text)
        return parse_qs(urlsplit(reply.headers["location"]).query)["state"][0]

    def sign_in(self, client):
        """Run the whole WHOOP OAuth flow and return the tokens the server stored."""
        state = self.begin_sign_in(client)
        reply = client.get("/auth/callback", params={"code": self.fake.issue_code(), "state": state})
        self.assertEqual(reply.status_code, 200, reply.text)
        return self.stored_tokens()

    def stored_tokens(self):
        return json.loads(self.token_path.read_text(encoding="utf-8"))

    def mcp_session(self, client):
        session = McpSession(client, self.endpoint)
        session.initialize()
        return session

    def redact(self, text):
        return text.replace(self.mcp_secret, "<connector secret>")

    def find_leaks(self, records, responses):
        """Name each secret or token found in a response's body or headers or in a log record."""
        sensitive = {
            self.client_secret: "the WHOOP client secret",
            self.mcp_secret: "the connector secret",
            **self.fake.labels,
        }
        found = []
        for response in responses:
            body = response.content.decode("utf-8", "replace")
            headers = "\n".join(f"{name}: {value}" for name, value in response.headers.items())
            where = f"{response.request.method} {self.redact(response.request.url.path)}"
            for value, label in sensitive.items():
                if value in body:
                    found.append(f"{label} in the body of the reply to {where}")
                if value in headers:
                    found.append(f"{label} in the headers of the reply to {where}")
        for record in records:
            # httpx logs each request the test client itself sends, URL included. That is the
            # test standing in for the browser and the MCP client, not the server logging.
            if record.name.startswith("httpx") and f"://{PUBLIC_HOST}/" in record.getMessage():
                continue
            text = LOG_FORMAT.format(record)
            for value, label in sensitive.items():
                if value in text:
                    found.append(f"{label} in a {record.levelname} log record from {record.name}")
        return found

    def assert_nothing_leaked(self):
        leaks = self.find_leaks(self.logs, self.responses)
        self.assertEqual(leaks, [], "secrets or tokens reached a response or a log record")


class OAuthFlowTests(HostedTestCase):
    def test_setup_page_asks_for_the_secret_without_showing_it(self):
        client = self.start()
        for path in ("/", "/auth"):
            with self.subTest(path=path):
                reply = client.get(path)
                self.assertEqual(reply.status_code, 200)
                self.assertIn('name="secret"', reply.text)
                self.assertIn("no-store", reply.headers["cache-control"])
        self.assertEqual(client.get("/health").json(), {"ok": True})

    def test_wrong_or_missing_connector_secret_does_not_start_oauth(self):
        client = self.start()
        attempts = {
            "wrong secret": {"data": {"secret": "wrong"}},
            "empty secret": {"data": {"secret": ""}},
            "no secret field": {"data": {}},
            "secret minus its last character": {"data": {"secret": self.mcp_secret[:-1]}},
            "secret plus a character": {"data": {"secret": self.mcp_secret + "x"}},
            "the WHOOP client secret": {"data": {"secret": self.client_secret}},
            # A secret in the query string would end up in access logs; it must not be accepted.
            "secret in the query string": {"params": {"secret": self.mcp_secret}},
        }
        for name, kwargs in attempts.items():
            with self.subTest(name):
                reply = client.post("/auth", **kwargs)
                self.assertEqual(reply.status_code, 403)
                self.assertNotIn("location", reply.headers)
        self.assertEqual(self.fake.token_requests, [])
        self.assertFalse(self.token_path.exists())

    def test_sign_in_exchanges_the_code_and_stores_the_tokens(self):
        client = self.start()
        reply = client.post("/auth", data={"secret": self.mcp_secret})
        self.assertEqual(reply.status_code, 303)
        self.assertIn("no-store", reply.headers["cache-control"])
        destination = urlsplit(reply.headers["location"])
        self.assertEqual(
            (destination.scheme, destination.netloc, destination.path),
            ("https", "api.prod.whoop.com", "/oauth/oauth2/auth"),
        )
        params = parse_qs(destination.query)
        self.assertEqual(params["response_type"], ["code"])
        self.assertEqual(params["client_id"], [CLIENT_ID])
        self.assertEqual(params["redirect_uri"], [REDIRECT_URI])
        self.assertEqual(set(params["scope"][0].split()), set(DEFAULT_SCOPES))
        self.assertNotIn("client_secret", params)
        state = params["state"][0]
        self.assertGreaterEqual(len(state), 16)

        # WHOOP sends the browser back to the callback with a code and the same state.
        code = self.fake.issue_code()
        callback = {"code": code, "state": state}
        reply = client.get("/auth/callback", params=callback)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertIn("Connected", reply.text)
        self.assertEqual(self.fake.grants("authorization_code"), [{
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": REDIRECT_URI,
            "client_id": CLIENT_ID,
            "client_secret": self.client_secret,
        }])

        stored = self.stored_tokens()
        self.assertEqual(stored["access_token"], self.fake.access_issued[0])
        self.assertEqual(stored["refresh_token"], self.fake.refresh_issued[0])
        self.assertEqual(stored["scope"], " ".join(DEFAULT_SCOPES))
        self.assertAlmostEqual(stored["expires_at"], time.time() + 3600 - 60, delta=30)
        if os.name == "posix":
            self.assertEqual(self.token_path.stat().st_mode & 0o777, 0o600)

        # The same callback a second time (a reload, or a replay) is refused.
        self.assertEqual(client.get("/auth/callback", params=callback).status_code, 400)
        self.assertEqual(len(self.fake.grants("authorization_code")), 1)

    def test_callback_refuses_a_missing_forged_or_reused_state(self):
        client = self.start()
        state = self.begin_sign_in(client)
        code = self.fake.issue_code()
        bad_states = {
            "no state": {"code": code},
            "empty state": {"code": code, "state": ""},
            "forged state": {"code": code, "state": secrets.token_urlsafe(16)},
            "state minus its last character": {"code": code, "state": state[:-1]},
            "state plus a character": {"code": code, "state": state + "A"},
        }
        for name, params in bad_states.items():
            with self.subTest(name):
                reply = client.get("/auth/callback", params=params)
                self.assertEqual(reply.status_code, 400)
                self.assertNotIn("Connected", reply.text)
        self.assertEqual(self.fake.token_requests, [])
        self.assertFalse(self.token_path.exists())

        # The refused attempts did not use up the real state, which then works once.
        reply = client.get("/auth/callback", params={"code": code, "state": state})
        self.assertEqual(reply.status_code, 200, reply.text)
        reply = client.get("/auth/callback", params={"code": self.fake.issue_code(), "state": state})
        self.assertEqual(reply.status_code, 400)
        self.assertEqual(len(self.fake.grants("authorization_code")), 1)

    def test_callback_refuses_a_declined_or_expired_authorization(self):
        client = self.start()
        # The owner pressed "deny" on WHOOP's consent page: no code, and the state is used up.
        state = self.begin_sign_in(client)
        reply = client.get("/auth/callback", params={"error": "access_denied", "state": state})
        self.assertEqual(reply.status_code, 400)
        reply = client.get("/auth/callback", params={"code": self.fake.issue_code(), "state": state})
        self.assertEqual(reply.status_code, 400)

        # A state older than its time limit is refused. The state cookie (added on purpose in
        # #36) has the same limit as its Max-Age, so shortening the limit would drop the cookie
        # and refuse the callback for that reason instead. Move the server's clock past it.
        state = self.begin_sign_in(client)
        self.assertTrue(client.cookies.get(f"__Host-{hosted.STATE_COOKIE}"))
        with patch.object(hosted, "datetime", _LaterClock):
            reply = client.get("/auth/callback", params={"code": self.fake.issue_code(), "state": state})
        self.assertEqual(reply.status_code, 400)

        self.assertEqual(self.fake.token_requests, [])
        self.assertFalse(self.token_path.exists())

    def test_rejected_code_shows_a_plain_error_and_stores_nothing(self):
        client = self.start()
        state = self.begin_sign_in(client)
        reply = client.get("/auth/callback", params={"code": "code-whoop-never-issued", "state": state})
        self.assertEqual(reply.status_code, 400)
        self.assertIn("WHOOP authorization failed", reply.text)
        self.assertNotIn(INVALID_GRANT["error_description"], reply.text)
        self.assertEqual(len(self.fake.grants("authorization_code")), 1)
        self.assertFalse(self.token_path.exists())

    def test_unreachable_token_endpoint_during_sign_in_shows_an_error_page(self):
        # This used to be a bare 500: exchange_code let httpx's network errors through.
        client = self.start(raise_server_exceptions=False)
        state = self.begin_sign_in(client)
        self.fake.unreachable = True
        reply = client.get("/auth/callback", params={"code": self.fake.issue_code(), "state": state})
        self.assertEqual(reply.status_code, 400)
        self.assertIn("WHOOP authorization failed", reply.text)
        self.assertNotIn("unreachable", reply.text)  # no detail of the network error
        self.assertFalse(self.token_path.exists())
        # Once WHOOP answers again, signing in again works.
        self.fake.unreachable = False
        self.assertEqual(self.sign_in(client)["access_token"], self.fake.access_issued[0])


class StreamableHttpTests(HostedTestCase):
    def test_mcp_endpoint_answers_only_under_the_connector_secret(self):
        client = self.start()
        self.sign_in(client)
        initialize = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": LATEST_PROTOCOL_VERSION, "capabilities": {},
                       "clientInfo": {"name": "probe", "version": "1"}},
        }
        headers = {"Accept": "application/json, text/event-stream"}
        wrong_paths = [
            "/mcp",
            "/wrong-secret/mcp",
            f"/{self.mcp_secret[:-1]}/mcp",
            f"/{self.mcp_secret}x/mcp",
            f"/x{self.mcp_secret}/mcp",
            f"/{self.client_secret}/mcp",
            f"/auth/{self.mcp_secret}/mcp",
        ]
        if self.mcp_secret.swapcase() != self.mcp_secret:
            wrong_paths.append(f"/{self.mcp_secret.swapcase()}/mcp")
        for path in wrong_paths:
            with self.subTest(path=self.redact(path)):
                reply = client.post(path, json=initialize, headers=headers)
                self.assertEqual(reply.status_code, 404)
                self.assertNotIn("serverInfo", reply.text)
                self.assertEqual(client.get(path, headers=headers).status_code, 404)
        self.assertEqual(self.fake.api_requests, [])
        # The same request under the secret path works, so the refusals above are about the path.
        self.assertTrue(self.mcp_session(client).result("tools/list")["tools"])

    def test_requests_without_a_live_session_are_refused(self):
        client = self.start()
        self.sign_in(client)
        session = McpSession(client, self.endpoint)

        reply, message = session.request("tools/call", {"name": "get_profile", "arguments": {}})
        self.assertEqual(reply.status_code, 400, "a request without a session id")
        self.assertFalse(message and "result" in message)

        session.headers["Mcp-Session-Id"] = "not-a-session-the-server-issued"
        reply, message = session.request("tools/call", {"name": "get_profile", "arguments": {}})
        self.assertIn(reply.status_code, (400, 404), "a request with an unknown session id")
        self.assertFalse(message and "result" in message)

        del session.headers["Mcp-Session-Id"]
        session.initialize()
        self.assertEqual(client.delete(self.endpoint, headers=session.headers).status_code, 200)
        reply, message = session.request("tools/call", {"name": "get_profile", "arguments": {}})
        self.assertIn(reply.status_code, (400, 404), "a request in a session the client ended")
        self.assertFalse(message and "result" in message)

        self.assertEqual(self.fake.api_requests, [])

    def test_tools_before_sign_in_point_the_owner_to_auth(self):
        client = self.start()
        session = self.mcp_session(client)
        profile = session.call_tool("get_profile")
        self.assertTrue(profile.get("isError"), profile)
        self.assertIn("/auth", tool_text(profile))
        today = session.call_tool("get_today")["structuredContent"]
        self.assertEqual(set(today), {"current_cycle_error", "latest_recovery_error", "last_sleep_error"})
        self.assertIn("/auth", today["current_cycle_error"])
        self.assertEqual((self.fake.token_requests, self.fake.api_requests), ([], []))

    def test_initialize_list_tools_and_call_them_after_sign_in(self):
        client = self.start()
        stored = self.sign_in(client)
        session = McpSession(client, self.endpoint)
        info = session.initialize()
        self.assertEqual(info["serverInfo"]["name"], "whoop")
        self.assertIn("tools", info["capabilities"])
        self.assertEqual(info["instructions"], INSTRUCTIONS)

        tools = session.result("tools/list")["tools"]
        names = {tool["name"] for tool in tools}
        self.assertTrue({"get_profile", "get_today", "get_trends"} <= names, names)
        for tool in tools:
            self.assertTrue(tool.get("annotations", {}).get("readOnlyHint"), tool["name"])

        today = session.call_tool("get_today")
        self.assertFalse(today.get("isError"), today)
        self.assertEqual(today["structuredContent"], {
            "current_cycle": CYCLE_RECORD,
            "latest_recovery": RECOVERY_RECORD,
            "last_sleep": SLEEP_RECORD,
        })

        trends = session.call_tool("get_trends", {"days": 7})
        self.assertFalse(trends.get("isError"), trends)
        summary = trends["structuredContent"]
        self.assertEqual(summary["window_days"], 7)
        self.assertEqual(summary["recovery"]["recovery_score"]["avg"], 72)
        self.assertEqual(summary["sleep"]["hours_asleep"]["avg"], 7.5)
        self.assertEqual(summary["cycles"]["day_strain"]["avg"], 11.2)
        self.assertEqual((summary["workouts"]["count"], summary["workouts"]["by_sport"]), (1, {"running": 1}))

        # Every WHOOP request carried the access token from sign-in, and none needed a refresh.
        self.assertEqual(set(self.fake.api_tokens()), {stored["access_token"]})
        self.assertEqual({status for _, _, status in self.fake.api_requests}, {200})
        self.assertEqual(self.fake.grants("refresh_token"), [])

    def test_refresh_token_rotates_on_every_refresh_during_a_call(self):
        # Tokens that live 30 seconds are inside the client's 60-second safety margin, so each
        # stored access token counts as expired at once and every WHOOP request needs a refresh.
        self.fake.expires_in = 30
        self.fake.pages[WORKOUT] = WORKOUT_PAGES
        client = self.start()
        self.sign_in(client)
        session = self.mcp_session(client)

        # get_workout_breakdown reads the three pages one after another: three WHOOP requests in
        # turn, so three refreshes.
        breakdown = session.call_tool("get_workout_breakdown", {"days": 7})
        self.assertFalse(breakdown.get("isError"), breakdown)
        self.assertEqual(breakdown["structuredContent"]["totals"]["count"], 3)

        refreshes = self.fake.grants("refresh_token")
        # Each refresh sent the refresh token the previous one returned; none reused an old one.
        self.assertEqual([form["refresh_token"] for form in refreshes], self.fake.refresh_issued[:3])
        for form in refreshes:
            self.assertEqual((form["client_id"], form["client_secret"]), (CLIENT_ID, self.client_secret))
            self.assertEqual(form["scope"], "offline")
        self.assertEqual(self.fake.api_tokens(), self.fake.access_issued[1:4])
        stored = self.stored_tokens()
        self.assertEqual(stored["refresh_token"], self.fake.refresh_issued[3])
        self.assertEqual(stored["access_token"], self.fake.access_issued[3])

        # get_today's three reads run at once and share the next refresh, which sent the newest
        # refresh token.
        today = session.call_tool("get_today")
        self.assertFalse(today.get("isError"), today)
        self.assertEqual(set(today["structuredContent"]), {"current_cycle", "latest_recovery", "last_sleep"})
        refreshes = self.fake.grants("refresh_token")
        self.assertEqual([form["refresh_token"] for form in refreshes], self.fake.refresh_issued[:4])
        self.assertEqual(self.fake.api_tokens()[3:], [self.fake.access_issued[4]] * 3)
        self.assertEqual(self.stored_tokens()["refresh_token"], self.fake.refresh_issued[4])

    def test_access_token_rejected_mid_call_is_refreshed_and_retried(self):
        client = self.start()
        first = self.sign_in(client)
        session = self.mcp_session(client)
        self.fake.valid_access.clear()  # WHOOP stops accepting the access token early

        profile = session.call_tool("get_profile")
        self.assertFalse(profile.get("isError"), profile)
        self.assertEqual(profile["structuredContent"], PROFILE)

        renewed = self.fake.access_issued[1]
        self.assertEqual(self.fake.api_requests, [
            (PROFILE_PATH, first["access_token"], 401),
            (PROFILE_PATH, renewed, 200),
        ])
        self.assertEqual([f["refresh_token"] for f in self.fake.grants("refresh_token")], [first["refresh_token"]])
        stored = self.stored_tokens()
        self.assertEqual((stored["access_token"], stored["refresh_token"]), (renewed, self.fake.refresh_issued[1]))

    def test_sign_in_survives_restart_with_the_rotated_token_on_disk(self):
        # Each access token expires inside the safety margin, so neither app can
        # answer from a cached access token. Neither gets a bootstrap token.
        self.fake.expires_in = 30
        with self.new_client() as client:
            first = self.sign_in(client)["refresh_token"]
            profile = self.mcp_session(client).call_tool("get_profile")
            self.assertEqual(profile["structuredContent"], PROFILE)

        rotated = self.stored_tokens()["refresh_token"]
        self.assertNotEqual(rotated, first)
        self.assertEqual(self.fake.valid_refresh, {rotated})

        # The first app has shut down. A new MCP session must work without /auth.
        with self.new_client() as restarted:
            profile = self.mcp_session(restarted).call_tool("get_profile")
            self.assertEqual(profile["structuredContent"], PROFILE)

        self.assertEqual(len(self.fake.grants("authorization_code")), 1)
        refreshes = self.fake.grants("refresh_token")
        self.assertEqual([form["refresh_token"] for form in refreshes], [first, rotated])
        self.assertEqual(self.stored_tokens()["refresh_token"], self.fake.refresh_issued[2])

    def test_bootstrap_refresh_token_is_replaced_by_the_rotated_one_after_a_restart(self):
        self.fake.expires_in = 30  # every call refreshes, as above
        bootstrap = self.fake.add_refresh_token()
        session = self.mcp_session(self.start(bootstrap_refresh_token=bootstrap))
        self.assertEqual(session.call_tool("get_profile")["structuredContent"], PROFILE)
        rotated = self.fake.refresh_issued[1]
        self.assertEqual(self.stored_tokens()["refresh_token"], rotated)

        # A restart with the same WHOOP_REFRESH_TOKEN must use the stored, rotated token, because
        # WHOOP no longer accepts the bootstrap one.
        session = self.mcp_session(self.start(bootstrap_refresh_token=bootstrap))
        profile = session.call_tool("get_profile")
        self.assertFalse(profile.get("isError"), profile)
        self.assertEqual([f["refresh_token"] for f in self.fake.grants("refresh_token")], [bootstrap, rotated])

    def test_concurrent_calls_with_an_expired_token_refresh_only_once(self):
        # WHOOP's docs: of two refreshes with the same refresh token, the second fails.
        self.fake.expires_in = 30
        client = self.start()
        self.sign_in(client)
        self.fake.expires_in = 3600
        self.fake.token_delay = 0.3  # keep the first refresh in flight while the second call starts
        session = self.mcp_session(client)

        results, errors = {}, []

        def call(index):
            try:
                results[index] = session.call_tool("get_profile")
            except Exception as exc:  # reported by the assertion below
                errors.append(exc)

        threads = [threading.Thread(target=call, args=(index,)) for index in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join(30)
        self.assertFalse(any(thread.is_alive() for thread in threads), "a call did not finish")
        self.assertEqual(errors, [])
        for result in results.values():
            self.assertFalse(result.get("isError"), result)
            self.assertEqual(result["structuredContent"], PROFILE)
        self.assertEqual(len(results), 2)
        self.assertEqual(len(self.fake.grants("refresh_token")), 1)
        self.assertEqual(self.fake.api_tokens(), [self.fake.access_issued[1]] * 2)

    def test_revoked_access_asks_for_reauthorization_and_signing_in_again_fixes_it(self):
        self.fake.expires_in = 30
        client = self.start()
        self.sign_in(client)
        session = self.mcp_session(client)
        self.fake.valid_refresh.clear()  # the owner revoked the app in WHOOP

        profile = session.call_tool("get_profile")
        self.assertTrue(profile.get("isError"), profile)
        self.assertIn("/auth", tool_text(profile))

        self.fake.expires_in = 3600
        self.sign_in(client)
        profile = session.call_tool("get_profile")
        self.assertFalse(profile.get("isError"), profile)
        self.assertEqual(profile["structuredContent"], PROFILE)

    def test_unreachable_whoop_during_a_call_returns_a_tool_error(self):
        client = self.start()
        self.sign_in(client)
        session = self.mcp_session(client)
        self.fake.unreachable = True
        reply, message = session.request("tools/call", {"name": "get_profile", "arguments": {}})
        self.assertEqual(reply.status_code, 200)
        self.assertTrue(message["result"].get("isError"), message)

    def test_whoop_down_during_a_refresh_keeps_the_stored_tokens(self):
        # An outage must not cost the sign-in: the stored refresh token stays, and the first
        # call after WHOOP is back refreshes with it.
        self.fake.expires_in = 30  # the stored access token is already inside the margin
        client = self.start()
        stored = self.sign_in(client)
        session = self.mcp_session(client)
        self.fake.unreachable = True
        profile = session.call_tool("get_profile")
        self.assertTrue(profile.get("isError"), profile)
        self.assertEqual(self.stored_tokens(), stored)

        self.fake.unreachable = False
        profile = session.call_tool("get_profile")
        self.assertFalse(profile.get("isError"), profile)
        self.assertEqual(profile["structuredContent"], PROFILE)
        self.assertEqual([f["refresh_token"] for f in self.fake.grants("refresh_token")], [stored["refresh_token"]])
        self.assertEqual(self.stored_tokens()["refresh_token"], self.fake.refresh_issued[1])


class HostHeaderTests(HostedTestCase):
    """DNS rebinding: a page whose own domain now resolves to this server sends that domain as
    Host. The MCP endpoint answers only PUBLIC_URL's host and the listed extra hosts."""

    INITIALIZE = {
        "protocolVersion": LATEST_PROTOCOL_VERSION,
        "capabilities": {},
        "clientInfo": {"name": "host-probe", "version": "1"},
    }

    def initialize_as(self, client, host):
        session = McpSession(client, self.endpoint)
        session.headers["Host"] = host
        return session.request("initialize", self.INITIALIZE)

    def test_a_wrong_host_is_refused_with_421(self):
        client = self.start()
        self.sign_in(client)
        session = self.mcp_session(client)  # PUBLIC_URL's host
        for host in (
            "rebind.attacker.example",
            "rebind.attacker.example:443",
            f"{PUBLIC_HOST}.attacker.example",
            f"x{PUBLIC_HOST}",
            "127.0.0.1:8080",  # a proxy that sends the upstream address (nginx's default)
        ):
            with self.subTest(host=host):
                reply, message = self.initialize_as(client, host)
                self.assertEqual((reply.status_code, reply.text), (421, "Invalid Host header"))
                self.assertIsNone(message)
                # Inside a live session too.
                headers = {**session.headers, "Host": host}
                call = {"jsonrpc": "2.0", "id": 99, "method": "tools/call",
                        "params": {"name": "get_profile", "arguments": {}}}
                reply = client.post(self.endpoint, json=call, headers=headers)
                self.assertEqual(reply.status_code, 421)
                self.assertEqual(client.get(self.endpoint, headers=headers).status_code, 421)
        self.assertEqual(self.fake.api_requests, [])
        # The session the refusals reached is still there for the right host.
        self.assertEqual(session.call_tool("get_profile")["structuredContent"], PROFILE)

    def test_public_host_on_any_port_and_extra_hosts_are_accepted(self):
        client = self.start(extra_hosts=["whoop.internal", "10.0.0.5:8080"])
        accepted = (f"{PUBLIC_HOST}:443", f"{PUBLIC_HOST}:8443", "whoop.internal", "whoop.internal:8080",
                    "10.0.0.5:8080")
        for host in accepted:
            with self.subTest(host=host):
                reply, message = self.initialize_as(client, host)
                self.assertEqual(reply.status_code, 200, reply.text)
                self.assertEqual(message["result"]["serverInfo"]["name"], "whoop")
        # An extra host given with a port matches only that port.
        self.assertEqual(self.initialize_as(client, "10.0.0.5:9000")[0].status_code, 421)

    def test_health_and_sign_in_answer_whatever_host_the_proxy_sends(self):
        # Docker's health check and start.sh ask 127.0.0.1 or localhost, a platform's checks may
        # use an internal name, and a proxy may send the upstream address.
        client = self.start()
        for host in ("127.0.0.1:8080", "localhost:8080", "whoop-mcp.internal", PUBLIC_HOST):
            with self.subTest(host=host):
                reply = client.get("/health", headers={"Host": host})
                self.assertEqual((reply.status_code, reply.json()), (200, {"ok": True}))
        upstream = {"Host": "127.0.0.1:8080"}
        self.assertEqual(client.get("/auth", headers=upstream).status_code, 200)
        reply = client.post("/auth", data={"secret": self.mcp_secret}, headers=upstream)
        self.assertEqual(reply.status_code, 303, reply.text)
        state = parse_qs(urlsplit(reply.headers["location"]).query)["state"][0]
        callback = {"code": self.fake.issue_code(), "state": state}
        reply = client.get("/auth/callback", params=callback, headers=upstream)
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(len(self.fake.grants("authorization_code")), 1)


class OriginHeaderTests(HostedTestCase):
    """Browsers add Origin to what a web page sends. The MCP spec's Streamable HTTP transport says
    a server MUST validate it and answer 403 when it is present and invalid; a request without
    one comes from a program, not a page. /health and /auth/callback don't check it."""

    LISTED = "https://client.example"  # passed as an EXTRA_ALLOWED_ORIGINS entry
    CLAUDE = "https://claude.ai"  # allowed by default, without an EXTRA_ALLOWED_ORIGINS entry
    REFUSED = (
        "https://rebind.attacker.example",
        f"https://{PUBLIC_HOST}.attacker.example",
        f"http://{PUBLIC_HOST}",  # PUBLIC_URL's host with another scheme
        f"https://{PUBLIC_HOST}:8443",  # or another port
        "null",  # a sandboxed frame, a local file, a form posted under no-referrer
        "",
    )

    def assert_refused(self, reply):
        self.assertEqual((reply.status_code, reply.text), (403, "Invalid Origin header"))
        self.assertEqual(reply.headers["cache-control"], "no-store")

    def test_no_origin_or_an_allowed_one_reaches_the_mcp_endpoint(self):
        client = self.start(extra_origins=[self.LISTED])
        self.sign_in(client)
        for origin in (None, PUBLIC_URL, f"{PUBLIC_URL}:443", self.LISTED, self.CLAUDE):
            with self.subTest(origin=origin):
                session = McpSession(client, self.endpoint)
                if origin is not None:
                    session.headers["Origin"] = origin
                session.initialize()
                self.assertEqual(session.call_tool("get_profile")["structuredContent"], PROFILE)
                # An allowed Origin doesn't stand in for the Host check.
                session.headers["Host"] = "rebind.attacker.example"
                self.assertEqual(session.request("tools/list")[0].status_code, 421)

    def test_any_other_origin_gets_403_from_the_mcp_endpoint(self):
        client = self.start()
        self.sign_in(client)
        session = self.mcp_session(client)  # no Origin
        call = {"jsonrpc": "2.0", "id": 99, "method": "tools/call",
                "params": {"name": "get_profile", "arguments": {}}}
        for origin in self.REFUSED:
            with self.subTest(origin=origin):
                probe = McpSession(client, self.endpoint)
                probe.headers["Origin"] = origin
                reply, message = probe.request("initialize", HostHeaderTests.INITIALIZE)
                self.assert_refused(reply)
                self.assertIsNone(message)
                # Inside a live session too, for each method the endpoint takes.
                headers = {**session.headers, "Origin": origin}
                self.assert_refused(client.post(self.endpoint, json=call, headers=headers))
                self.assert_refused(client.get(self.endpoint, headers=headers))
                self.assert_refused(client.delete(self.endpoint, headers=headers))
        self.assertEqual(self.fake.api_requests, [])
        # The session the refusals named is still open.
        self.assertEqual(session.call_tool("get_profile")["structuredContent"], PROFILE)

    def test_a_refused_origin_gets_the_same_answer_on_every_path(self):
        # The check comes before the routes, so the answer can't tell the connector URL from a
        # wrong one.
        client = self.start()
        headers = {"Origin": "https://rebind.attacker.example"}
        for path in (self.endpoint, f"/{secrets.token_urlsafe(32)}/mcp", "/nowhere"):
            with self.subTest(path=self.redact(path)):
                self.assert_refused(client.post(path, json={}, headers=headers))

    def test_the_sign_in_form_checks_origin_and_the_callback_and_health_do_not(self):
        client = self.start(extra_origins=[self.LISTED])
        for origin in self.REFUSED:
            with self.subTest(origin=origin):
                headers = {"Origin": origin}
                self.assert_refused(client.get("/", headers=headers))
                self.assert_refused(client.get("/auth", headers=headers))
                reply = client.post("/auth", data={"secret": self.mcp_secret}, headers=headers)
                self.assert_refused(reply)
                self.assertNotIn("location", reply.headers)
                self.assertNotIn("set-cookie", reply.headers)
                health = client.get("/health", headers=headers)
                self.assertEqual((health.status_code, health.json()), (200, {"ok": True}))
        # The form posted from the setup page at PUBLIC_URL or a listed origin, or by a program.
        for origin in (PUBLIC_URL, self.LISTED, None):
            with self.subTest(origin=origin):
                headers = {"Origin": origin} if origin else {}
                reply = client.post("/auth", data={"secret": self.mcp_secret}, headers=headers)
                self.assertEqual(reply.status_code, 303, reply.text)
        # WHOOP sends the browser back to the callback; a redirected POST would carry "null".
        state = parse_qs(urlsplit(reply.headers["location"]).query)["state"][0]
        callback = {"code": self.fake.issue_code(), "state": state}
        reply = client.get("/auth/callback", params=callback, headers={"Origin": "null"})
        self.assertEqual(reply.status_code, 200, reply.text)
        self.assertEqual(len(self.fake.grants("authorization_code")), 1)
        # A replayed callback is still refused, by its state.
        reply = client.get("/auth/callback", params=callback, headers={"Origin": self.REFUSED[0]})
        self.assertEqual(reply.status_code, 400)

    def test_the_setup_page_lets_its_form_send_the_real_origin(self):
        # Under Referrer-Policy: no-referrer, browsers send a form's POST with "Origin: null"
        # (Fetch standard), which would refuse the owner's own sign-in. Every other setup
        # response keeps no-referrer.
        client = self.start()
        for path in ("/", "/auth"):
            with self.subTest(path=path):
                self.assertEqual(client.get(path).headers["referrer-policy"], "same-origin")
        for secret in ("wrong", self.mcp_secret):
            reply = client.post("/auth", data={"secret": secret})
            self.assertEqual(reply.headers["referrer-policy"], "no-referrer")


class LeakTests(HostedTestCase):
    def test_no_token_or_secret_reaches_a_response_or_a_log_record(self):
        # setUp's cleanup runs the same check after every test in this file. This test walks
        # every path that handles a secret or token in one place, and checks before shutdown too.
        client = self.start()
        client.post("/auth", data={"secret": "wrong"})
        state = self.begin_sign_in(client)
        client.get("/auth/callback", params={"code": "code-whoop-never-issued", "state": state})
        self.sign_in(client)
        session = self.mcp_session(client)
        session.call_tool("get_today")
        # WHOOP rejects the access token (a 401, then a refresh and a retry), and every token it
        # issues from now on is already inside the client's margin, so each request refreshes.
        # get_trends and get_today read their collections at once, so each call's reads share one
        # refresh; get_workout_breakdown reads three pages one after another, three refreshes.
        self.fake.valid_access.clear()
        self.fake.expires_in = 30
        session.call_tool("get_trends", {"days": 7})
        session.call_tool("get_today")
        self.fake.pages[WORKOUT] = WORKOUT_PAGES
        session.call_tool("get_workout_breakdown", {"days": 7})
        self.fake.valid_refresh.clear()
        session.call_tool("get_profile")  # a failed refresh, reported to the client
        session.call_tool("get_today")

        self.assertGreaterEqual(len(self.fake.labels), 8)
        self.assertGreater(len(self.fake.grants("refresh_token")), 3)
        # The capture sees the server's own outgoing WHOOP requests, so it is really listening.
        self.assertTrue(any("api.prod.whoop.com" in r.getMessage() for r in self.logs))
        self.assertEqual(self.find_leaks(self.logs, self.responses), [])

    def test_leak_check_catches_a_planted_token(self):
        token = self.fake.add_refresh_token()
        record = logging.LogRecord("whoop_mcp", logging.DEBUG, __file__, 1, "refreshing with %s", (token,), None)
        response = httpx.Response(
            200,
            text=f"client secret: {self.client_secret}",
            request=httpx.Request("GET", f"{PUBLIC_URL}/health"),
        )
        self.assertEqual(self.find_leaks([record], [response]), [
            "the WHOOP client secret in the body of the reply to GET /health",
            "refresh-token #1 in a DEBUG log record from whoop_mcp",
        ])


if __name__ == "__main__":
    unittest.main()
