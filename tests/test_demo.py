"""Demo mode: the built-in sample-data client, the demo server, and a stdio launch.

No test here touches the network: demo mode has no HTTP client, and the in-process tests
also make any socket connection fail.
"""
import asyncio
import os
import socket
import sys
import tempfile
import time
import unittest
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from whoop_mcp import cli
from whoop_mcp.client import MAX_PAGE_SIZE, TokenStore, WhoopAuthError, WhoopClient
from whoop_mcp.demo import (
    CYCLE_PATH,
    DEMO_DAYS,
    DEMO_INSTRUCTIONS,
    DEMO_NAME,
    DEMO_NOTICE,
    RECOVERY_PATH,
    SLEEP_PATH,
    WORKOUT_PATH,
    DemoWhoopClient,
    build_demo_server,
)
from whoop_mcp.tools import register_tools

ROOT = Path(__file__).resolve().parents[1]
NOW = datetime(2026, 3, 18, 15, 30, tzinfo=timezone.utc)  # a fixed clock for the data tests
EVERYTHING = ("2000-01-01T00:00:00.000Z", "2100-01-01T00:00:00.000Z")

# Field names from the WHOOP API v2 reference at developer.whoop.com/api.
CYCLE_KEYS = {"id", "user_id", "created_at", "updated_at", "start", "end", "timezone_offset",
              "score_state", "score"}
CYCLE_SCORE_KEYS = {"strain", "kilojoule", "average_heart_rate", "max_heart_rate"}
SLEEP_KEYS = {"id", "cycle_id", "user_id", "created_at", "updated_at", "start", "end",
              "timezone_offset", "nap", "score_state", "score"}
SLEEP_SCORE_KEYS = {"stage_summary", "sleep_needed", "respiratory_rate",
                    "sleep_performance_percentage", "sleep_consistency_percentage",
                    "sleep_efficiency_percentage"}
STAGE_KEYS = {"total_in_bed_time_milli", "total_awake_time_milli", "total_no_data_time_milli",
              "total_light_sleep_time_milli", "total_slow_wave_sleep_time_milli",
              "total_rem_sleep_time_milli", "sleep_cycle_count", "disturbance_count"}
NEED_KEYS = {"baseline_milli", "need_from_sleep_debt_milli", "need_from_recent_strain_milli",
             "need_from_recent_nap_milli"}
RECOVERY_KEYS = {"cycle_id", "sleep_id", "user_id", "created_at", "updated_at", "score_state",
                 "score"}
RECOVERY_SCORE_KEYS = {"user_calibrating", "recovery_score", "resting_heart_rate",
                       "hrv_rmssd_milli", "spo2_percentage", "skin_temp_celsius"}
WORKOUT_KEYS = {"id", "user_id", "created_at", "updated_at", "start", "end", "timezone_offset",
                "sport_name", "score_state"}
WORKOUT_SCORE_REQUIRED = {"strain", "average_heart_rate", "max_heart_rate", "kilojoule",
                          "percent_recorded", "zone_durations"}
WORKOUT_SCORE_OPTIONAL = {"distance_meter", "altitude_gain_meter", "altitude_change_meter"}
ZONE_KEYS = {f"zone_{n}_milli" for n in ("zero", "one", "two", "three", "four", "five")}


def parse(stamp):
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def everything(client, path):
    return asyncio.run(client.collect(path, *EVERYTHING, max_records=100_000))


