"""get_sleep_stages: the pure function, the tool against a mocked WHOOP API, and demo mode."""
import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from test_tools_and_stdio import SLEEP_PATH, days_back, make_server, structured

from whoop_mcp.demo import DEMO_NOTICE, build_demo_server
from whoop_mcp.summary import build_sleep_stages

MINUTE = 60_000
DAY0 = datetime(2026, 1, 1, 4, 0, tzinfo=timezone.utc)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def night(day, light=240, deep=90, rem=120, awake=30, in_bed=None, nap=False,
          state="SCORED", cycles=4, disturbances=9, efficiency=93.75, hour=0):
    """A sleep starting `hour` hours after 04:00 UTC on day `day` after DAY0, stages in minutes.

    Time in bed defaults to the four stages added up.
    """
    start = DAY0 + timedelta(days=day, hours=hour)
    in_bed = light + deep + rem + awake if in_bed is None else in_bed
    record = {
        "id": f"sleep-{day}-{hour}",
        "start": iso(start),
        "end": iso(start + timedelta(minutes=in_bed)),
        "timezone_offset": "-05:00",
        "nap": nap,
        "score_state": state,
    }
    if state == "SCORED":
        record["score"] = {
            "stage_summary": {
                "total_in_bed_time_milli": in_bed * MINUTE,
                "total_awake_time_milli": awake * MINUTE,
                "total_no_data_time_milli": 0,
                "total_light_sleep_time_milli": light * MINUTE,
                "total_slow_wave_sleep_time_milli": deep * MINUTE,
                "total_rem_sleep_time_milli": rem * MINUTE,
                "sleep_cycle_count": cycles,
                "disturbance_count": disturbances,
            },
            "sleep_efficiency_percentage": efficiency,
        }
    return record


