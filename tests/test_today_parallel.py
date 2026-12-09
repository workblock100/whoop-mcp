"""get_today reads the current cycle, the latest recovery and the last sleep at once.

A part that WHOOP refuses (a WhoopAuthError) comes back as <key>_error while the other parts
still return. Any other error fails the call as reading the parts one after another would, with
the first error in the order cycle, recovery, sleep. An expired token is refreshed once for all
three reads, a cancelled call cancels all three, and no read is left running. WHOOP is faked by
test_parallel_collect's SlowWhoop, which serves structured_cases' synthetic records after a
delay and counts the requests in flight.
"""
import asyncio
import gc
import itertools
import json
import unittest

import httpx
from structured_cases import CASES, CYCLE_PATH, DATA, RECOVERY_PATH, SLEEP_PATH, golden_path
from test_parallel_collect import ParallelCase, SlowWhoop, frozen_clock

PARTS = (("current_cycle", CYCLE_PATH), ("latest_recovery", RECOVERY_PATH), ("last_sleep", SLEEP_PATH))
PATHS = tuple(path for _, path in PARTS)
# Answer the three parts at different speeds, in the order asked or the other way round. The
# gaps are wider than Windows' 15.6 ms timer tick.
IN_ORDER = {CYCLE_PATH: 0.002, RECOVERY_PATH: 0.025, SLEEP_PATH: 0.05}
REVERSED = {CYCLE_PATH: 0.05, RECOVERY_PATH: 0.025, SLEEP_PATH: 0.002}
# window(2) at structured_cases.NOW, and one page of 5.
QUERY = {"start": "2026-03-16T15:30:00.000Z", "end": "2026-03-18T15:30:00.000Z", "limit": "5"}


class Unreachable(SlowWhoop):
    """SlowWhoop, except that requests to the paths in `unreachable` end in a network error after
    their delay. WhoopClient lets that error through; it is not a WhoopAuthError."""

    def __init__(self, data, unreachable, **kwargs):
        super().__init__(data, **kwargs)
        self.unreachable = unreachable

    async def __call__(self, request):
        response = await super().__call__(request)
        if request.url.path in self.unreachable:
            raise httpx.ConnectError(f"synthetic: could not reach {request.url.path}", request=request)
        return response


class TodayCase(ParallelCase):
    def today(self, fake, expires_in=3600):
        """get_today's text and structured result, once sure it left no task behind."""
        mcp = self.server(fake, expires_in)

        async def run():
            content, structured = await mcp.call_tool("get_today", {})
            self.assertEqual(asyncio.all_tasks(), {asyncio.current_task()})
            return content[0].text, structured

        # An abandoned task, or one whose error nobody read, is reported on the asyncio logger.
        with frozen_clock(), self.assertNoLogs("asyncio", level="WARNING"):
            result = asyncio.run(run())
            gc.collect()
        return result

    def saved(self):
        return json.loads(self.token_file.read_text())


class ResultTests(TodayCase):
    def test_output_matches_the_golden_files_whichever_part_answers_first(self):
        cases = [(case, data) for case, data, tool, _ in CASES if tool == "get_today"]
        self.assertEqual(len(cases), 4)
        for case, data_name in cases:
            for delays in (IN_ORDER, REVERSED):
                with self.subTest(case=case, delays=delays):
                    fake = SlowWhoop(DATA[data_name], delays=delays)
                    text, _ = self.today(fake)
                    self.assertEqual(text + "\n", golden_path(case).read_text(encoding="utf-8"))
                    # One request per part, as before: one page of 5 over the last 2 days.
                    self.assertCountEqual(fake.paths(), PATHS)
                    for _, params, _ in fake.requests:
                        self.assertEqual(dict(params), QUERY)

    def test_the_three_reads_are_in_flight_together(self):
        fake = SlowWhoop(DATA["full"], delay=0.05)
        self.today(fake)
        self.assertEqual(fake.max_in_flight, 3)


