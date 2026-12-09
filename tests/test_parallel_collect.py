"""Summary tools read their WHOOP collections side by side, with the same results and errors.

get_trends, get_strain_vs_next_night and get_weekly_summary fetch their three or four
collections at once through WhoopClient.collect_all, and WhoopClient.request keeps at most
MAX_CONCURRENT_REQUESTS requests in flight. These tests serve the synthetic records from
structured_cases through a fake WHOOP API that answers after a short delay and counts the
requests in flight, and compare each tool with the same tool reading its collections one after
another, as the tools did before (collect_all patched to await each collect in turn).
"""
import asyncio
import gc
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qsl

import httpx
from mcp.server.fastmcp import FastMCP
from structured_cases import (
    CASES,
    CYCLE_PATH,
    DATA,
    NOW,
    RECOVERY_PATH,
    SLEEP_PATH,
    WORKOUT_PATH,
    golden_path,
    serve,
)

from whoop_mcp import client as client_module
from whoop_mcp import tools
from whoop_mcp.client import MAX_CONCURRENT_REQUESTS, TokenStore, WhoopClient
from whoop_mcp.config import write_private_json
from whoop_mcp.tools import register_tools

TOKEN_PATH = "/oauth/oauth2/token"
ALL_FOUR = (RECOVERY_PATH, SLEEP_PATH, CYCLE_PATH, WORKOUT_PATH)
# Answer the four collections at different speeds, so they finish in another order than the
# tools ask for them.
STAGGERED = {RECOVERY_PATH: 0.004, SLEEP_PATH: 0.001, CYCLE_PATH: 0.003, WORKOUT_PATH: 0.002}


class FrozenClock(datetime):
    """whoop_mcp.tools' datetime, with now() fixed at structured_cases.NOW."""

    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


def frozen_clock():
    return patch.object(tools, "datetime", FrozenClock)


async def one_after_another(self, paths, start, end, max_records=200):
    """collect_all as the tools fetched before: each collection once the previous one is done."""
    return [await self.collect(path, start, end, max_records) for path in paths]


def sequential():
    return patch.object(WhoopClient, "collect_all", one_after_another)


class SlowWhoop:
    """A fake WHOOP API that answers after a delay, so requests overlap, and records them.

    List requests are answered from a structured_cases data set by serve(), after the path's
    entry in `delays` (else `delay`) seconds; a path in `fail` answers with that status instead.
    The token endpoint works like WHOOP's: each refresh token works once and a refresh issues a
    new access token and refresh token. The API accepts the access tokens in `access`.
    """

    def __init__(self, data, delay=0.005, delays=None, fail=None, refresh_delay=0.0):
        self.data = data
        self.delay = delay
        self.delays = delays or {}
        self.fail = fail or {}
        self.refresh_delay = refresh_delay
        self.generation = 1
        self.refresh_token = "rt-1"
        self.access = {"at-1"}
        self.refreshes = []  # the refresh token each refresh request sent
        self.requests = []  # (path, query parameters, bearer token) of each API request
        self.cancelled = []  # paths of the API requests cancelled before an answer
        self.in_flight = 0
        self.max_in_flight = 0

    async def __call__(self, request):
        if request.url.path == TOKEN_PATH:
            return await self.token(request)
        path = request.url.path
        token = request.headers.get("Authorization", "").removeprefix("Bearer ")
        self.requests.append((path, tuple(sorted(request.url.params.items())), token))
        self.in_flight += 1
        self.max_in_flight = max(self.max_in_flight, self.in_flight)
        try:
            await asyncio.sleep(self.delays.get(path, self.delay))
        except asyncio.CancelledError:
            self.cancelled.append(path)
            raise
        finally:
            self.in_flight -= 1
        if token not in self.access:
            return httpx.Response(401, json={"error": "unauthorized"})
        if path in self.fail:
            return httpx.Response(self.fail[path], json={"error": f"synthetic failure on {path}"})
        status, body = serve(self.data, path, dict(request.url.params))
        return httpx.Response(status, json=body)

    async def token(self, request):
        form = dict(parse_qsl(request.content.decode()))
        self.refreshes.append(form.get("refresh_token"))
        if form.get("refresh_token") != self.refresh_token:
            return httpx.Response(400, json={"error": "invalid_grant"})
        self.generation += 1
        self.refresh_token = f"rt-{self.generation}"
        self.access = {f"at-{self.generation}"}
        await asyncio.sleep(self.refresh_delay)
        return httpx.Response(200, json={
            "access_token": f"at-{self.generation}",
            "refresh_token": self.refresh_token,
            "expires_in": 3600,
            "scope": "offline",
        })

    def paths(self):
        return [path for path, _, _ in self.requests]