class DemoDataTests(unittest.TestCase):
    def setUp(self):
        self.client = DemoWhoopClient(now=NOW)

    def test_is_a_whoop_client_without_http(self):
        self.assertIsInstance(self.client, WhoopClient)
        self.assertFalse(hasattr(self.client, "_http"))
        self.assertFalse(hasattr(self.client, "store"))

    def test_covers_about_120_days_as_a_chain_of_cycles(self):
        cycles = everything(self.client, CYCLE_PATH)
        self.assertEqual(len(cycles), DEMO_DAYS)
        oldest = parse(cycles[-1]["start"])
        self.assertGreater(oldest, NOW - timedelta(days=DEMO_DAYS + 1))
        self.assertLess(oldest, NOW - timedelta(days=DEMO_DAYS - 2))
        # Newest first; each cycle ends where the next one starts; only the newest is open.
        self.assertIsNone(cycles[0]["end"])
        for newer, older in zip(cycles, cycles[1:], strict=False):
            self.assertEqual(older["end"], newer["start"])
            self.assertLess(older["id"], newer["id"])
        for path in (SLEEP_PATH, RECOVERY_PATH, WORKOUT_PATH):
            records = everything(self.client, path)
            self.assertTrue(records, path)
            for record in records:
                self.assertLessEqual(parse(record["created_at"]), NOW, path)

    def test_records_have_whoop_v2_fields(self):
        for cycle in everything(self.client, CYCLE_PATH):
            self.assertEqual(set(cycle), CYCLE_KEYS)
            self.assertEqual(set(cycle["score"]), CYCLE_SCORE_KEYS)
            self.assertIsInstance(cycle["id"], int)
            self.assertTrue(0 <= cycle["score"]["strain"] <= 21)

        sleeps = everything(self.client, SLEEP_PATH)
        for sleep in sleeps:
            self.assertEqual(set(sleep), SLEEP_KEYS)
            self.assertEqual(set(sleep["score"]), SLEEP_SCORE_KEYS)
            self.assertEqual(set(sleep["score"]["stage_summary"]), STAGE_KEYS)
            self.assertEqual(set(sleep["score"]["sleep_needed"]), NEED_KEYS)
            self.assertEqual(sleep["timezone_offset"], "-05:00")
            uuid.UUID(sleep["id"])
            stages = sleep["score"]["stage_summary"]
            parts = sum(stages[k] for k in STAGE_KEYS if k.endswith("_time_milli")
                        and k != "total_in_bed_time_milli")
            self.assertEqual(stages["total_in_bed_time_milli"], parts)
            span = parse(sleep["end"]) - parse(sleep["start"])
            self.assertLess(abs(span.total_seconds() * 1000 - parts), 2)

        main_sleeps = {s["id"]: s for s in sleeps if not s["nap"]}
        for recovery in everything(self.client, RECOVERY_PATH):
            self.assertEqual(set(recovery), RECOVERY_KEYS)
            self.assertEqual(set(recovery["score"]), RECOVERY_SCORE_KEYS)
            self.assertIn(recovery["sleep_id"], main_sleeps)
            self.assertEqual(main_sleeps[recovery["sleep_id"]]["cycle_id"], recovery["cycle_id"])
            self.assertTrue(0 <= recovery["score"]["recovery_score"] <= 100)

        for workout in everything(self.client, WORKOUT_PATH):
            uuid.UUID(workout["id"])
            if workout["score_state"] != "SCORED":
                self.assertEqual(set(workout), WORKOUT_KEYS)
                continue
            self.assertEqual(set(workout), WORKOUT_KEYS | {"score"})
            keys = set(workout["score"])
            self.assertLessEqual(WORKOUT_SCORE_REQUIRED, keys)
            self.assertLessEqual(keys, WORKOUT_SCORE_REQUIRED | WORKOUT_SCORE_OPTIONAL)
            self.assertEqual(set(workout["score"]["zone_durations"]), ZONE_KEYS)
            span = parse(workout["end"]) - parse(workout["start"])
            zones = sum(workout["score"]["zone_durations"].values())
            self.assertLess(abs(span.total_seconds() * 1000 - zones), 1000)

    def test_includes_naps_workouts_and_an_unscorable_record(self):
        sleeps = everything(self.client, SLEEP_PATH)
        naps = [s for s in sleeps if s["nap"]]
        self.assertTrue(3 <= len(naps) <= 15, len(naps))
        recovery_sleeps = {r["sleep_id"] for r in everything(self.client, RECOVERY_PATH)}
        self.assertFalse(recovery_sleeps & {n["id"] for n in naps})
        workouts = everything(self.client, WORKOUT_PATH)
        self.assertGreater(len(workouts), 60)
        sports = {w["sport_name"] for w in workouts}
        self.assertLessEqual({"running", "cycling", "weightlifting"}, sports)
        self.assertTrue(any(w["score_state"] == "UNSCORABLE" for w in workouts))

    def test_profile_and_body_measurements(self):
        profile = asyncio.run(self.client.request("/developer/v2/user/profile/basic"))
        self.assertEqual(set(profile), {"user_id", "email", "first_name", "last_name"})
        self.assertEqual(f"{profile['first_name']} {profile['last_name']}", DEMO_NAME)
        self.assertTrue(profile["email"].endswith("@example.com"))
        body = asyncio.run(self.client.request("/developer/v2/user/measurement/body"))
        self.assertEqual(set(body), {"height_meter", "weight_kilogram", "max_heart_rate"})

    def test_paging_follows_next_token_25_at_a_time(self):
        pages, token = [], None
        while True:
            page = asyncio.run(self.client.page(SLEEP_PATH, *EVERYTHING, 500, token))
            pages.append(page["records"])
            token = page["next_token"]
            if not token:
                break
            self.assertIsInstance(token, str)
        sizes = [len(p) for p in pages]
        self.assertGreater(len(pages), 4)
        self.assertTrue(all(size == MAX_PAGE_SIZE for size in sizes[:-1]), sizes)
        self.assertTrue(1 <= sizes[-1] <= MAX_PAGE_SIZE)
        records = [r for p in pages for r in p]
        self.assertEqual(len({r["id"] for r in records}), len(records))
        starts = [r["start"] for r in records]
        self.assertEqual(starts, sorted(starts, reverse=True))
        self.assertEqual(records, everything(self.client, SLEEP_PATH))
        first_30 = asyncio.run(self.client.collect(SLEEP_PATH, *EVERYTHING, 30))
        self.assertEqual(first_30, records[:30])

    def test_small_pages_and_the_default_page_size(self):
        first = asyncio.run(self.client.page(WORKOUT_PATH, *EVERYTHING, 5))
        second = asyncio.run(self.client.page(WORKOUT_PATH, *EVERYTHING, 5, first["next_token"]))
        both = [w["id"] for w in first["records"] + second["records"]]
        self.assertEqual(both, [w["id"] for w in everything(self.client, WORKOUT_PATH)[:10]])
        # With no limit WHOOP returns 10 records; more than 25 is an error.
        default = asyncio.run(self.client.request(CYCLE_PATH))
        self.assertEqual(len(default["records"]), 10)
        self.assertIsNotNone(default["next_token"])
        with self.assertRaisesRegex(WhoopAuthError, "400"):
            asyncio.run(self.client.request(CYCLE_PATH, {"limit": 26}))
        with self.assertRaisesRegex(WhoopAuthError, "400"):
            asyncio.run(self.client.request(CYCLE_PATH, {"nextToken": "not-a-token"}))

    def test_date_window_start_inclusive_end_exclusive(self):
        start, end = NOW - timedelta(days=10), NOW - timedelta(days=3)
        for path in (CYCLE_PATH, SLEEP_PATH, WORKOUT_PATH):
            every = everything(self.client, path)
            inside = asyncio.run(self.client.collect(path, iso(start), iso(end), 1000))
            expected = [
                r for r in every
                if parse(r["start"]) < end and (r["end"] is None or parse(r["end"]) >= start)
            ]
            self.assertEqual(inside, expected, path)
            self.assertTrue(inside, path)
            self.assertLess(len(inside), len(every), path)
        # A window that starts exactly at a cycle's start includes it; one that ends there doesn't.
        cycle = everything(self.client, CYCLE_PATH)[5]
        after = asyncio.run(self.client.collect(CYCLE_PATH, cycle["start"], iso(NOW), 1000))
        before = asyncio.run(self.client.collect(CYCLE_PATH, EVERYTHING[0], cycle["start"], 1000))
        self.assertEqual(after[-1]["id"], cycle["id"] - 1)  # the previous cycle ends at its start
        self.assertIn(cycle["id"], {c["id"] for c in after})
        self.assertNotIn(cycle["id"], {c["id"] for c in before})
        # Seven days of recovery: one a morning.
        week_start = iso(NOW - timedelta(days=7))
        week = asyncio.run(self.client.collect(RECOVERY_PATH, week_start, iso(NOW)))
        self.assertIn(len(week), (7, 8))

    def test_same_dates_give_the_same_numbers(self):
        again = DemoWhoopClient(now=NOW)
        later = DemoWhoopClient(now=NOW + timedelta(days=3))
        for path in (SLEEP_PATH, RECOVERY_PATH, WORKOUT_PATH, CYCLE_PATH):
            self.assertEqual(everything(again, path), everything(self.client, path), path)
        key = lambda r: r.get("id") or r["cycle_id"]
        for path in (SLEEP_PATH, RECOVERY_PATH, WORKOUT_PATH):
            now_view = {key(r): r for r in everything(self.client, path)}
            later_view = {key(r): r for r in everything(later, path)}
            shared = set(now_view) & set(later_view)
            self.assertGreater(len(shared), 50, path)
            for k in shared:
                self.assertEqual(now_view[k], later_view[k], path)

    def test_single_record_endpoints(self):
        cycle = everything(self.client, CYCLE_PATH)[3]
        sleep = everything(self.client, SLEEP_PATH)[0]
        workout = everything(self.client, WORKOUT_PATH)[0]
        get = lambda path: asyncio.run(self.client.request(path))
        self.assertEqual(get(f"{CYCLE_PATH}/{cycle['id']}"), cycle)
        self.assertEqual(get(f"{CYCLE_PATH}/{cycle['id']}/recovery")["cycle_id"], cycle["id"])
        main = get(f"{CYCLE_PATH}/{cycle['id']}/sleep")
        self.assertEqual((main["cycle_id"], main["nap"]), (cycle["id"], False))
        self.assertEqual(get(f"{SLEEP_PATH}/{sleep['id']}"), sleep)
        self.assertEqual(get(f"{WORKOUT_PATH}/{workout['id']}"), workout)
        for missing in (f"{CYCLE_PATH}/1", f"{SLEEP_PATH}/{uuid.uuid4()}", "/developer/v2/nope"):
            with self.assertRaisesRegex(WhoopAuthError, "404"):
                get(missing)

    def test_returned_records_are_copies(self):
        first = asyncio.run(self.client.page(SLEEP_PATH, *EVERYTHING, 1))["records"][0]
        first["score"]["stage_summary"]["total_in_bed_time_milli"] = -1
        again = asyncio.run(self.client.page(SLEEP_PATH, *EVERYTHING, 1))["records"][0]
        self.assertGreater(again["score"]["stage_summary"]["total_in_bed_time_milli"], 0)