class PartialFailureTests(TodayCase):
    def test_a_part_whoop_refuses_is_its_error_and_the_others_still_return(self):
        _, full = self.today(SlowWhoop(DATA["full"]))
        for count in (1, 2, 3):
            for failing in itertools.combinations(PATHS, count):
                for delays in (IN_ORDER, REVERSED):
                    with self.subTest(failing=failing, delays=delays):
                        fake = SlowWhoop(DATA["full"], delays=delays, fail=dict.fromkeys(failing, 503))
                        text, result = self.today(fake)
                        expected = {}
                        for key, path in PARTS:
                            if path in failing:
                                expected[f"{key}_error"] = f"WHOOP API 503 on {path}: synthetic failure on {path}"
                            else:
                                expected[key] = full[key]
                        self.assertEqual(result, expected)
                        # The parts keep their order, whichever answered first.
                        self.assertEqual(list(json.loads(text)), list(expected))
                        self.assertCountEqual(fake.paths(), PATHS)


class OtherErrorTests(TodayCase):
    def test_another_error_fails_the_call_with_the_first_part_in_order_that_raised_it(self):
        # Sleep's network error arrives first and recovery's later. One after another, recovery's
        # came first, so it still does; the cycle part is read to the end.
        fake = Unreachable(DATA["full"], {RECOVERY_PATH, SLEEP_PATH}, delays=REVERSED)
        error = self.failing_call(self.server(fake), "get_today", {})
        self.assertIn(f"synthetic: could not reach {RECOVERY_PATH}", error)
        self.assertNotIn(SLEEP_PATH, error)
        self.assertEqual(fake.cancelled, [])

    def test_a_part_whoop_refuses_does_not_hide_a_later_network_error(self):
        # One after another: the cycle read, recovery's 503 kept as its error, then sleep's
        # network error failed the call. It still does.
        fake = Unreachable(DATA["full"], {SLEEP_PATH}, delays=IN_ORDER, fail={RECOVERY_PATH: 503})
        error = self.failing_call(self.server(fake), "get_today", {})
        self.assertIn(f"synthetic: could not reach {SLEEP_PATH}", error)
        self.assertNotIn(RECOVERY_PATH, error)

    def test_the_reads_still_running_are_cancelled_when_the_call_fails(self):
        fake = Unreachable(DATA["full"], {CYCLE_PATH}, delay=0.5, delays={CYCLE_PATH: 0.001})
        error = self.failing_call(self.server(fake), "get_today", {})
        self.assertIn(f"synthetic: could not reach {CYCLE_PATH}", error)
        self.assertCountEqual(fake.cancelled, [RECOVERY_PATH, SLEEP_PATH])
        self.assertEqual(fake.in_flight, 0)

    def test_cancelling_the_call_cancels_all_three_reads(self):
        fake = SlowWhoop(DATA["full"], delay=0.5)
        mcp = self.server(fake)

        async def run():
            call = asyncio.create_task(mcp.call_tool("get_today", {}))
            for _ in range(200):
                if fake.in_flight == 3:
                    break
                await asyncio.sleep(0.005)
            self.assertEqual(fake.in_flight, 3)
            call.cancel()  # e.g. the MCP client stops the tool call
            with self.assertRaises(asyncio.CancelledError):
                await call
            self.assertEqual(asyncio.all_tasks(), {asyncio.current_task()})

        with frozen_clock(), self.assertNoLogs("asyncio", level="WARNING"):
            asyncio.run(run())
            gc.collect()
        self.assertCountEqual(fake.cancelled, PATHS)
        self.assertEqual(fake.in_flight, 0)


