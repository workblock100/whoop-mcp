"""get_workout_breakdown: the pure function, the tool against a mocked WHOOP API, and demo mode."""
import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from test_tools_and_stdio import WORKOUT_PATH, make_server, structured

from whoop_mcp.demo import DEMO_NOTICE, SPORTS, build_demo_server
from whoop_mcp.summary import build_workout_breakdown

MINUTE = 60_000
ZONES = ("zero", "one", "two", "three", "four", "five")
DAY0 = datetime(2026, 1, 1, 17, 0, tzinfo=timezone.utc)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def workout(day, sport="running", minutes=45, strain=10.0, kj=1500.0, zones=(0, 5, 10, 15, 10, 5),
            state="SCORED"):
    """A workout on day `day` after DAY0. zones are minutes in zone_zero to zone_five."""
    start = DAY0 + timedelta(days=day)
    record = {
        "id": f"workout-{day}-{sport}",
        "start": iso(start),
        "end": iso(start + timedelta(minutes=minutes)),
        "timezone_offset": "-05:00",
        "score_state": state,
    }
    if sport is not None:
        record["sport_name"] = sport
    if state == "SCORED":
        record["score"] = {
            "strain": strain,
            "kilojoule": kj,
            "zone_durations": {
                f"zone_{z}_milli": m * MINUTE for z, m in zip(ZONES, zones, strict=True)
            },
        }
    return record


def zone_minutes(*values):
    return {f"zone_{z}": float(v) for z, v in zip(ZONES, values, strict=True)}


class BreakdownTests(unittest.TestCase):
    def test_groups_by_sport_with_totals(self):
        records = [
            workout(1, "running", 30, 8.0, 1000.0, (0, 5, 10, 10, 5, 0)),
            workout(3, "running", 50, 12.0, 2000.0, (0, 10, 10, 20, 10, 0)),
            workout(2, "cycling", 90, 14.0, 3000.0, (5, 20, 30, 25, 10, 0)),
        ]
        out = build_workout_breakdown(30, records)
        self.assertEqual(out["window_days"], 30)
        self.assertEqual(out["unscored_skipped"], 0)
        self.assertIsNone(out["message"])
        self.assertEqual(list(out["by_sport"]), ["running", "cycling"])
        self.assertEqual(
            out["by_sport"]["running"],
            {
                "count": 2,
                "total_minutes": 80.0,
                "avg_minutes": 40.0,
                "total_strain": 20.0,
                "avg_strain": 10.0,
                "total_kilojoule": 3000.0,
                "zone_minutes": zone_minutes(0, 15, 20, 30, 15, 0),
            },
        )
        self.assertEqual(
            out["totals"],
            {
                "count": 3,
                "total_minutes": 170.0,
                "avg_minutes": 56.7,
                "total_strain": 34.0,
                "avg_strain": 11.3,
                "total_kilojoule": 6000.0,
                "zone_minutes": zone_minutes(5, 35, 50, 55, 25, 0),
            },
        )

    def test_sports_come_most_workouts_first_then_most_minutes_then_by_name(self):
        records = [
            workout(1, "yoga", 60),
            workout(2, "rowing", 60),
            workout(3, "cycling", 90),
            workout(4, "running", 20),
            workout(5, "running", 20),
        ]
        out = build_workout_breakdown(30, records)
        self.assertEqual(list(out["by_sport"]), ["running", "cycling", "rowing", "yoga"])

    def test_unscored_workouts_are_skipped_and_counted(self):
        stale = workout(4, "walking", state="UNSCORABLE")
        stale["score"] = {"strain": 20.0}  # a leftover score on an unscored record
        no_score = workout(5, "walking")
        no_score["score"] = None
        records = [
            workout(1, "running"),
            workout(2, "running", state="PENDING_SCORE"),
            workout(3, "walking", state="UNSCORABLE"),
            stale,
            no_score,
        ]
        out = build_workout_breakdown(14, records)
        self.assertEqual(out["unscored_skipped"], 4)
        self.assertEqual(out["totals"]["count"], 1)
        self.assertEqual(list(out["by_sport"]), ["running"])
        self.assertEqual(out["totals"]["total_strain"], 10.0)

    def test_missing_sport_name_counts_as_unknown(self):
        blank = workout(2, "running")
        blank["sport_name"] = ""
        out = build_workout_breakdown(30, [workout(1, None), blank, workout(3, "running")])
        self.assertEqual(out["by_sport"]["unknown"]["count"], 2)
        self.assertEqual(out["by_sport"]["running"]["count"], 1)

    def test_a_missing_value_is_left_out_of_that_total_only(self):
        no_end = workout(2, minutes=40)
        del no_end["end"]
        backwards = workout(3, minutes=40)
        backwards["end"] = iso(DAY0)
        no_strain = workout(4, minutes=40)
        del no_strain["score"]["strain"]
        del no_strain["score"]["kilojoule"]
        no_zones = workout(5, minutes=40)
        del no_zones["score"]["zone_durations"]
        one_zone = workout(6, minutes=40)
        one_zone["score"]["zone_durations"] = {"zone_two_milli": 30 * MINUTE}
        records = [workout(1, minutes=20), no_end, backwards, no_strain, no_zones, one_zone]

        totals = build_workout_breakdown(30, records)["totals"]
        self.assertEqual(totals["count"], 6)
        self.assertEqual(totals["total_minutes"], 140.0)  # 20 + 40 * 3: two have no duration
        self.assertEqual(totals["avg_minutes"], 35.0)
        self.assertEqual(totals["total_strain"], 50.0)  # five workouts with strain 10
        self.assertEqual(totals["avg_strain"], 10.0)
        self.assertEqual(totals["total_kilojoule"], 7500.0)
        # Four workouts have the default zones (0, 5, 10, 15, 10, 5); one has 30 minutes in two.
        self.assertEqual(totals["zone_minutes"], zone_minutes(0, 20, 70, 60, 40, 20))

    def test_a_sport_without_any_value_shows_null(self):
        bare = workout(1, "sauna")
        bare["score"] = {}
        del bare["end"]
        out = build_workout_breakdown(30, [bare])
        self.assertEqual(
            out["by_sport"]["sauna"],
            {
                "count": 1,
                "total_minutes": None,
                "avg_minutes": None,
                "total_strain": None,
                "avg_strain": None,
                "total_kilojoule": None,
                "zone_minutes": None,
            },
        )

    def test_no_scored_workouts_gives_message(self):
        out = build_workout_breakdown(7, [workout(1, state="PENDING_SCORE")])
        self.assertEqual(out["unscored_skipped"], 1)
        self.assertEqual(out["by_sport"], {})
        self.assertEqual(out["totals"]["count"], 0)
        self.assertIsNone(out["totals"]["total_minutes"])
        self.assertIn("No scored workouts in the last 7 days", out["message"])
        self.assertIsNotNone(build_workout_breakdown(30, [])["message"])


