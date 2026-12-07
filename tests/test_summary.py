import unittest

from whoop_mcp.summary import build_trends, stats, summarize_recovery, summarize_sleep

HOUR = 3_600_000


def recovery(day, score, hrv, rhr, state="SCORED"):
    return {
        "created_at": f"2026-01-{day:02d}T10:00:00.000Z",
        "score_state": state,
        "score": {"recovery_score": score, "hrv_rmssd_milli": hrv, "resting_heart_rate": rhr},
    }


def night(day, light, deep, rem, performance, nap=False):
    return {
        "start": f"2026-01-{day:02d}T03:00:00.000Z",
        "nap": nap,
        "score_state": "SCORED",
        "score": {
            "stage_summary": {
                "total_light_sleep_time_milli": light * HOUR,
                "total_slow_wave_sleep_time_milli": deep * HOUR,
                "total_rem_sleep_time_milli": rem * HOUR,
            },
            "sleep_performance_percentage": performance,
        },
    }


class StatsTests(unittest.TestCase):
    def test_empty_series(self):
        self.assertIsNone(stats([]))
        self.assertIsNone(stats([None, None]))

    def test_change_compares_newer_half_to_older_half(self):
        out = stats([40, 50, 60, 70])
        self.assertEqual(out["avg"], 55)
        self.assertEqual(out["change"], 20)

    def test_short_series_has_no_direction(self):
        self.assertIsNone(stats([50, 60])["change"])


class RecoveryTests(unittest.TestCase):
    def test_sorts_oldest_first_and_skips_unscored(self):
        records = [
            recovery(4, 90, 80, 50),
            recovery(3, 70, 70, 52),
            recovery(5, 0, 0, 0, state="PENDING_SCORE"),
            recovery(2, 50, 60, 55),
            recovery(1, 20, 40, 58),
        ]
        out = summarize_recovery(records)
        self.assertEqual(out["recovery_score"]["days_with_data"], 4)
        self.assertGreater(out["recovery_score"]["change"], 0)
        self.assertLess(out["resting_heart_rate"]["change"], 0)
        self.assertEqual((out["green_days"], out["yellow_days"], out["red_days"]), (2, 1, 1))


class SleepTests(unittest.TestCase):
    def test_naps_excluded_and_hours_from_stages(self):
        out = summarize_sleep([night(1, 4, 1.5, 1.5, 80), night(1, 0.5, 0, 0, 10, nap=True)])
        self.assertEqual(out["hours_asleep"]["avg"], 7.0)
        self.assertEqual(out["sleep_performance_percentage"]["avg"], 80)

    def test_missing_stage_data_is_ignored(self):
        broken = {"start": "x", "score_state": "SCORED", "score": {"stage_summary": {}}}
        self.assertIsNone(summarize_sleep([broken])["hours_asleep"])


class TrendsTests(unittest.TestCase):
    def test_shape(self):
        out = build_trends(30, [], [], [], [{"score_state": "SCORED", "sport_name": "running",
                                             "start": "a", "score": {"strain": 10.0}}])
        self.assertEqual(out["window_days"], 30)
        self.assertEqual(out["workouts"]["count"], 1)
        self.assertEqual(out["workouts"]["by_sport"], {"running": 1})
        self.assertIsNone(out["recovery"]["recovery_score"])


if __name__ == "__main__":
    unittest.main()