class TokenRefreshTests(TodayCase):
    """WHOOP spends a refresh token on its first use, so the three reads share one refresh."""

    def test_an_expired_token_is_refreshed_once_for_all_three(self):
        expected = self.today(SlowWhoop(DATA["full"]))
        fake = SlowWhoop(DATA["full"], refresh_delay=0.05)
        self.assertEqual(self.today(fake, expires_in=-10), expected)
        self.assertEqual(fake.refreshes, ["rt-1"])
        self.assertEqual([token for _, _, token in fake.requests], ["at-2"] * 3)
        self.assertEqual(self.saved()["refresh_token"], "rt-2")

    def test_a_token_whoop_rejects_is_refreshed_once_and_each_read_retried(self):
        expected = self.today(SlowWhoop(DATA["full"]))
        fake = SlowWhoop(DATA["full"], delay=0.02, refresh_delay=0.02)
        fake.access = set()  # WHOOP stopped taking at-1 before its local expiry
        self.assertEqual(self.today(fake), expected)
        self.assertEqual(fake.refreshes, ["rt-1"])
        self.assertCountEqual(
            [(path, token) for path, _, token in fake.requests],
            [(path, token) for path in PATHS for token in ("at-1", "at-2")],
        )
        self.assertEqual(self.saved()["refresh_token"], "rt-2")

    def test_a_refused_refresh_is_each_parts_error_after_one_refresh(self):
        fake = SlowWhoop(DATA["full"])
        fake.refresh_token = "rt-other"  # WHOOP no longer accepts the stored refresh token
        _, result = self.today(fake, expires_in=-10)
        self.assertEqual(list(result), [f"{key}_error" for key, _ in PARTS])
        self.assertEqual(len(set(result.values())), 1)
        self.assertIn("Refresh failed: 400 invalid_grant", result["current_cycle_error"])
        self.assertEqual((fake.refreshes, fake.requests), (["rt-1"], []))


class TimingMeasurementTests(TodayCase):  # TEMPORARY: removed before review
    def timing_server(self, fake):
        import time
        from typing import Any

        from mcp.server.fastmcp import FastMCP

        from whoop_mcp.client import TokenStore, WhoopAuthError, WhoopClient
        from whoop_mcp.config import write_private_json
        from whoop_mcp.tools import CYCLE, RECOVERY, SLEEP, register_tools, window

        self.servers += 1
        token_file = self.tmp / f"timing-{self.servers}.json"
        write_private_json(token_file, {
            "access_token": "at-1", "refresh_token": "rt-1", "expires_at": int(time.time()) + 3600,
        })
        whoop = WhoopClient("id", "secret", TokenStore(token_file))
        whoop._http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
        mcp = FastMCP("timing")
        register_tools(mcp, whoop)

        @mcp.tool()
        async def get_today_in_turn() -> dict[str, Any]:
            # get_today's body before this change.
            start, end = window(2)
            out: dict[str, Any] = {}
            for key, path in (("current_cycle", CYCLE), ("latest_recovery", RECOVERY), ("last_sleep", SLEEP)):
                try:
                    data = await whoop.page(path, start, end, 5)
                    records = data.get("records", [])
                    out[key] = records[0] if records else None
                except WhoopAuthError as exc:
                    out[f"{key}_error"] = str(exc)
            return out

        return mcp

    def test_print_timing(self):
        import sys
        import time

        for latency in (0.1, 0.3):
            seconds, texts = {}, {}
            for tool in ("get_today_in_turn", "get_today"):
                fake = SlowWhoop(DATA["full"], delay=latency)
                mcp = self.timing_server(fake)
                began = time.perf_counter()
                texts[tool], _ = self.call(mcp, tool, {})
                seconds[tool] = time.perf_counter() - began
                self.assertEqual(len(fake.requests), 3)
            self.assertEqual(json.loads(texts["get_today"]), json.loads(texts["get_today_in_turn"]))
            print(
                f"TIMING get_today latency={latency}s requests=3: one after another "
                f"{seconds['get_today_in_turn']:.3f}s, at once {seconds['get_today']:.3f}s",
                file=sys.stderr,
            )


if __name__ == "__main__":
    unittest.main()
