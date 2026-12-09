"""WhoopClient on the edge cases real setups hit: rejected tokens, failed refreshes, server and
network errors, replies that aren't JSON, and paging.

Built on the fakes in test_token_rotation.py (RotatingWhoop) and test_tools_and_stdio.py
(FakeWhoop), with httpx.MockTransport in place of the network. Synthetic tokens only.
"""
import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

import httpx

from test_token_rotation import RotatingWhoop
from test_tools_and_stdio import FakeWhoop
from whoop_mcp.client import (
    MAX_PAGE_SIZE,
    REFRESH_LOCK_TIMEOUT,
    TokenStore,
    WhoopAuthError,
    WhoopClient,
)
from whoop_mcp.config import write_private_json

RECOVERY = "/developer/v2/recovery"
TOKEN_PATH = "/oauth/oauth2/token"
START = "2026-01-01T00:00:00.000Z"
END = "2026-01-31T00:00:00.000Z"
HINT = "Run `whoop-mcp auth` to sign in again."


class RevokedWhoop(RotatingWhoop):
    """Fake WHOOP that still refreshes tokens but accepts no access token on the API."""

    def __init__(self):
        super().__init__()
        self.access_tokens = set()

    def rotate(self):
        super().rotate()
        self.access_tokens = set()


class EndlessPages:
    """A collection with more records than any cap: every page is full and has a next_token."""

    def __init__(self):
        self.calls = []

    def __call__(self, request):
        self.calls.append(request.url.params)
        page = int(request.url.params.get("nextToken", "p0")[1:])
        size = int(request.url.params["limit"])
        records = [{"id": page * size + i} for i in range(size)]
        return httpx.Response(200, json={"records": records, "next_token": f"p{page + 1}"})


def two_pages(last_page_extra):
    """Two pages of one record each; the second carries `last_page_extra` (its next_token)."""
    calls = []

    def server(request):
        calls.append(request.url.params.get("nextToken"))
        if request.url.params.get("nextToken") is None:
            return httpx.Response(200, json={"records": [{"id": 1}], "next_token": "page-2"})
        return httpx.Response(200, json={"records": [{"id": 2}], **last_page_extra})

    return server, calls


def api_reply(status, **body):
    """A server that answers every API request with this status and body, and never refreshes."""
    calls = []

    def server(request):
        if request.url.path == TOKEN_PATH:
            raise AssertionError("this reply must not trigger a refresh")
        calls.append(request)
        return httpx.Response(status, **body)

    return server, calls


def token_reply(status, **body):
    """A server whose token endpoint answers with this status and body; API calls are recorded."""
    api_calls = []

    def server(request):
        if request.url.path == TOKEN_PATH:
            return httpx.Response(status, **body)
        api_calls.append(request.url.path)
        return httpx.Response(200, json={"records": []})

    return server, api_calls


def fails_once(error_type):
    """A server whose first API request raises `error_type`, then answers normally."""
    seen = []

    def server(request):
        if request.url.path == TOKEN_PATH:
            raise AssertionError("a network error must not trigger a refresh")
        seen.append(request.headers["Authorization"])
        if len(seen) == 1:
            raise error_type("synthetic network failure", request=request)
        return httpx.Response(200, json={"records": []})

    return server, seen