def call(server, name, args):
    return asyncio.run(server.call_tool(name, args))


class DemoServerTests(unittest.TestCase):
    """The demo server on the real clock, with every non-loopback socket connection forbidden.

    Loopback stays allowed because asyncio's Windows event loop connects a socket pair to
    itself on 127.0.0.1 when it starts; that never leaves the machine.
    """

    def setUp(self):
        real_connect = socket.socket.connect

        def guard(sock, address, *args, **kwargs):
            host = address[0] if isinstance(address, tuple) else address
            if host in ("127.0.0.1", "::1"):
                return real_connect(sock, address, *args, **kwargs)
            raise OSError("network")

        # A plain function, not a mock, so Python binds it as a method and passes the socket.
        self.enterContext(patch.object(socket.socket, "connect", new=guard))
        self.enterContext(patch("httpx.AsyncClient", side_effect=AssertionError("HTTP client")))
        self.server = build_demo_server()

    def test_has_the_same_tools_as_serve(self):
        normal = FastMCP("whoop")
        with tempfile.TemporaryDirectory() as tmp, patch("httpx.AsyncClient"):
            register_tools(normal, WhoopClient("", "", TokenStore(Path(tmp) / "tokens.json")))
        expected = {t.name for t in asyncio.run(normal.list_tools())}
        self.assertEqual({t.name for t in asyncio.run(self.server.list_tools())}, expected)
        self.assertTrue(self.server.instructions.startswith("DEMO MODE"))
        self.assertIn(DEMO_NAME, self.server.instructions)

    def test_every_tool_answers_and_says_it_is_sample_data(self):
        def structured(name, args=None):
            content, data = call(self.server, name, args or {})
            self.assertEqual(content[-1].text, DEMO_NOTICE, name)
            self.assertIsInstance(data, dict, name)
            return data

        ids = {
            "cycle_id": structured("get_recent_cycles")["records"][1]["id"],
            "sleep_id": structured("get_recent_sleep")["records"][0]["id"],
            "workout_id": structured("get_recent_workouts")["records"][0]["id"],
        }
        for tool in asyncio.run(self.server.list_tools()):
            required = tool.inputSchema.get("required", [])
            args = {name: ids[name] for name in required}
            structured(tool.name, args)

        self.assertEqual(
            structured("get_profile"),
            {"user_id": 10_000_001, "email": "demo.user@example.com",
             "first_name": "Demo", "last_name": "User (sample data)"},
        )

    def test_summary_tools_have_full_windows(self):
        trends = call(self.server, "get_trends", {"days": 30})[1]
        self.assertGreaterEqual(trends["recovery"]["recovery_score"]["days_with_data"], 28)
        self.assertGreaterEqual(trends["sleep"]["hours_asleep"]["days_with_data"], 28)
        self.assertGreater(trends["workouts"]["count"], 10)
        self.assertTrue(4 < trends["sleep"]["hours_asleep"]["avg"] < 10)

        weekly = call(self.server, "get_weekly_summary", {"weeks": 8})[1]
        self.assertEqual(weekly["weeks"], 8)
        for row in weekly["rows"][:-1]:  # the newest row is the week in progress
            self.assertGreaterEqual(row["days_with_data"], 6, row)
            self.assertIsNotNone(row["avg_recovery_score"], row)
            self.assertGreater(row["workout_count"], 0, row)

        strain = call(self.server, "get_strain_vs_next_night", {"days": 60})[1]
        self.assertIsNone(strain["message"])
        self.assertGreaterEqual(strain["paired_days"], 55)

        today = call(self.server, "get_today", {})[1]
        self.assertIsNone(today["current_cycle"]["end"])
        self.assertIsNotNone(today["latest_recovery"])
        self.assertIsNotNone(today["last_sleep"])


