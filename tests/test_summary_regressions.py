"""Regression tests for bugs the property tests in tests_property/ found in summary.py."""
import unittest

from whoop_mcp.summary import summarize_recovery


def morning(score, state="SCORED"):
    return {
        "cycle_id": 1,
        "sleep_id": "00000000-0000-0000-0000-000000000001",
        "created_at": "2026-01-05T10:00:00.000Z",
        "score_state": state,
        "score": {"recovery_score": score, "hrv_rmssd_milli": 40.0, "resting_heart_rate": 60},
    }


class ZeroRecoveryTests(unittest.TestCase):
    """A 0% recovery used to fall out of all three colours, because 0 or -1 is -1."""

    def test_zero_percent_recovery_is_a_red_day(self):
        out = summarize_recovery([morning(0)])
        self.assertEqual((out["green_days"], out["yellow_days"], out["red_days"]), (0, 0, 1))
        self.assertEqual(out["recovery_score"]["days_with_data"], 1)

    def test_zero_as_a_float_is_a_red_day_too(self):
        self.assertEqual(summarize_recovery([morning(0.0)])["red_days"], 1)

    def test_every_scored_morning_gets_one_colour(self):
        out = summarize_recovery([morning(s) for s in (0, 33, 34, 66, 67, 100)])
        self.assertEqual((out["green_days"], out["yellow_days"], out["red_days"]), (2, 2, 2))

    def test_missing_score_still_gets_no_colour(self):
        out = summarize_recovery([morning(None), morning(0, state="PENDING_SCORE")])
        self.assertEqual((out["green_days"], out["yellow_days"], out["red_days"]), (0, 0, 0))


if __name__ == "__main__":
    unittest.main()
