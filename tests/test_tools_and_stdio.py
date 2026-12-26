"""Tool behaviour with a mocked WHOOP API, and an end-to-end stdio launch."""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, time as dtime, timedelta, timezone
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from whoop_mcp.client import TokenStore, WhoopClient
from whoop_mcp.tools import register_tools

ROOT = Path(__file__).resolve().parents[1]
HOUR = 3_600_000
RECOVERY_PATH = "/developer/v2/recovery"
SLEEP_PATH = "/developer/v2/activity/sleep"
CYCLE_PATH = "/developer/v2/cycle"
WORKOUT_PATH = "/developer/v2/activity/workout"


def recovery(day, score):
    return {
        "created_at": f"2026-01-{day:02d}T10:00:00.000Z",
        "score_state": "SCORED",
        "score": {"recovery_score": score, "hrv_rmssd_milli": 50 + day, "resting_heart_rate": 60 - day},
    }


class FakeWhoop:
    """Serves two pages of recovery, so pagination is exercised.

    `data` maps a list path to records served as a single page instead.
    """

    def __init__(self, data=None):
        self.calls = []
        self.data = data or {}

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        token = request.url.params.get("nextToken")
        if path in self.data:
            return httpx.Response(200, json={"records": self.data[path], "next_token": None})
        if path == "/developer/v2/recovery":
            if token is None:
                return httpx.Response(200, json={"records": [recovery(4, 90), recovery(3, 80)], "next_token": "page-2"})
            if token == "page-2":
                return httpx.Response(200, json={"records": [recovery(2, 40), recovery(1, 30)], "next_token": None})
        if path in ("/developer/v2/activity/sleep", "/developer/v2/cycle", "/developer/v2/activity/workout"):
            return httpx.Response(200, json={"records": []})
        return httpx.Response(404, json={"error": path})


def make_server(tmp, data=None, *, handler=None):
    store = TokenStore(Path(tmp) / "tokens.json")
    asyncio.run(store.update(access_token="synthetic", refresh_token="r", expires_at=int(time.time()) + 3600))
    fake = handler if handler is not None else FakeWhoop(data)
    whoop = WhoopClient("id", "secret", store)
    whoop._http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    mcp = FastMCP("whoop-test")
    register_tools(mcp, whoop)
    return mcp, fake


def structured(result):
    # FastMCP.call_tool returns (content, structured) for tools with structured output.
    if isinstance(result, tuple):
        return result[1]
    return result


