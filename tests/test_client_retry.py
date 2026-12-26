"""Rate limits on read-only WHOOP calls. No network, real credentials or real sleeps."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, call

import httpx

from whoop_mcp.client import TokenStore, WhoopAuthError, WhoopClient

RECOVERY = "/developer/v2/recovery"


def limited(seconds=None):
    headers = {} if seconds is None else {"Retry-After": seconds}
    return httpx.Response(429, headers=headers, text="private response with synthetic-token")


class RetryTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        path = Path(self.enterContext(tempfile.TemporaryDirectory())) / "tokens.json"
        store = TokenStore(path)
        await store.update(access_token="synthetic-token", refresh_token="rt-1",
                           expires_at=int(time.time()) + 3600)
        self.requests = []
        self.replies = []

        def serve(request):
            self.requests.append(request)
            return self.replies.pop(0)

        self.client = WhoopClient("client-id", "client-secret", store)
        await self.client.aclose()
        self.client._http = httpx.AsyncClient(transport=httpx.MockTransport(serve))
        self.addAsyncCleanup(self.client.aclose)
        self.client._sleep = AsyncMock()

    async def test_retries_only_the_limited_page_with_the_same_cursor(self):
        self.replies = [
            httpx.Response(200, json={"records": [{"id": 1}], "next_token": "cursor"}),
            limited("2"),
            httpx.Response(200, json={"records": [{"id": 2}]}),
        ]
        records = await self.client.collect(RECOVERY, "start", "end")
        self.assertEqual(records, [{"id": 1}, {"id": 2}])
        self.assertEqual([r.url.params.get("nextToken") for r in self.requests],
                         [None, "cursor", "cursor"])
        self.assertEqual(self.requests[1].url, self.requests[2].url)
        self.client._sleep.assert_awaited_once_with(2)

    async def test_persistent_limit_uses_bounded_backoff_without_echoing_response(self):
        self.replies = [limited() for _ in range(4)]
        with self.assertRaises(WhoopAuthError) as caught:
            await self.client.request(RECOVERY)
        self.assertEqual(str(caught.exception),
                         f"WHOOP rate limit reached (429) on {RECOVERY}. Try again in a minute.")
        self.assertEqual([r.method for r in self.requests], ["GET"] * 4)
        waits = self.client._sleep.await_args_list
        self.assertEqual(len(waits), 3)
        for wait, base in zip(waits, (1, 2, 4), strict=True):
            self.assertGreaterEqual(wait.args[0], base)
            self.assertLessEqual(wait.args[0], base + 0.25)

    async def test_invalid_delays_use_backoff_and_large_delays_are_capped(self):
        for value in ("-2", "NaN", "inf", "later"):
            with self.subTest(value=value[:8]):
                self.client._sleep.reset_mock()
                self.replies = [limited(value), httpx.Response(200, json={})]
                await self.client.request(RECOVERY)
                self.client._sleep.assert_awaited_once()
                delay = self.client._sleep.await_args.args[0]
                self.assertTrue(1 <= delay <= 1.25)
        for value, expected in (("9" * 5000, 30), ("0", 0), (" 1.5 ", 1.5)):
            with self.subTest(value=value[:8]):
                self.client._sleep.reset_mock()
                self.replies = [limited(value), httpx.Response(200, json={})]
                await self.client.request(RECOVERY)
                self.client._sleep.assert_awaited_once_with(expected)

    async def test_wait_budget_is_shared_across_pages_and_reset_after_failure(self):
        self.replies = [
            limited("20"),
            httpx.Response(200, json={"records": [{"id": 1}], "next_token": "cursor"}),
            limited("20"),
        ]
        with self.assertRaisesRegex(WhoopAuthError, "rate limit"):
            await self.client.collect(RECOVERY, "start", "end")
        self.client._sleep.assert_awaited_once_with(20)
        self.replies = [limited("20"), httpx.Response(200, json={})]
        self.assertEqual(await self.client.request(RECOVERY), {})
        self.assertEqual(self.client._sleep.await_args_list, [call(20), call(20)])

    async def test_rate_limits_do_not_consume_or_reset_the_single_401_retry(self):
        self.replies = [
            limited("1"),
            httpx.Response(401),
            httpx.Response(200, json={"access_token": "new-token", "refresh_token": "rt-2"}),
            limited("2"),
            httpx.Response(401, json={"error": "unauthorized"}),
        ]
        with self.assertRaisesRegex(WhoopAuthError, "WHOOP API 401"):
            await self.client.request(RECOVERY)
        self.assertEqual([r.method for r in self.requests], ["GET", "GET", "POST", "GET", "GET"])
        self.assertEqual(self.requests[-1].headers["Authorization"], "Bearer new-token")
        self.assertEqual(self.client._sleep.await_args_list, [call(1), call(2)])

    async def test_does_not_retry_a_rate_limited_token_refresh(self):
        self.replies = [httpx.Response(401), httpx.Response(429, json={"error": "busy"})]
        with self.assertRaisesRegex(WhoopAuthError, "Refresh failed: 429"):
            await self.client.request(RECOVERY)
        self.assertEqual([r.method for r in self.requests], ["GET", "POST"])
        self.client._sleep.assert_not_awaited()
