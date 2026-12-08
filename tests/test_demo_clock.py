"""WHOOP_MCP_DEMO_NOW: a fixed clock for the demo server, so its output is the same every run.

Without the variable the demo server follows the real clock (tests/test_demo.py covers that).
No test here touches the network: demo mode has no HTTP client.
"""
import asyncio
import os
import subprocess
import sys
import tempfile
import unittest
from datetime import date, datetime, timezone
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

from whoop_mcp import tools
from whoop_mcp.demo import (
    DEMO_NOW_ENV,
    build_demo_server,
    cycle_id,
    demo_now,
    pinned_tool_clock,
)

ROOT = Path(__file__).resolve().parents[1]
# A Wednesday. The real clock is far enough from it that the demo's 120 days of data around
# this date would fall outside any tool window that ended at the real time.
NOW = datetime(2026, 3, 18, 15, 30, tzinfo=timezone.utc)
MONDAYS = ["2026-02-23", "2026-03-02", "2026-03-09", "2026-03-16"]


def pinned_call(name, args):
    """A tool's structured result from an in-process demo server pinned to NOW."""
    with pinned_tool_clock(NOW):
        return asyncio.run(build_demo_server(NOW).call_tool(name, args))[1]


def server_env(home, value):
    env = dict(os.environ, WHOOP_MCP_HOME=home, PYTHONPATH=str(ROOT))
    env[DEMO_NOW_ENV] = value
    for key in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET"):
        env.pop(key, None)
    # Any network attempt would fail: proxies point at a closed local port.
    for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
        env[key] = "http://127.0.0.1:9"
    return env


class DemoNowTests(unittest.TestCase):
    def test_unset_or_blank_means_the_real_clock(self):
        self.assertIsNone(demo_now({}))
        self.assertIsNone(demo_now({DEMO_NOW_ENV: "  "}))
        with patch.dict(os.environ):
            os.environ.pop(DEMO_NOW_ENV, None)
            self.assertIsNone(demo_now())

    def test_reads_iso_date_times_as_utc(self):
        for value in ("2026-03-18T15:30:00Z", "2026-03-18T15:30:00+00:00",
                      "2026-03-18T10:30:00-05:00", "2026-03-18T15:30:00", " 2026-03-18T15:30Z "):
            moment = demo_now({DEMO_NOW_ENV: value})
            self.assertEqual(moment, NOW, value)
            self.assertIs(moment.tzinfo, timezone.utc, value)

    def test_reads_the_process_environment_by_default(self):
        with patch.dict(os.environ, {DEMO_NOW_ENV: "2026-03-18T15:30:00Z"}):
            self.assertEqual(demo_now(), NOW)

    def test_rejects_anything_else(self):
        for value in ("yesterday", "18/03/2026", "2026-13-01T00:00:00Z"):
            with self.assertRaisesRegex(ValueError, DEMO_NOW_ENV):
                demo_now({DEMO_NOW_ENV: value})


class PinnedToolClockTests(unittest.TestCase):
    def test_none_changes_nothing(self):
        with pinned_tool_clock(None):
            self.assertIs(tools.datetime, datetime)
        self.assertIs(tools.datetime, datetime)

    def test_windows_end_at_the_pinned_moment(self):
        with pinned_tool_clock(NOW):
            self.assertEqual(tools.window(7), ("2026-03-11T15:30:00.000Z",
                                               "2026-03-18T15:30:00.000Z"))
            self.assertEqual(tools.datetime.now(timezone.utc), NOW)
            self.assertEqual(tools.datetime.now(), NOW.astimezone().replace(tzinfo=None))

    def test_the_real_clock_comes_back_even_after_an_error(self):
        with self.assertRaises(RuntimeError), pinned_tool_clock(NOW):
            raise RuntimeError("boom")
        self.assertIs(tools.datetime, datetime)
        self.assertGreater(tools.datetime.now(timezone.utc), NOW)

    def test_the_demo_server_answers_for_the_pinned_day(self):
        weekly = pinned_call("get_weekly_summary", {"weeks": 4})
        self.assertEqual([row["week_start"] for row in weekly["rows"]], MONDAYS)
        for row in weekly["rows"]:
            self.assertIsNotNone(row["avg_recovery_score"], row)
        self.assertEqual(weekly, pinned_call("get_weekly_summary", {"weeks": 4}))

        today = pinned_call("get_today", {})
        self.assertIsNone(today["current_cycle"]["end"])
        # 10:30 on March 18 for the fictional person, who lives at UTC-5.
        self.assertEqual(today["current_cycle"]["id"], cycle_id(date(2026, 3, 18)))
        self.assertEqual(today, pinned_call("get_today", {}))


class PinnedStdioTests(unittest.TestCase):
    """`python -m whoop_mcp demo` with WHOOP_MCP_DEMO_NOW set, launched as an MCP client does."""

    def test_the_variable_pins_the_stdio_server(self):
        async def run():
            with tempfile.TemporaryDirectory() as home:
                params = StdioServerParameters(
                    command=sys.executable, args=["-m", "whoop_mcp", "demo"],
                    env=server_env(home, "2026-03-18T10:30:00-05:00"),
                )
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        weekly = await session.call_tool("get_weekly_summary", {"weeks": 4})
                        today = await session.call_tool("get_today", {})
                        return weekly, today

        weekly, today = asyncio.run(asyncio.wait_for(run(), 90))
        for result in (weekly, today):
            self.assertFalse(result.isError, result.content)
        self.assertEqual(weekly.structuredContent, pinned_call("get_weekly_summary", {"weeks": 4}))
        self.assertEqual(today.structuredContent, pinned_call("get_today", {}))
        self.assertEqual([row["week_start"] for row in weekly.structuredContent["rows"]], MONDAYS)

    def test_a_bad_value_stops_the_server_before_it_starts(self):
        with tempfile.TemporaryDirectory() as home:
            proc = subprocess.run(
                [sys.executable, "-m", "whoop_mcp", "demo"],
                env=server_env(home, "next tuesday"), stdin=subprocess.DEVNULL,
                capture_output=True, text=True, timeout=60,
            )
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(proc.stdout, "")
        self.assertIn(DEMO_NOW_ENV, proc.stderr)
        self.assertIn("next tuesday", proc.stderr)


if __name__ == "__main__":
    unittest.main()