def parse(value):
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


class WorkoutBreakdownToolTests(unittest.TestCase):
    def run_tool(self, data, args):
        with tempfile.TemporaryDirectory() as tmp:
            mcp, fake = make_server(tmp, data)
            out = structured(asyncio.run(mcp.call_tool("get_workout_breakdown", args)))
        return out, fake

    def window(self, fake):
        params = fake.calls[0].url.params
        return parse(params["end"]) - parse(params["start"])

    def test_reads_workouts_over_the_window(self):
        records = [workout(1, "running"), workout(2, "cycling"), workout(3, state="UNSCORABLE")]
        out, fake = self.run_tool({WORKOUT_PATH: records}, {"days": 14})
        self.assertEqual({call.url.path for call in fake.calls}, {WORKOUT_PATH})
        self.assertEqual(fake.calls[0].url.params["limit"], "25")
        self.assertEqual(self.window(fake), timedelta(days=14))
        self.assertEqual(out["window_days"], 14)
        self.assertEqual(out["totals"]["count"], 2)
        self.assertEqual(out["unscored_skipped"], 1)
        self.assertEqual(set(out["by_sport"]), {"running", "cycling"})

    def test_days_take_1_to_90_and_the_default_is_30(self):
        for args, days in (({"days": 1}, 1), ({"days": 90}, 90), ({}, 30)):
            with self.subTest(args=args):
                out, fake = self.run_tool({}, args)
                self.assertEqual(out["window_days"], days)
                self.assertEqual(self.window(fake), timedelta(days=days))
                self.assertIsNotNone(out["message"])

    def test_days_outside_1_to_90_are_refused_before_any_call(self):
        for days in (0, -3, 91, 500):
            with self.subTest(days=days), tempfile.TemporaryDirectory() as tmp:
                mcp, fake = make_server(tmp, {})
                with self.assertRaises(Exception) as ctx:
                    asyncio.run(mcp.call_tool("get_workout_breakdown", {"days": days}))
                self.assertIn(
                    f"get_workout_breakdown takes days from 1 to 90; got {days}.",
                    str(ctx.exception),
                )
                self.assertEqual(fake.calls, [])

    def test_reads_at_most_days_times_three_plus_ten_records(self):
        records = [workout(day) for day in range(20)]
        out, _ = self.run_tool({WORKOUT_PATH: records}, {"days": 1})
        self.assertEqual(out["totals"]["count"], 13)


class DemoWorkoutBreakdownTests(unittest.TestCase):
    def test_demo_server_breaks_down_the_sample_workouts(self):
        server = build_demo_server()
        content, out = asyncio.run(server.call_tool("get_workout_breakdown", {"days": 90}))
        self.assertEqual(content[-1].text, DEMO_NOTICE)
        self.assertIsNone(out["message"])
        self.assertLessEqual(set(out["by_sport"]), set(SPORTS))
        self.assertGreater(out["totals"]["count"], 30)
        self.assertEqual(
            out["totals"]["count"], sum(group["count"] for group in out["by_sport"].values())
        )
        # The sample data has a walk WHOOP could not score every 41 days.
        self.assertGreaterEqual(out["unscored_skipped"], 1)
        # Its zone durations add up to each workout's duration.
        for sport, group in out["by_sport"].items():
            with self.subTest(sport=sport):
                zones = sum(group["zone_minutes"].values())
                self.assertAlmostEqual(zones, group["total_minutes"], delta=0.5)


if __name__ == "__main__":
    unittest.main()