class DemoCliTests(unittest.TestCase):
    def test_demo_subcommand_is_listed(self):
        parser = cli.build_parser()
        self.assertIn("demo", parser.format_help())
        self.assertIn("sample data", parser.format_help())
        self.assertEqual(parser.parse_args(["demo"]).command, "demo")
        self.assertIn("demo", cli.COMMANDS)


class DemoStdioLaunchTests(unittest.TestCase):
    """Launch `python -m whoop_mcp demo` the way an MCP client does, with no WHOOP setup."""

    def test_demo_server_answers_over_stdio(self):
        async def run():
            with tempfile.TemporaryDirectory() as home:
                env = dict(os.environ, WHOOP_MCP_HOME=home, PYTHONPATH=str(ROOT))
                for key in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET"):
                    env.pop(key, None)
                # Any network attempt would fail: proxies point at a closed local port.
                for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
                    env[key] = "http://127.0.0.1:9"
                params = StdioServerParameters(
                    command=sys.executable, args=["-m", "whoop_mcp", "demo"], env=env
                )
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        init = await session.initialize()
                        tools = await session.list_tools()
                        weekly = await session.call_tool("get_weekly_summary", {"weeks": 4})
                        trends = await session.call_tool("get_trends", {"days": 30})
                        profile = await session.call_tool("get_profile", {})
                        return init, {t.name for t in tools.tools}, weekly, trends, profile, home

        started = time.monotonic()
        init, names, weekly, trends, profile, home = asyncio.run(asyncio.wait_for(run(), 90))
        self.assertLess(time.monotonic() - started, 90)
        self.assertTrue(init.instructions.startswith("DEMO MODE"))
        self.assertLessEqual({"get_weekly_summary", "get_trends", "get_today"}, names)
        for result in (weekly, trends, profile):
            self.assertFalse(result.isError, result.content)
            self.assertEqual(result.content[-1].text, DEMO_NOTICE)
        self.assertEqual(len(weekly.structuredContent["rows"]), 4)
        self.assertIsNotNone(weekly.structuredContent["rows"][0]["avg_recovery_score"])
        recovery = trends.structuredContent["recovery"]["recovery_score"]
        self.assertGreater(recovery["days_with_data"], 20)
        self.assertEqual(profile.structuredContent["last_name"], "User (sample data)")
        self.assertIn(DEMO_NAME, DEMO_INSTRUCTIONS)


if __name__ == "__main__":
    unittest.main()