class ParallelCase(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.servers = 0

    def server(self, fake, expires_in=3600):
        """A FastMCP server whose WhoopClient talks to `fake`, with its own token file."""
        self.servers += 1
        self.token_file = self.tmp / f"tokens-{self.servers}.json"
        write_private_json(self.token_file, {
            "access_token": "at-1",
            "refresh_token": "rt-1",
            "expires_at": int(time.time()) + expires_in,
        })
        whoop = WhoopClient("id", "secret", TokenStore(self.token_file))
        whoop._http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
        mcp = FastMCP("whoop-parallel-test")
        register_tools(mcp, whoop)
        return mcp

    def call(self, mcp, tool, args):
        """The tool's text and structured result."""
        with frozen_clock():
            content, structured = asyncio.run(mcp.call_tool(tool, args))
        return content[0].text, structured

    def failing_call(self, mcp, tool, args):
        """Call a tool that fails. Returns its error, once sure it left no task behind."""

        async def run():
            with self.assertRaises(Exception) as caught:
                await mcp.call_tool(tool, args)
            self.assertEqual(asyncio.all_tasks(), {asyncio.current_task()})
            return str(caught.exception)

        # An abandoned task, or one whose error nobody read, is reported on the asyncio logger.
        with frozen_clock(), self.assertNoLogs("asyncio", level="WARNING"):
            error = asyncio.run(run())
            gc.collect()
        return error


class SameResultsTests(ParallelCase):
    def test_results_and_requests_match_reading_one_collection_after_another(self):
        cases = [(case, data, tool, args) for case, data, tool, args in CASES if tool in (
            "get_trends", "get_strain_vs_next_night", "get_weekly_summary"
        )]
        self.assertEqual(len(cases), 11)
        # Longer windows than the golden cases, so every collection takes several pages.
        longer = [
            (None, "full", "get_trends", {"days": 90}),
            (None, "full", "get_strain_vs_next_night", {"days": 90}),
            (None, "full", "get_weekly_summary", {"weeks": 26}),
        ]
        for case, data_name, tool, args in cases + longer:
            with self.subTest(case=case, tool=tool, args=args):
                at_once = SlowWhoop(DATA[data_name], delays=STAGGERED)
                result = self.call(self.server(at_once), tool, args)
                in_turn = SlowWhoop(DATA[data_name], delays=STAGGERED)
                with sequential():
                    expected = self.call(self.server(in_turn), tool, args)
                self.assertEqual(result, expected)
                # The same requests, only sent side by side.
                self.assertCountEqual(at_once.requests, in_turn.requests)
                if case is not None:
                    self.assertEqual(result[0] + "\n", golden_path(case).read_text(encoding="utf-8"))


class OverlapTests(ParallelCase):
    def test_collections_are_read_at_the_same_time(self):
        for tool, args, collections in (
            ("get_trends", {"days": 30}, 4),
            ("get_strain_vs_next_night", {"days": 30}, 3),
            ("get_weekly_summary", {"weeks": 4}, 4),
        ):
            with self.subTest(tool=tool):
                at_once = SlowWhoop(DATA["full"], delay=0.02)
                self.call(self.server(at_once), tool, args)
                self.assertEqual(at_once.max_in_flight, collections)
                # The fake counts right: one after another, never more than one request.
                in_turn = SlowWhoop(DATA["full"], delay=0.02)
                with sequential():
                    self.call(self.server(in_turn), tool, args)
                self.assertEqual(in_turn.max_in_flight, 1)

    def test_overlapping_tool_calls_share_the_cap(self):
        calls = (
            ("get_trends", {"days": 90}),
            ("get_strain_vs_next_night", {"days": 90}),
            ("get_weekly_summary", {"weeks": 26}),
        )
        fake = SlowWhoop(DATA["full"], delay=0.01)
        mcp = self.server(fake)

        async def all_at_once():
            return await asyncio.gather(*(mcp.call_tool(tool, args) for tool, args in calls))

        with frozen_clock():
            results = asyncio.run(all_at_once())
        # Eleven collections at once, and never more requests in flight than the cap.
        self.assertEqual(fake.max_in_flight, min(MAX_CONCURRENT_REQUESTS, 11))
        for (tool, args), (content, structured) in zip(calls, results, strict=True):
            alone = self.call(self.server(SlowWhoop(DATA["full"])), tool, args)
            self.assertEqual((content[0].text, structured), alone)

    def test_a_lower_cap_holds_and_changes_nothing_else(self):
        expected = self.call(self.server(SlowWhoop(DATA["full"])), "get_trends", {"days": 90})
        for cap in (1, 2, 3):
            with self.subTest(cap=cap), patch.object(client_module, "MAX_CONCURRENT_REQUESTS", cap):
                fake = SlowWhoop(DATA["full"])
                mcp = self.server(fake)
                # Twice on one client, each in its own event loop, as the tests elsewhere do.
                for _ in range(2):
                    self.assertEqual(self.call(mcp, "get_trends", {"days": 90}), expected)
                self.assertEqual(fake.max_in_flight, cap)


class FailureTests(ParallelCase):
    def errors(self, tool, args, **fake_args):
        """The tool's error read side by side and one after another, and the side-by-side fake."""
        at_once = SlowWhoop(DATA["full"], **fake_args)
        error = self.failing_call(self.server(at_once), tool, args)
        with sequential():
            expected = self.failing_call(self.server(SlowWhoop(DATA["full"], **fake_args)), tool, args)
        return error, expected, at_once

    def test_a_failed_collection_fails_the_tool_as_before_and_stops_the_ones_after_it(self):
        # get_trends reads recovery, sleep, cycles, workouts. Sleep fails at once, while the others
        # are still on their first page.
        error, expected, fake = self.errors(
            "get_trends", {"days": 90}, delay=0.05, delays={SLEEP_PATH: 0.001}, fail={SLEEP_PATH: 503}
        )
        self.assertEqual(error, expected)
        self.assertIn(f"WHOOP API 503 on {SLEEP_PATH}", error)
        # Cycles and workouts come after sleep: stopped mid-request, and nothing more asked.
        self.assertCountEqual(fake.cancelled, [CYCLE_PATH, WORKOUT_PATH])
        self.assertEqual((fake.paths().count(CYCLE_PATH), fake.paths().count(WORKOUT_PATH)), (1, 1))
        # Recovery comes first and was read to the end, as it was one after another.
        self.assertEqual(fake.paths().count(RECOVERY_PATH), 3)

    def test_the_first_failure_in_the_tools_order_wins_whichever_fails_first(self):
        # Cycles fails at once and recovery only later. One after another, recovery's error came
        # first, so it still does; sleep and workouts are stopped.
        error, expected, fake = self.errors(
            "get_trends",
            {"days": 90},
            delay=0.2,
            delays={CYCLE_PATH: 0.001, RECOVERY_PATH: 0.02},
            fail={RECOVERY_PATH: 500, CYCLE_PATH: 503},
        )
        self.assertEqual(error, expected)
        self.assertIn(f"WHOOP API 500 on {RECOVERY_PATH}", error)
        self.assertCountEqual(fake.cancelled, [SLEEP_PATH, WORKOUT_PATH])

    def test_every_multi_collection_tool_fails_the_same_way_as_before(self):
        for tool, args in (
            ("get_trends", {"days": 30}),
            ("get_strain_vs_next_night", {"days": 30}),
            ("get_weekly_summary", {"weeks": 4}),
        ):
            for failing in ALL_FOUR:
                if tool == "get_strain_vs_next_night" and failing == WORKOUT_PATH:
                    continue
                with self.subTest(tool=tool, failing=failing):
                    error, expected, _ = self.errors(tool, args, delays=STAGGERED, fail={failing: 502})
                    self.assertEqual(error, expected)
                    self.assertIn(f"WHOOP API 502 on {failing}", error)

    def test_a_refused_refresh_fails_the_tool_as_before_after_one_refresh(self):
        fake = SlowWhoop(DATA["full"])
        fake.refresh_token = "rt-other"  # WHOOP no longer accepts the stored refresh token
        error = self.failing_call(self.server(fake, expires_in=-10), "get_trends", {"days": 30})
        in_turn = SlowWhoop(DATA["full"])
        in_turn.refresh_token = "rt-other"
        with sequential():
            expected = self.failing_call(self.server(in_turn, expires_in=-10), "get_trends", {"days": 30})
        self.assertEqual(error, expected)
        self.assertIn("Refresh failed: 400 invalid_grant", error)
        self.assertEqual((fake.refreshes, fake.requests), (["rt-1"], []))

    def test_cancelling_the_tool_call_cancels_every_collection(self):
        fake = SlowWhoop(DATA["full"], delay=0.5)
        mcp = self.server(fake)

        async def run():
            call = asyncio.create_task(mcp.call_tool("get_trends", {"days": 90}))
            for _ in range(200):
                if fake.in_flight == 4:
                    break
                await asyncio.sleep(0.005)
            self.assertEqual(fake.in_flight, 4)
            call.cancel()  # e.g. the MCP client stops the tool call
            with self.assertRaises(asyncio.CancelledError):
                await call
            self.assertEqual(asyncio.all_tasks(), {asyncio.current_task()})

        with frozen_clock(), self.assertNoLogs("asyncio", level="WARNING"):
            asyncio.run(run())
            gc.collect()
        self.assertCountEqual(fake.cancelled, ALL_FOUR)
        self.assertEqual(fake.in_flight, 0)


class TokenRefreshTests(ParallelCase):
    """WHOOP spends a refresh token on its first use, so collections read at once share one refresh."""

    def saved(self):
        return json.loads(self.token_file.read_text())

    def test_an_expired_token_is_refreshed_once_for_every_collection(self):
        expected = self.call(self.server(SlowWhoop(DATA["full"])), "get_trends", {"days": 90})
        fake = SlowWhoop(DATA["full"], refresh_delay=0.05)
        result = self.call(self.server(fake, expires_in=-10), "get_trends", {"days": 90})
        self.assertEqual(result, expected)
        self.assertEqual(fake.refreshes, ["rt-1"])
        self.assertEqual({token for _, _, token in fake.requests}, {"at-2"})
        self.assertEqual(self.saved()["refresh_token"], "rt-2")

    def test_a_token_whoop_rejects_mid_call_is_refreshed_once(self):
        expected = self.call(self.server(SlowWhoop(DATA["full"])), "get_trends", {"days": 90})
        fake = SlowWhoop(DATA["full"], delay=0.02, refresh_delay=0.02)
        fake.access = set()  # WHOOP stopped taking at-1 before its local expiry
        result = self.call(self.server(fake), "get_trends", {"days": 90})
        self.assertEqual(result, expected)
        self.assertEqual(fake.refreshes, ["rt-1"])
        # The four first pages went out with at-1 together, were refused, and were retried with
        # the one new token, as was everything after them.
        rejected = [(path, token) for path, _, token in fake.requests if token == "at-1"]
        self.assertCountEqual(rejected, [(path, "at-1") for path in ALL_FOUR])
        self.assertEqual(len(fake.requests), len(rejected) + 12)
        self.assertEqual(self.saved()["refresh_token"], "rt-2")



class TimingMeasurementTests(ParallelCase):  # TEMPORARY: removed before review
    def test_print_timing(self):
        import sys

        for tool, args in (
            ("get_trends", {"days": 90}),
            ("get_strain_vs_next_night", {"days": 90}),
            ("get_weekly_summary", {"weeks": 26}),
        ):
            for latency in (0.1, 0.3):
                at_once = SlowWhoop(DATA["full"], delay=latency)
                mcp = self.server(at_once)
                began = time.perf_counter()
                self.call(mcp, tool, args)
                parallel = time.perf_counter() - began
                in_turn = SlowWhoop(DATA["full"], delay=latency)
                mcp = self.server(in_turn)
                with sequential():
                    began = time.perf_counter()
                    self.call(mcp, tool, args)
                    serial = time.perf_counter() - began
                print(
                    f"TIMING {tool} {args} latency={latency}s requests={len(at_once.requests)}: "
                    f"one after another {serial:.3f}s, side by side {parallel:.3f}s",
                    file=sys.stderr,
                )

if __name__ == "__main__":
    unittest.main()
