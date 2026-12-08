"""Regression tests for refresh-token rotation in TokenStore and WhoopClient.

WHOOP's documentation: a refresh returns a new refresh token, the old refresh token
and existing access tokens stop working, and a second refresh with the same token fails.
The fake token endpoint below behaves the same way. Synthetic tokens only.
"""
import asyncio
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from urllib.parse import parse_qsl

import httpx

from whoop_mcp.client import TokenStore, WhoopAuthError, WhoopClient
from whoop_mcp.config import write_private_json

RECOVERY = "/developer/v2/recovery"
CLIENT_SECRET = "synthetic-client-secret-value"


class RotatingWhoop:
    """Fake WHOOP: rotates refresh tokens, rejects reuse, invalidates old access tokens."""

    def __init__(self, delay=0.0, return_refresh_token=True):
        self.generation = 1
        self.refresh_token = "rt-1"
        self.access_tokens = {"at-1"}
        self.token_calls = []
        self.api_tokens = []
        self.delay = delay
        self.return_refresh_token = return_refresh_token
        self.before_api_reply = None

    def rotate(self):
        self.generation += 1
        self.refresh_token = f"rt-{self.generation}"
        self.access_tokens = {f"at-{self.generation}"}

    async def __call__(self, request):
        if request.url.path == "/oauth/oauth2/token":
            form = dict(parse_qsl(request.content.decode()))
            self.token_calls.append(form)
            if form.get("refresh_token") != self.refresh_token:
                return httpx.Response(400, json={"error": "invalid_grant"})
            self.rotate()  # WHOOP has spent the old token before the reply reaches us
            if self.delay:
                await asyncio.sleep(self.delay)
            reply = {"access_token": f"at-{self.generation}", "expires_in": 3600, "scope": "offline"}
            if self.return_refresh_token:
                reply["refresh_token"] = self.refresh_token
            return httpx.Response(200, json=reply)
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        self.api_tokens.append(token)
        if self.before_api_reply:
            hook, self.before_api_reply = self.before_api_reply, None
            await hook()
        if token not in self.access_tokens:
            return httpx.Response(401, json={"error": "unauthorized"})
        return httpx.Response(200, json={"records": []})


class TokenRotationTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tokens.json"

    def seed(self, expires_in):
        write_private_json(self.path, {
            "access_token": "at-1",
            "refresh_token": "rt-1",
            "expires_at": int(time.time()) + expires_in,
        })

    def client(self, server):
        """A client with its own store, like one MCP client's server process."""
        client = WhoopClient("client-id", CLIENT_SECRET, TokenStore(self.path))
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(server))
        return client

    def saved(self):
        return json.loads(self.path.read_text())

    def test_cancelled_call_still_saves_the_rotated_refresh_token(self):
        self.seed(expires_in=-10)
        server = RotatingWhoop(delay=0.3)

        async def run():
            client = self.client(server)
            call = asyncio.create_task(client.request(RECOVERY))
            for _ in range(500):  # wait up to about 5 s for the refresh to start
                if server.token_calls:
                    break
                await asyncio.sleep(0.01)
            self.assertTrue(server.token_calls, "the refresh never started")
            call.cancel()  # e.g. the MCP client stops the tool call mid-refresh
            with self.assertRaises(asyncio.CancelledError):
                await call
            for _ in range(100):
                if self.saved().get("refresh_token") == "rt-2":
                    break
                await asyncio.sleep(0.02)
            await client.request(RECOVERY)

        asyncio.run(run())
        self.assertEqual(self.saved()["refresh_token"], "rt-2")
        self.assertEqual(len(server.token_calls), 1)

    def test_second_process_uses_tokens_the_first_one_rotated(self):
        self.seed(expires_in=-10)
        server = RotatingWhoop()

        async def run():
            first, second = self.client(server), self.client(server)  # both read rt-1
            await first.request(RECOVERY)
            await second.request(RECOVERY)
            self.assertEqual(len(server.token_calls), 1)
            self.assertEqual(server.api_tokens[-1], "at-2")
            await second.store.update(expires_at=0)
            await second.request(RECOVERY)

        asyncio.run(run())
        self.assertEqual([c["refresh_token"] for c in server.token_calls], ["rt-1", "rt-2"])
        self.assertEqual(self.saved()["refresh_token"], "rt-3")

    def test_rejected_access_token_does_not_overwrite_newer_tokens(self):
        self.seed(expires_in=3600)
        server = RotatingWhoop()

        async def run():
            other_process = TokenStore(self.path)
            stale = self.client(server)

            async def refresh_elsewhere():
                # Another process refreshes after `stale` read at-1 but before WHOOP answers it.
                server.rotate()
                await other_process.update(
                    access_token="at-2", refresh_token="rt-2", expires_at=int(time.time()) + 3600
                )

            server.before_api_reply = refresh_elsewhere
            await stale.request(RECOVERY)

        asyncio.run(run())
        self.assertEqual(server.token_calls, [])
        self.assertEqual(server.api_tokens, ["at-1", "at-2"])
        self.assertEqual(self.saved()["refresh_token"], "rt-2")

    @unittest.skipUnless(os.name == "posix", "the cross-process refresh lock uses flock")
    def test_two_processes_refreshing_at_once_spend_the_token_once(self):
        self.seed(expires_in=-10)
        server = RotatingWhoop(delay=0.2)

        async def run():
            first, second = self.client(server), self.client(server)
            await asyncio.gather(first.request(RECOVERY), second.request(RECOVERY))

        asyncio.run(run())
        self.assertEqual(len(server.token_calls), 1)
        self.assertEqual(self.saved()["refresh_token"], "rt-2")

    def test_refresh_reply_without_a_refresh_token_keeps_the_current_one(self):
        self.seed(expires_in=-10)
        server = RotatingWhoop(return_refresh_token=False)
        asyncio.run(self.client(server).request(RECOVERY))
        self.assertEqual(self.saved()["access_token"], "at-2")
        self.assertEqual(self.saved()["refresh_token"], "rt-1")

    def test_error_messages_leave_out_tokens_and_secrets(self):
        self.seed(expires_in=-10)
        echo = f"bad request rt-1 {CLIENT_SECRET} \x1b[2J" + "x" * 5000

        def server(request):
            if request.url.path == "/oauth/oauth2/token":
                return httpx.Response(400, text=echo)
            return httpx.Response(500, text=f"failed for {request.headers['Authorization']}")

        with self.assertRaises(WhoopAuthError) as refresh:
            asyncio.run(self.client(server).request(RECOVERY))
        message = str(refresh.exception)
        for leaked in ("rt-1", CLIENT_SECRET, "\x1b"):
            self.assertNotIn(leaked, message)
        self.assertIn("400", message)
        self.assertLess(len(message), 600)

        self.seed(expires_in=3600)
        with self.assertRaises(WhoopAuthError) as api:
            asyncio.run(self.client(server).request(RECOVERY))
        self.assertNotIn("at-1", str(api.exception))
        self.assertIn("500", str(api.exception))

    def test_sign_in_failures_without_a_usable_reply_raise_whoop_auth_error(self):
        # Callers (the hosted callback page, the CLI) handle WhoopAuthError; a network error or a
        # page that is not WHOOP's JSON must arrive as one, naming neither the code nor the secret.
        def unreachable(request):
            raise httpx.ConnectError(f"refused: {request.content.decode()}", request=request)

        def portal(_request):
            return httpx.Response(200, text="<html>Sign in to the Wi-Fi</html>")

        for name, server in (("network error", unreachable), ("not JSON", portal)):
            with self.subTest(name):
                with self.assertRaises(WhoopAuthError) as caught:
                    asyncio.run(self.client(server).exchange_code("auth-code-1", "http://localhost/cb"))
                for leaked in ("auth-code-1", CLIENT_SECRET):
                    self.assertNotIn(leaked, str(caught.exception))
                self.assertIsNone(caught.exception.__cause__)
                self.assertFalse(self.path.exists())

    def test_bearer_token_only_goes_to_the_whoop_api_host(self):
        self.seed(expires_in=3600)
        hosts = []

        def server(request):
            hosts.append(request.url.host)
            return httpx.Response(200, json={})

        with self.assertRaises(ValueError):
            asyncio.run(self.client(server).request("@attacker.example/collect"))
        self.assertEqual(hosts, [])


if __name__ == "__main__":
    unittest.main()