# Each summary tool's range argument, its lowest and highest allowed values, and the output
# field that reports the value used.
RANGES = (
    ("get_trends", "days", 1, 90, "window_days"),
    ("get_strain_vs_next_night", "days", 1, 90, "window_days"),
    ("get_workout_breakdown", "days", 1, 90, "window_days"),
    ("get_weekly_summary", "weeks", 1, 26, "weeks"),
    ("get_sleep_debt", "nights", 1, 90, "nights_requested"),
    ("get_sleep_timing", "nights", 5, 90, "nights_requested"),
    ("get_baseline_check", "baseline_days", 7, 90, "baseline_days"),
)


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.mcp, self.fake = make_server(self.tmp)

    def call(self, name, args):
        return structured(asyncio.run(self.mcp.call_tool(name, args)))

    def test_recovery_timeout_keeps_cycle_and_sleep_without_exposing_details(self):
        def serve(request):
            if request.url.path == RECOVERY_PATH:
                raise httpx.ReadTimeout("private transport detail", request=request)
            return httpx.Response(200, json={"records": [{"source": request.url.path}]})

        server, _ = make_server(self.tmp, handler=serve)
        content, result = asyncio.run(server.call_tool("get_today", {}))
        self.assertEqual(result["current_cycle"], {"source": CYCLE_PATH})
        self.assertEqual(result["last_sleep"], {"source": SLEEP_PATH})
        self.assertNotIn("latest_recovery", result)
        self.assertIn("ReadTimeout", result["latest_recovery_error"])
        self.assertNotIn("private transport detail", str(result))
        self.assertNotIn("private transport detail", content[0].text)

    def test_all_tools_are_read_only(self):
        tools = asyncio.run(self.mcp.list_tools())
        names = {t.name for t in tools}
        self.assertIn("get_trends", names)
        self.assertIn("get_strain_vs_next_night", names)
        self.assertIn("get_weekly_summary", names)
        self.assertIn("get_sleep_debt", names)
        self.assertIn("get_baseline_check", names)
        self.assertIn("get_sleep_timing", names)
        self.assertGreaterEqual(len(names), 17)
        for tool in tools:
            self.assertTrue(tool.annotations and tool.annotations.readOnlyHint, tool.name)

    def test_list_tool_passes_next_token(self):
        first = self.call("get_recent_recovery", {"days": 7, "limit": 2})
        self.assertEqual(first["next_token"], "page-2")
        second = self.call("get_recent_recovery", {"days": 7, "next_token": "page-2"})
        self.assertEqual(len(second["records"]), 2)
        self.assertEqual(self.fake.calls[-1].url.params.get("nextToken"), "page-2")

    def test_limit_is_capped_at_whoop_maximum(self):
        self.call("get_recent_recovery", {"days": 7, "limit": 500})
        self.assertEqual(self.fake.calls[-1].url.params.get("limit"), "25")

    def test_days_below_one_is_an_error_not_a_silent_clamp(self):
        for tool in ("get_recent_recovery", "get_recent_sleep", "get_recent_workouts", "get_recent_cycles"):
            for days in (0, -5):
                with self.subTest(tool=tool, days=days):
                    with self.assertRaises(Exception) as ctx:
                        asyncio.run(self.mcp.call_tool(tool, {"days": days}))
                    self.assertIn("at least 1", str(ctx.exception))
                    expected = f"{tool} takes days of at least 1; got {days}."
                    self.assertIn(expected, str(ctx.exception))
        self.assertEqual(self.fake.calls, [])

    def test_trends_refuses_more_than_90_days_and_accepts_90(self):
        with self.assertRaises(Exception) as ctx:
            asyncio.run(self.mcp.call_tool("get_trends", {"days": 365}))
        self.assertIn("90", str(ctx.exception))
        self.assertIn("365", str(ctx.exception))
        self.assertIn("next_token", str(ctx.exception))
        self.assertEqual(self.call("get_trends", {"days": 90})["window_days"], 90)

    def test_summary_tools_refuse_arguments_outside_their_range(self):
        descriptions = {t.name: t.description for t in asyncio.run(self.mcp.list_tools())}
        for tool, name, low, high, _ in RANGES:
            self.assertIn(f"{low} to {high}", descriptions[tool], tool)
            for value in (low - 1, low - 10, high + 1, high * 10):
                with self.subTest(tool=tool, value=value):
                    with self.assertRaises(Exception) as ctx:
                        asyncio.run(self.mcp.call_tool(tool, {name: value}))
                    expected = f"{tool} takes {name} from {low} to {high}; got {value}."
                    self.assertIn(expected, str(ctx.exception))
        self.assertEqual(self.fake.calls, [])

    def test_summary_tools_accept_both_ends_of_their_range(self):
        for tool, name, low, high, field in RANGES:
            for value in (low, high):
                with self.subTest(tool=tool, value=value):
                    self.assertEqual(self.call(tool, {name: value})[field], value)

    def test_trends_follow_every_page(self):
        out = self.call("get_trends", {"days": 30})
        rec = out["recovery"]["recovery_score"]
        self.assertEqual(rec["days_with_data"], 4)
        self.assertEqual(rec["avg"], 60)
        self.assertGreater(rec["change"], 0)
        self.assertEqual(out["workouts"]["count"], 0)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def sleep_score(hours, performance):
    return {
        "stage_summary": {
            "total_light_sleep_time_milli": hours * 0.5 * HOUR,
            "total_slow_wave_sleep_time_milli": hours * 0.25 * HOUR,
            "total_rem_sleep_time_milli": hours * 0.25 * HOUR,
        },
        "sleep_performance_percentage": performance,
    }