class SleepStageTests(unittest.TestCase):
    def test_minutes_and_shares_per_night_and_on_average(self):
        records = [
            night(1, light=240, deep=90, rem=120, awake=30, cycles=4, disturbances=9),
            night(2, light=200, deep=100, rem=60, awake=40, cycles=3, disturbances=12,
                  efficiency=90.0),
        ]
        out = build_sleep_stages(14, records[::-1])
        self.assertEqual(out["nights_requested"], 14)
        self.assertEqual(out["nights_with_data"], 2)
        self.assertEqual((out["unscored_skipped"], out["naps_left_out"]), (0, 0))
        self.assertIsNone(out["message"])
        self.assertEqual(
            out["nights"][0],
            {
                "sleep_id": "sleep-1-0",
                "woke_on": "2026-01-02",  # 12:00 UTC is 07:00 at -05:00
                "in_bed_minutes": 480.0,
                "light_minutes": 240.0,
                "deep_minutes": 90.0,
                "rem_minutes": 120.0,
                "awake_minutes": 30.0,
                "light_pct": 50.0,
                "deep_pct": 18.8,
                "rem_pct": 25.0,
                "awake_pct": 6.2,
                "sleep_cycles": 4,
                "disturbances": 9,
                "sleep_efficiency_percentage": 93.8,
            },
        )
        self.assertEqual(out["nights"][1]["sleep_id"], "sleep-2-0")
        self.assertEqual(out["nights"][1]["deep_pct"], 25.0)
        # Averages per night; shares are of all the nights' time in bed together (880 minutes).
        self.assertEqual(
            out["average"],
            {
                "in_bed_minutes": 440.0,
                "light_minutes": 220.0,
                "deep_minutes": 95.0,
                "rem_minutes": 90.0,
                "awake_minutes": 35.0,
                "light_pct": 50.0,
                "deep_pct": 21.6,
                "rem_pct": 20.5,
                "awake_pct": 8.0,
                "sleep_cycles": 3.5,
                "disturbances": 10.5,
                "sleep_efficiency_percentage": 91.9,
            },
        )

    def test_shares_are_of_whoops_time_in_bed(self):
        # WHOOP's time in bed can be more than the four stages added up.
        out = build_sleep_stages(1, [night(1, light=200, deep=100, rem=100, awake=0, in_bed=500)])
        row = out["nights"][0]
        self.assertEqual(row["in_bed_minutes"], 500.0)
        self.assertEqual(
            [row["light_pct"], row["deep_pct"], row["rem_pct"], row["awake_pct"]],
            [40.0, 20.0, 20.0, 0.0],
        )

    def test_newest_nights_only_oldest_first(self):
        records = [night(day) for day in range(10)]
        out = build_sleep_stages(3, records)
        self.assertEqual(
            [row["sleep_id"] for row in out["nights"]], ["sleep-7-0", "sleep-8-0", "sleep-9-0"]
        )
        self.assertEqual(out["nights_with_data"], 3)

    def test_naps_and_unscored_sleeps_are_left_out_and_counted(self):
        stale = night(3, state="UNSCORABLE")
        stale["score"] = night(3)["score"]  # a leftover score on an unscored record
        no_score = night(4)
        no_score["score"] = None
        records = [
            night(1),
            night(1, nap=True, light=20, deep=5, rem=0, awake=5, hour=10),
            night(2, state="PENDING_SCORE"),
            stale,
            no_score,
            night(4, nap=True, state="PENDING_SCORE", hour=10),
            night(5),
        ]
        out = build_sleep_stages(14, records)
        self.assertEqual([row["sleep_id"] for row in out["nights"]], ["sleep-1-0", "sleep-5-0"])
        self.assertEqual(out["unscored_skipped"], 3)
        self.assertEqual(out["naps_left_out"], 2)
        self.assertEqual(out["average"]["in_bed_minutes"], 480.0)

    def test_counts_cover_only_the_span_of_the_nights_shown(self):
        records = [
            night(1, nap=True, hour=10),
            night(2, state="UNSCORABLE"),
            night(3),
            night(3, nap=True, hour=10),
            night(4, state="PENDING_SCORE"),
            night(5),
        ]
        out = build_sleep_stages(2, records)
        self.assertEqual([row["sleep_id"] for row in out["nights"]], ["sleep-3-0", "sleep-5-0"])
        self.assertEqual((out["unscored_skipped"], out["naps_left_out"]), (1, 1))
        # With no night to show, every nap and unscored sleep given counts.
        unshown = [r for r in records if r["id"] not in ("sleep-3-0", "sleep-5-0")]
        out = build_sleep_stages(2, unshown)
        self.assertEqual(out["nights"], [])
        self.assertEqual((out["unscored_skipped"], out["naps_left_out"]), (2, 2))

    def test_a_night_without_every_stage_is_shown_but_not_averaged(self):
        partial = night(2)
        del partial["score"]["stage_summary"]["total_rem_sleep_time_milli"]
        no_bed = night(3)
        no_bed["score"]["stage_summary"]["total_in_bed_time_milli"] = 0
        no_summary = night(4)
        no_summary["score"] = {"sleep_efficiency_percentage": 90}
        out = build_sleep_stages(14, [night(1), partial, no_bed, no_summary])
        self.assertEqual(out["nights_with_data"], 1)
        self.assertEqual(len(out["nights"]), 4)
        self.assertEqual(out["average"]["in_bed_minutes"], 480.0)
        self.assertIsNone(out["nights"][1]["rem_minutes"])
        self.assertIsNone(out["nights"][1]["rem_pct"])
        self.assertEqual(out["nights"][1]["deep_pct"], 18.8)
        self.assertEqual(out["nights"][2]["in_bed_minutes"], 0.0)
        self.assertIsNone(out["nights"][2]["light_pct"])
        row = out["nights"][3]
        self.assertEqual(row["sleep_efficiency_percentage"], 90.0)
        self.assertEqual(
            [key for key, value in row.items() if value is not None],
            ["sleep_id", "woke_on", "sleep_efficiency_percentage"],
        )

    def test_missing_counts_and_efficiency_are_left_out_of_the_average(self):
        bare = night(2)
        del bare["score"]["stage_summary"]["sleep_cycle_count"]
        bare["score"]["stage_summary"]["disturbance_count"] = True  # not a number
        del bare["score"]["sleep_efficiency_percentage"]
        out = build_sleep_stages(14, [night(1, cycles=5, disturbances=10, efficiency=91.0), bare])
        self.assertEqual(out["nights_with_data"], 2)
        self.assertEqual(out["average"]["sleep_cycles"], 5.0)
        self.assertEqual(out["average"]["disturbances"], 10.0)
        self.assertEqual(out["average"]["sleep_efficiency_percentage"], 91.0)
        self.assertIsNone(out["nights"][1]["sleep_cycles"])
        self.assertIsNone(out["nights"][1]["disturbances"])

    def test_no_scored_night_gives_a_message(self):
        out = build_sleep_stages(7, [night(1, state="PENDING_SCORE"), night(1, nap=True, hour=9)])
        self.assertIsNone(out["average"])
        self.assertEqual(out["nights"], [])
        self.assertEqual((out["unscored_skipped"], out["naps_left_out"]), (1, 1))
        self.assertIn("Not enough data", out["message"])
        self.assertIsNotNone(build_sleep_stages(14, [])["message"])