class ClientEdgeTests(unittest.TestCase):
    def setUp(self):
        self.path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tokens.json"

    def seed(self, expires_in, refresh_token="rt-1"):
        tokens = {
            "access_token": "at-1",
            "refresh_token": refresh_token,
            "expires_at": int(time.time()) + expires_in,
        }
        write_private_json(self.path, tokens)
        return tokens

    def client(self, server):
        client = WhoopClient("client-id", "client-secret", TokenStore(self.path), auth_hint=HINT)
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(server))
        return client

    def saved(self):
        return json.loads(self.path.read_text(encoding="utf-8"))

    # --- 401 and refresh ---

    def test_rejected_access_token_is_refreshed_and_the_call_retried(self):
        self.seed(expires_in=3600)  # not expired, but WHOOP no longer accepts it
        server = RotatingWhoop()
        server.access_tokens = set()

        result = asyncio.run(self.client(server).request(RECOVERY))

        self.assertEqual(result, {"records": []})
        self.assertEqual(server.api_tokens, ["at-1", "at-2"])
        self.assertEqual([c["refresh_token"] for c in server.token_calls], ["rt-1"])
        self.assertEqual(self.saved()["access_token"], "at-2")
        self.assertEqual(self.saved()["refresh_token"], "rt-2")

    def test_calls_rejected_together_spend_the_refresh_token_once(self):
        self.seed(expires_in=3600)
        server = RotatingWhoop(delay=0.1)
        server.access_tokens = set()

        async def run():
            client = self.client(server)
            return await asyncio.gather(*(client.request(RECOVERY) for _ in range(3)))

        self.assertEqual(asyncio.run(run()), [{"records": []}] * 3)
        self.assertEqual(len(server.token_calls), 1)
        self.assertEqual(self.saved()["refresh_token"], "rt-2")

    def test_a_second_401_after_refreshing_raises_instead_of_looping(self):
        self.seed(expires_in=3600)
        server = RevokedWhoop()

        with self.assertRaises(WhoopAuthError) as caught:
            asyncio.run(self.client(server).request(RECOVERY))

        self.assertEqual(str(caught.exception), f"WHOOP API 401 on {RECOVERY}: unauthorized")
        self.assertEqual(server.api_tokens, ["at-1", "at-2"])
        self.assertEqual(len(server.token_calls), 1)

    def test_rejected_refresh_names_the_fix_and_a_new_sign_in_works_without_a_restart(self):
        # Expired access token, or one WHOOP rejects: either way the refresh token is no longer
        # WHOOP's current one, so the refresh gets invalid_grant.
        for name, expires_in, rejected in (("expired", -10, False), ("rejected", 3600, True)):
            with self.subTest(name):
                self.seed(expires_in, refresh_token="rt-old")
                server = RotatingWhoop()
                if rejected:
                    server.access_tokens = set()
                client = self.client(server)

                with self.assertRaises(WhoopAuthError) as caught:
                    asyncio.run(client.request(RECOVERY))
                self.assertEqual(str(caught.exception), f"Refresh failed: 400 invalid_grant. {HINT}")
                self.assertEqual(server.api_tokens, ["at-1"] if rejected else [])
                self.assertEqual(len(server.token_calls), 1)
                self.assertEqual(self.saved()["refresh_token"], "rt-old")

                # The user signs in again (another process writes the file); the same client
                # picks the new token up on its next call.
                write_private_json(self.path, {"refresh_token": "rt-1", "expires_at": 0})
                self.assertEqual(asyncio.run(client.request(RECOVERY)), {"records": []})
                self.assertEqual(self.saved()["refresh_token"], "rt-2")

    def test_no_refresh_token_names_the_fix_without_calling_whoop(self):
        server, calls = api_reply(200, json={})
        with self.assertRaises(WhoopAuthError) as caught:
            asyncio.run(self.client(server).request(RECOVERY))
        self.assertEqual(str(caught.exception), f"No refresh token. {HINT}")
        self.assertEqual(calls, [])

    def test_refresh_reply_without_an_access_token_raises_and_keeps_the_tokens(self):
        replies = {
            "html page": {"text": "<html>Sign in to the Wi-Fi</html>"},
            "empty object": {"json": {}},
            "list": {"json": []},
            "no access token": {"json": {"token_type": "bearer"}},
        }
        for name, body in replies.items():
            with self.subTest(name):
                tokens = self.seed(expires_in=-10)
                server, api_calls = token_reply(200, **body)
                with self.assertRaises(WhoopAuthError) as caught:
                    asyncio.run(self.client(server).request(RECOVERY))
                self.assertEqual(
                    str(caught.exception), "Refresh failed: WHOOP's 200 reply held no access token."
                )
                self.assertEqual(self.saved(), tokens)
                self.assertEqual(api_calls, [])

    # --- server errors, odd bodies, network errors and timeouts ---

    def test_server_errors_raise_one_short_line_and_keep_the_token(self):
        page = "<html>\n<head><title>500 Internal Server Error</title></head>\n</html>\n"
        replies = (
            ({"json": {"message": "Internal Server Error"}}, "Internal Server Error"),
            ({"text": page}, "<html> <head><title>500 Internal Server Error</title></head> </html>"),
            ({"json": ["boom"]}, '["boom"]'),
        )
        for body, detail in replies:
            with self.subTest(detail):
                self.seed(expires_in=3600)
                server, _ = api_reply(500, **body)
                with self.assertRaises(WhoopAuthError) as caught:
                    asyncio.run(self.client(server).request(RECOVERY))
                self.assertEqual(str(caught.exception), f"WHOOP API 500 on {RECOVERY}: {detail}")
                self.assertEqual(self.saved()["access_token"], "at-1")

    def test_success_reply_that_is_not_a_json_object_raises_a_clear_error(self):
        replies = {
            "html page": {"text": "<html>Blocked by your network</html>"},
            "empty body": {"content": b""},
            "cut-off json": {"content": b'{"records": [{"id"'},
            "json list": {"json": []},
            "json null": {"content": b"null"},
        }
        expected = f"WHOOP API 200 on {RECOVERY}: the reply was not a JSON object."
        for name, body in replies.items():
            with self.subTest(name):
                self.seed(expires_in=3600)
                server, _ = api_reply(200, **body)
                client = self.client(server)
                with self.assertRaises(WhoopAuthError) as caught:
                    asyncio.run(client.request(RECOVERY))
                self.assertEqual(str(caught.exception), expected)
                with self.assertRaises(WhoopAuthError):  # collect() fails the same way
                    asyncio.run(client.collect(RECOVERY, START, END))
                self.assertEqual(self.saved()["access_token"], "at-1")

    def test_network_errors_and_timeouts_reach_the_caller_and_keep_the_token(self):
        # Callers that handle a lost connection catch httpx.HTTPError; the token is still good.
        for error_type in (httpx.ConnectError, httpx.ConnectTimeout, httpx.ReadTimeout):
            with self.subTest(error_type.__name__):
                self.seed(expires_in=3600)
                server, seen = fails_once(error_type)
                client = self.client(server)
                with self.assertRaises(httpx.HTTPError) as caught:
                    asyncio.run(client.request(RECOVERY))
                self.assertIsInstance(caught.exception, error_type)
                self.assertEqual(asyncio.run(client.request(RECOVERY)), {"records": []})
                self.assertEqual(seen, ["Bearer at-1", "Bearer at-1"])
                self.assertEqual(self.saved()["access_token"], "at-1")

    def test_timeout_during_refresh_keeps_the_refresh_token_for_the_next_call(self):
        self.seed(expires_in=-10)
        whoop = RotatingWhoop()
        timed_out = []

        async def server(request):
            if request.url.path == TOKEN_PATH and not timed_out:
                timed_out.append(request)
                raise httpx.ConnectTimeout("synthetic connect timeout", request=request)
            return await whoop(request)

        client = self.client(server)
        with self.assertRaises(httpx.ConnectTimeout):
            asyncio.run(client.request(RECOVERY))
        self.assertEqual(self.saved()["refresh_token"], "rt-1")
        self.assertEqual(whoop.api_tokens, [])

        self.assertEqual(asyncio.run(client.request(RECOVERY)), {"records": []})
        self.assertEqual([c["refresh_token"] for c in whoop.token_calls], ["rt-1"])
        self.assertEqual(self.saved()["refresh_token"], "rt-2")

    def test_http_timeouts_are_finite_and_shorter_than_the_refresh_lock_wait(self):
        # A hung WHOOP can't hang a tool call forever, and a healthy refresh in another process
        # always finishes before this one stops waiting for its lock.
        client = WhoopClient("client-id", "client-secret", TokenStore(self.path))
        try:
            timeout = client._http.timeout
            for phase in ("connect", "read", "write", "pool"):
                with self.subTest(phase):
                    value = getattr(timeout, phase)
                    self.assertIsNotNone(value)
                    self.assertGreater(value, 0)
                    self.assertLess(value, REFRESH_LOCK_TIMEOUT)
        finally:
            asyncio.run(client.aclose())

    # --- paging ---

    def test_collect_stops_at_the_cap_without_fetching_more_pages(self):
        self.seed(expires_in=3600)
        for cap, pages in ((1, 1), (25, 1), (26, 2), (60, 3)):
            with self.subTest(cap=cap):
                server = EndlessPages()
                records = asyncio.run(self.client(server).collect(RECOVERY, START, END, cap))
                self.assertEqual([r["id"] for r in records], list(range(cap)))
                self.assertEqual(len(server.calls), pages)
                self.assertEqual(
                    [p.get("nextToken") for p in server.calls], [None, "p1", "p2"][:pages]
                )
                for params in server.calls:
                    self.assertEqual(
                        (params["start"], params["end"], params["limit"]),
                        (START, END, str(MAX_PAGE_SIZE)),
                    )

    def test_collect_stops_when_the_last_page_has_no_next_token(self):
        self.seed(expires_in=3600)
        for extra in ({}, {"next_token": None}, {"next_token": ""}):
            with self.subTest(extra=extra):
                server, calls = two_pages(extra)
                records = asyncio.run(self.client(server).collect(RECOVERY, START, END))
                self.assertEqual(records, [{"id": 1}, {"id": 2}])
                self.assertEqual(calls, [None, "page-2"])
        server, calls = api_reply(200, json={})  # no records and no next_token
        self.assertEqual(asyncio.run(self.client(server).collect(RECOVERY, START, END)), [])
        self.assertEqual(len(calls), 1)

    def test_page_passes_next_token_through_and_leaves_it_out_of_the_first_request(self):
        self.seed(expires_in=3600)
        fake = FakeWhoop()

        async def run():
            client = self.client(fake)
            first = await client.page(RECOVERY, START, END)
            second = await client.page(RECOVERY, START, END, next_token=first["next_token"])
            return first, second

        first, second = asyncio.run(run())
        self.assertNotIn("nextToken", fake.calls[0].url.params)
        self.assertEqual(first["next_token"], "page-2")
        self.assertEqual(fake.calls[1].url.params["nextToken"], "page-2")
        self.assertEqual(len(second["records"]), 2)
        self.assertIsNone(second["next_token"])

        # A token with characters that need escaping in a URL arrives unchanged.
        token = "MTIz+OjEy/MzEy=="
        server, calls = api_reply(200, json={"records": []})
        asyncio.run(self.client(server).page(RECOVERY, START, END, next_token=token))
        self.assertEqual(calls[0].url.params["nextToken"], token)

    def test_page_limit_is_clamped_to_whoops_range(self):
        self.seed(expires_in=3600)
        for limit, sent in ((-5, "1"), (0, "1"), (1, "1"), (10, "10"), (25, "25"), (26, "25"),
                            (500, "25")):
            with self.subTest(limit=limit):
                fake = FakeWhoop()
                asyncio.run(self.client(fake).page(RECOVERY, START, END, limit=limit))
                self.assertEqual(fake.calls[0].url.params["limit"], sent)


if __name__ == "__main__":
    unittest.main()