def strain_history(strains):
    """Cycles with these strains; nights and mornings after strain >= 15 are worse.

    Returned newest first, the way WHOOP serves them.
    """
    base = datetime(2026, 1, 1, 4, tzinfo=timezone.utc)
    cycles, sleeps, mornings = [], [], []
    for day in range(len(strains) + 1):
        start = base + timedelta(days=day)
        strain = strains[day] if day < len(strains) else 5.0
        cycles.append({"id": 100 + day, "start": iso(start), "score_state": "SCORED",
                       "score": {"strain": strain}})
        if day:
            hard = strains[day - 1] >= 15
            sleeps.append({"id": f"sleep-{day}", "cycle_id": 100 + day, "start": iso(start),
                           "nap": False, "score_state": "SCORED",
                           "score": sleep_score(6 if hard else 8, 70 if hard else 90)})
            mornings.append({"cycle_id": 100 + day, "sleep_id": f"sleep-{day}",
                             "created_at": iso(start + timedelta(hours=8)), "score_state": "SCORED",
                             "score": {"recovery_score": 40 if hard else 70,
                                       "hrv_rmssd_milli": 45 if hard else 60,
                                       "resting_heart_rate": 55}})
    return cycles[::-1], sleeps[::-1], mornings[::-1]


class SummaryToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())

    def run_tool(self, data, name, args):
        mcp, fake = make_server(self.tmp, data)
        return structured(asyncio.run(mcp.call_tool(name, args))), fake

    def test_strain_vs_next_night_compares_groups(self):
        cycles, sleeps, mornings = strain_history([5, 6, 7, 8, 9, 10, 11, 12, 15, 16, 17, 18])
        data = {CYCLE_PATH: cycles, SLEEP_PATH: sleeps, RECOVERY_PATH: mornings}
        out, fake = self.run_tool(data, "get_strain_vs_next_night", {"days": 90})
        self.assertEqual(out["window_days"], 90)
        self.assertIsNone(out["message"])
        self.assertEqual(out["paired_days"], 12)
        self.assertEqual((out["high_strain"]["days"], out["lower_strain"]["days"]), (4, 8))
        diff = out["difference_high_minus_lower"]
        self.assertEqual(diff["next_night_hours_asleep"], -2.0)
        self.assertEqual(diff["next_night_sleep_performance_percentage"], -20)
        self.assertEqual(diff["next_morning_recovery_score"], -30)
        self.assertEqual(diff["next_morning_hrv_rmssd_milli"], -15)
        self.assertEqual({c.url.path for c in fake.calls}, {CYCLE_PATH, SLEEP_PATH, RECOVERY_PATH})

    def test_strain_vs_next_night_without_data_returns_message(self):
        out, _ = self.run_tool({}, "get_strain_vs_next_night", {})
        self.assertEqual(out["window_days"], 60)
        self.assertEqual(out["paired_days"], 0)
        self.assertIsNotNone(out["message"])

    def test_weekly_summary_rows_and_window(self):
        today = datetime.now(timezone.utc).date()
        monday = today - timedelta(days=today.weekday())
        last_week = monday - timedelta(days=5)  # the Wednesday before
        at = lambda day, hour: iso(datetime.combine(day, dtime(hour), tzinfo=timezone.utc))
        data = {
            RECOVERY_PATH: [
                {"created_at": at(monday, 6), "score_state": "SCORED",
                 "score": {"recovery_score": 80, "hrv_rmssd_milli": 70, "resting_heart_rate": 50}},
                {"created_at": at(last_week, 6), "score_state": "SCORED",
                 "score": {"recovery_score": 40, "hrv_rmssd_milli": 50, "resting_heart_rate": 58}},
            ],
            SLEEP_PATH: [{"start": at(monday, 1), "nap": False, "score_state": "SCORED",
                          "score": sleep_score(7, 85)}],
            CYCLE_PATH: [{"start": at(monday, 1), "score_state": "SCORED", "score": {"strain": 12.0}},
                         {"start": at(last_week, 1), "score_state": "SCORED", "score": {"strain": 8.0}}],
            WORKOUT_PATH: [{"start": at(monday, 2), "score_state": "SCORED", "score": {"strain": 9.0}}],
        }
        out, fake = self.run_tool(data, "get_weekly_summary", {"weeks": 2})
        self.assertEqual(out["weeks"], 2)
        older, current = out["rows"]
        self.assertEqual(older["week_start"], (monday - timedelta(days=7)).isoformat())
        self.assertEqual(current["week_start"], monday.isoformat())
        self.assertEqual(older["avg_recovery_score"], 40)
        self.assertEqual(older["total_day_strain"], 8.0)
        self.assertEqual(older["workout_count"], 0)
        self.assertEqual(current["avg_recovery_score"], 80)
        self.assertEqual(current["avg_hours_asleep"], 7.0)
        self.assertEqual(current["workout_count"], 1)
        self.assertEqual(current["days_with_data"], 1)
        first_monday = (monday - timedelta(days=7)).isoformat()
        self.assertEqual(fake.calls[0].url.params.get("start"), f"{first_monday}T00:00:00.000Z")

    def test_weekly_summary_takes_1_to_26_weeks(self):
        out, _ = self.run_tool({}, "get_weekly_summary", {"weeks": 26})
        self.assertEqual(out["weeks"], 26)
        self.assertEqual(len(out["rows"]), 26)
        out, _ = self.run_tool({}, "get_weekly_summary", {"weeks": 1})
        self.assertEqual(len(out["rows"]), 1)