class SleepStagesToolTests(unittest.TestCase):
    def run_tool(self, data, args):
        with tempfile.TemporaryDirectory() as tmp:
            mcp, fake = make_server(tmp, data)
            out = structured(asyncio.run(mcp.call_tool("get_sleep_stages", args)))
        return out, fake

    def test_reads_sleep_over_nights_plus_one_days(self):
        records = [night(2), night(2, nap=True, hour=10), night(1), night(0, state="UNSCORABLE")]
        out, fake = self.run_tool({SLEEP_PATH: records}, {"nights": 7})
        self.assertEqual({call.url.path for call in fake.calls}, {SLEEP_PATH})
        self.assertEqual(fake.calls[0].url.params["limit"], "25")
        self.assertEqual(days_back(fake.calls[0]), 8)
        self.assertEqual(out["nights_requested"], 7)
        self.assertEqual(out["nights_with_data"], 2)
        self.assertEqual(out["naps_left_out"], 1)
        self.assertEqual(out["unscored_skipped"], 0)  # older than the oldest night shown

    def test_the_default_is_14_nights_and_90_is_allowed(self):
        for args, nights in (({}, 14), ({"nights": 1}, 1), ({"nights": 90}, 90)):
            with self.subTest(args=args):
                out, fake = self.run_tool({}, args)
                self.assertEqual(out["nights_requested"], nights)
                self.assertEqual(days_back(fake.calls[0]), nights + 1)
                self.assertIsNotNone(out["message"])

    def test_nights_out_of_range_is_an_error_before_any_call(self):
        for nights in (0, -3, 91, 500):
            with self.subTest(nights=nights), tempfile.TemporaryDirectory() as tmp:
                mcp, fake = make_server(tmp, {})
                with self.assertRaises(Exception) as ctx:
                    asyncio.run(mcp.call_tool("get_sleep_stages", {"nights": nights}))
                self.assertIn("get_sleep_stages takes nights from 1 to 90", str(ctx.exception))
                self.assertIn(str(nights), str(ctx.exception))
                self.assertEqual(fake.calls, [])

    def test_reads_at_most_nights_times_three_plus_ten_records(self):
        naps = [night(day, nap=True, hour=10) for day in range(30, 10, -1)]
        out, _ = self.run_tool({SLEEP_PATH: [*naps, night(1)]}, {"nights": 1})
        # 13 records read (1 * 3 + 10): naps only, so the older night is not reached.
        self.assertEqual(out["naps_left_out"], 13)
        self.assertEqual(out["nights"], [])


class DemoSleepStagesTests(unittest.TestCase):
    def test_demo_server_shows_the_sample_nights(self):
        server = build_demo_server()
        content, out = asyncio.run(server.call_tool("get_sleep_stages", {"nights": 90}))
        self.assertEqual(content[-1].text, DEMO_NOTICE)
        self.assertIsNone(out["message"])
        self.assertGreaterEqual(out["nights_with_data"], 89)
        self.assertEqual(len(out["nights"]), out["nights_with_data"])
        # The sample data has an afternoon nap every 15 days and scores every night.
        self.assertGreaterEqual(out["naps_left_out"], 5)
        self.assertEqual(out["unscored_skipped"], 0)
        # Its time in bed is the four stages added up, so the shares come to 100.
        for row in [out["average"], *out["nights"]]:
            shares = row["light_pct"] + row["deep_pct"] + row["rem_pct"] + row["awake_pct"]
            self.assertAlmostEqual(shares, 100.0, delta=0.25)
            minutes = row["light_minutes"] + row["deep_minutes"] + row["rem_minutes"]
            self.assertAlmostEqual(
                minutes + row["awake_minutes"], row["in_bed_minutes"], delta=0.3
            )


if __name__ == "__main__":
    unittest.main()