def days_back(request):
    """How many days before now the request's start parameter is."""
    start = datetime.fromisoformat(request.url.params["start"].replace("Z", "+00:00"))
    return round((datetime.now(timezone.utc) - start) / timedelta(days=1))


def need_night(day):
    """A main sleep ending Jan `day`: 7 hours asleep against an 8-hour need."""
    return {"id": f"s{day}", "start": f"2026-01-{day:02d}T04:00:00.000Z",
            "end": f"2026-01-{day:02d}T12:00:00.000Z", "timezone_offset": "-05:00",
            "nap": False, "score_state": "SCORED",
            "score": {**sleep_score(7, 88), "sleep_needed": {"baseline_milli": 8 * HOUR}}}


class AnalysisToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())

    def run_tool(self, data, name, args):
        mcp, fake = make_server(self.tmp, data)
        return structured(asyncio.run(mcp.call_tool(name, args))), fake

    def test_sleep_debt_reads_sleep_only_up_to_90_nights(self):
        nap = {**need_night(3), "id": "nap", "nap": True}
        data = {SLEEP_PATH: [need_night(3), nap, need_night(2), need_night(1)]}
        out, fake = self.run_tool(data, "get_sleep_debt", {"nights": 90})
        self.assertEqual(out["nights_requested"], 90)
        self.assertEqual(out["nights_with_data"], 3)
        self.assertEqual(out["summary"]["avg_hours_short"], 1.0)
        self.assertEqual(out["summary"]["total_hours_short"], 3.0)
        self.assertEqual(out["nights"][0]["hours_needed_whoop"], 8.0)
        self.assertEqual(out["nights"][0]["woke_on"], "2026-01-01")
        self.assertEqual({c.url.path for c in fake.calls}, {SLEEP_PATH})
        self.assertEqual(days_back(fake.calls[0]), 91)
        out, fake = self.run_tool({}, "get_sleep_debt", {})
        self.assertEqual(out["nights_requested"], 14)
        self.assertEqual(days_back(fake.calls[0]), 15)
        self.assertIsNotNone(out["message"])

    def test_baseline_check_reads_recovery_over_7_to_90_days(self):
        records = [
            {"created_at": f"2026-01-{d:02d}T11:00:00.000Z", "cycle_id": d,
             "score_state": "SCORED",
             "score": {"recovery_score": 60 + d % 3, "hrv_rmssd_milli": 50.0 + d % 2,
                       "resting_heart_rate": 55 + d % 2, "user_calibrating": False}}
            for d in range(1, 11)
        ]
        records.append({"created_at": "2026-01-11T11:00:00.000Z", "cycle_id": 11,
                        "score_state": "SCORED",
                        "score": {"recovery_score": 61, "hrv_rmssd_milli": 70.0,
                                  "resting_heart_rate": 55, "user_calibrating": False}})
        out, fake = self.run_tool({RECOVERY_PATH: records[::-1]}, "get_baseline_check",
                                  {"baseline_days": 7})
        self.assertEqual(out["baseline_days"], 7)
        self.assertEqual(out["latest"]["cycle_id"], 11)
        self.assertEqual(out["metrics"]["hrv_rmssd_milli"]["baseline_days_with_data"], 7)
        self.assertEqual(out["outside_usual_range"], ["hrv_rmssd_milli"])
        self.assertEqual(out["metrics"]["hrv_rmssd_milli"]["min_sd"], 2.0)
        self.assertIsNone(out["caveat"])
        self.assertEqual({c.url.path for c in fake.calls}, {RECOVERY_PATH})
        self.assertEqual(days_back(fake.calls[0]), 14)
        out, fake = self.run_tool({RECOVERY_PATH: []}, "get_baseline_check",
                                  {"baseline_days": 90})
        self.assertEqual(out["baseline_days"], 90)
        self.assertEqual(days_back(fake.calls[0]), 97)
        self.assertIn("No scored recovery", out["message"])

    def test_sleep_timing_reads_sleep_and_needs_five_nights(self):
        data = {SLEEP_PATH: [need_night(d) for d in range(5, 0, -1)]}
        out, fake = self.run_tool(data, "get_sleep_timing", {"nights": 5})
        self.assertEqual(out["nights_requested"], 5)
        self.assertIsNone(out["message"])
        self.assertEqual(out["sleep_start"]["avg"], "23:00")
        self.assertEqual(out["sleep_end"]["avg"], "07:00")
        self.assertEqual(out["sleep_start"]["spread_minutes"], 0)
        self.assertEqual({c.url.path for c in fake.calls}, {SLEEP_PATH})
        self.assertEqual(days_back(fake.calls[0]), 6)
        out, _ = self.run_tool({SLEEP_PATH: [need_night(1)]}, "get_sleep_timing", {})
        self.assertEqual(out["nights_requested"], 14)
        self.assertIn("at least 5", out["message"])


class StdioLaunchTests(unittest.TestCase):
    """Launch `python -m whoop_mcp` the way an MCP client does and list its tools."""

    def test_stdio_server_starts_and_lists_tools(self):
        async def run():
            with tempfile.TemporaryDirectory() as home:
                env = dict(os.environ, WHOOP_MCP_HOME=home, PYTHONPATH=str(ROOT))
                env.pop("WHOOP_CLIENT_ID", None)
                env.pop("WHOOP_CLIENT_SECRET", None)
                params = StdioServerParameters(command=sys.executable, args=["-m", "whoop_mcp"], env=env)
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = await session.list_tools()
                        names = {t.name for t in tools.tools}
                        result = await session.call_tool("get_profile", {})
                        return names, result

        names, result = asyncio.run(asyncio.wait_for(run(), 60))
        self.assertIn("get_today", names)
        self.assertTrue(result.isError)
        self.assertIn("whoop-mcp auth", result.content[0].text)


if __name__ == "__main__":
    unittest.main()
