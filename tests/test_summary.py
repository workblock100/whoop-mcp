import unittest
from datetime import date, datetime, timedelta, timezone

from whoop_mcp.summary import (
    build_strain_vs_next_night,
    build_trends,
    build_weekly_summary,
    high_strain_cutoff,
    iso_week_start,
    pair_strain_with_next_night,
    stats,
    summarize_recovery,
    summarize_sleep,
    week_starts,
)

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


# --- Strain versus next night ------------------------------------------------

DAY0 = datetime(2026, 1, 1, 4, 0, tzinfo=timezone.utc)


def iso(moment):
    return moment.strftime("%Y-%m-%dT%H:%M:%S.000Z")


def cycle_rec(day, strain, state="SCORED"):
    """Cycle `day` starts when that night's sleep starts, 04:00 UTC on Jan (1 + day)."""
    return {
        "id": 100 + day,
        "start": iso(DAY0 + timedelta(days=day)),
        "end": iso(DAY0 + timedelta(days=day + 1)),
        "score_state": state,
        "score": {"strain": strain, "kilojoule": 8000},
    }


def sleep_rec(day, hours, performance, nap=False, state="SCORED", with_cycle_id=True, offset_h=0):
    """The main sleep that opens cycle `day` (so it is the night after cycle day - 1)."""
    record = {
        "id": f"sleep-{day}" + ("-nap" if nap else ""),
        "start": iso(DAY0 + timedelta(days=day, hours=offset_h)),
        "end": iso(DAY0 + timedelta(days=day, hours=offset_h + hours)),
        "nap": nap,
        "score_state": state,
        "score": {
            "stage_summary": {
                "total_light_sleep_time_milli": hours * 0.5 * HOUR,
                "total_slow_wave_sleep_time_milli": hours * 0.25 * HOUR,
                "total_rem_sleep_time_milli": hours * 0.25 * HOUR,
            },
            "sleep_performance_percentage": performance,
        },
    }
    if with_cycle_id:
        record["cycle_id"] = 100 + day
    return record


def morning_rec(day, score, hrv, with_sleep_id=True, with_cycle_id=True, state="SCORED"):
    """The recovery for cycle `day`, scored from the sleep that opened it."""
    record = {
        "created_at": iso(DAY0 + timedelta(days=day, hours=8)),
        "score_state": state,
        "score": {"recovery_score": score, "hrv_rmssd_milli": hrv, "resting_heart_rate": 55},
    }
    if with_sleep_id:
        record["sleep_id"] = f"sleep-{day}"
    if with_cycle_id:
        record["cycle_id"] = 100 + day
    return record


def history(strains, hours_for, recovery_for):
    """Cycles with the given strains, each followed by a night and a morning.

    hours_for(strain) and recovery_for(strain) set the next night and next morning.
    One extra cycle at the end holds the last night, like the cycle in progress today.
    """
    cycles, sleeps, mornings = [], [], []
    for day, strain in enumerate(strains):
        cycles.append(cycle_rec(day, strain))
        sleeps.append(sleep_rec(day + 1, hours_for(strain), 80))
        mornings.append(morning_rec(day + 1, recovery_for(strain), 50))
    cycles.append(cycle_rec(len(strains), 5.0))
    return cycles, sleeps, mornings


class PairingTests(unittest.TestCase):
    def test_strain_pairs_with_following_night_and_morning(self):
        cycles = [cycle_rec(0, 15.0), cycle_rec(1, 8.0), cycle_rec(2, 10.0)]
        sleeps = [sleep_rec(0, 9, 99), sleep_rec(1, 6, 70), sleep_rec(2, 8, 90)]
        mornings = [morning_rec(0, 99, 99), morning_rec(1, 30, 40), morning_rec(2, 80, 70)]
        pairs = pair_strain_with_next_night(cycles, sleeps, mornings)
        # The newest cycle has no next night yet, so it is left out.
        self.assertEqual([p["cycle_id"] for p in pairs], [100, 101])
        first = pairs[0]
        self.assertEqual(first["strain"], 15.0)
        self.assertAlmostEqual(first["hours_asleep"], 6.0)
        self.assertEqual(first["sleep_performance_percentage"], 70)
        self.assertEqual((first["recovery_score"], first["hrv_rmssd_milli"]), (30, 40))
        self.assertEqual(pairs[1]["recovery_score"], 80)

    def test_input_order_does_not_matter(self):
        cycles = [cycle_rec(1, 8.0), cycle_rec(0, 15.0)]
        sleeps = [sleep_rec(1, 6, 70), sleep_rec(0, 9, 99)]
        pairs = pair_strain_with_next_night(cycles, sleeps, [])
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["strain"], 15.0)
        self.assertAlmostEqual(pairs[0]["hours_asleep"], 6.0)
        self.assertIsNone(pairs[0]["recovery_score"])

    def test_sleep_that_opens_the_cycle_is_not_its_next_night(self):
        # Opening sleep logged 30 minutes after the cycle starts: still not the next night.
        cycles = [cycle_rec(0, 12.0), cycle_rec(1, 9.0)]
        sleeps = [sleep_rec(0, 9, 99, offset_h=0.5), sleep_rec(1, 7, 75)]
        pairs = pair_strain_with_next_night(cycles, sleeps, [])
        self.assertEqual(pairs[0]["sleep_performance_percentage"], 75)

    def test_naps_and_unscored_records_are_skipped(self):
        nap = sleep_rec(0, 1, 10, nap=True, offset_h=9)
        cycles = [
            cycle_rec(0, 15.0),
            cycle_rec(1, 11.0, state="PENDING_SCORE"),
            cycle_rec(2, 9.0),
        ]
        sleeps = [nap, sleep_rec(1, 7, 85), sleep_rec(2, 6, 60, state="UNSCORABLE")]
        mornings = [morning_rec(1, 70, 60), morning_rec(3, 20, 30, state="PENDING_SCORE")]
        pairs = pair_strain_with_next_night(cycles, sleeps, mornings)
        # Cycle 101 is unscored, so only cycle 100 pairs; the nap is ignored.
        self.assertEqual([p["cycle_id"] for p in pairs], [100])
        self.assertEqual(pairs[0]["sleep_performance_percentage"], 85)
        self.assertEqual(pairs[0]["recovery_score"], 70)

    def test_unscored_night_still_pairs_with_morning_by_cycle(self):
        cycles = [cycle_rec(0, 15.0), cycle_rec(1, 8.0)]
        sleeps = [sleep_rec(1, 7, 85, state="PENDING_SCORE")]
        pairs = pair_strain_with_next_night(cycles, sleeps, [morning_rec(1, 45, 52)])
        self.assertEqual(len(pairs), 1)
        self.assertIsNone(pairs[0]["hours_asleep"])
        self.assertEqual(pairs[0]["recovery_score"], 45)

    def test_records_without_ids_match_by_time_and_next_cycle(self):
        cycles = [cycle_rec(0, 15.0), cycle_rec(1, 8.0)]
        sleeps = [sleep_rec(1, 7, 85, with_cycle_id=False)]
        mornings = [morning_rec(1, 66, 58, with_sleep_id=False)]
        pairs = pair_strain_with_next_night(cycles, sleeps, mornings)
        self.assertEqual(pairs[0]["sleep_performance_percentage"], 85)
        self.assertEqual(pairs[0]["recovery_score"], 66)

    def test_morning_matches_by_sleep_id_without_cycle_id(self):
        cycles = [cycle_rec(0, 15.0)]  # the next cycle was not returned
        sleeps = [sleep_rec(1, 7, 85)]
        mornings = [morning_rec(1, 61, 57, with_cycle_id=False)]
        pairs = pair_strain_with_next_night(cycles, sleeps, mornings)
        self.assertEqual(pairs[0]["recovery_score"], 61)

    def test_sleep_more_than_36_hours_later_is_not_paired(self):
        cycles = [cycle_rec(0, 15.0)]
        pairs = pair_strain_with_next_night(cycles, [sleep_rec(2, 7, 85)], [])
        self.assertEqual(pairs, [])


class StrainSplitTests(unittest.TestCase):
    def test_top_third_cutoff(self):
        strains = [5, 6, 7, 8, 9, 10, 11, 12, 15, 16, 17, 18]
        self.assertEqual(high_strain_cutoff(strains), (15, "top_third"))
        self.assertEqual(high_strain_cutoff([4, 9, 16, 20, 10]), (14.0, "fixed"))

    def test_groups_and_difference(self):
        strains = [5, 6, 7, 8, 9, 10, 11, 12, 15, 16, 17, 18]
        cycles, sleeps, mornings = history(
            strains,
            hours_for=lambda s: 6 if s >= 15 else 8,
            recovery_for=lambda s: 40 if s >= 15 else 70,
        )
        out = build_strain_vs_next_night(60, cycles, sleeps, mornings)
        self.assertIsNone(out["message"])
        self.assertEqual(out["paired_days"], 12)
        self.assertEqual(out["high_strain_cutoff"], 15)
        self.assertIn("top third", out["split_rule"])
        high, lower = out["high_strain"], out["lower_strain"]
        self.assertEqual((high["days"], lower["days"]), (4, 8))
        self.assertEqual(high["avg_strain"], 16.5)
        self.assertEqual(lower["avg_strain"], 8.5)
        self.assertEqual(high["next_night_hours_asleep"], 6.0)
        self.assertEqual(lower["next_night_hours_asleep"], 8.0)
        self.assertEqual(high["next_morning_recovery_score"], 40)
        self.assertEqual(high["next_morning_hrv_rmssd_milli"], 50)
        self.assertEqual(high["next_night_sleep_performance_percentage"], 80)
        diff = out["difference_high_minus_lower"]
        self.assertEqual(diff["avg_strain"], 8.0)
        self.assertEqual(diff["next_night_hours_asleep"], -2.0)
        self.assertEqual(diff["next_morning_recovery_score"], -30)
        self.assertEqual(diff["next_morning_hrv_rmssd_milli"], 0)
        self.assertIn("not medical advice", out["how_to_read"])
        self.assertIn("correlation", out["how_to_read"])

    def test_small_sample_gives_message_instead_of_numbers(self):
        cycles, sleeps, mornings = history([16, 15, 8, 9, 10], lambda s: 7, lambda s: 60)
        out = build_strain_vs_next_night(60, cycles, sleeps, mornings)
        self.assertEqual(out["paired_days"], 5)
        self.assertIn("14", out["split_rule"])
        self.assertEqual(out["high_strain"], {"days": 2})
        self.assertEqual(out["lower_strain"], {"days": 3})
        self.assertIsNone(out["difference_high_minus_lower"])
        self.assertIn("at least 4", out["message"])

    def test_top_third_with_too_few_high_days_gives_message(self):
        cycles, sleeps, mornings = history([5, 6, 7, 8, 9, 10, 11, 12], lambda s: 7, lambda s: 60)
        out = build_strain_vs_next_night(60, cycles, sleeps, mornings)
        self.assertEqual((out["high_strain"]["days"], out["lower_strain"]["days"]), (3, 5))
        self.assertIsNotNone(out["message"])
        self.assertNotIn("avg_strain", out["high_strain"])

    def test_no_data(self):
        out = build_strain_vs_next_night(60, [], [], [])
        self.assertEqual(out["paired_days"], 0)
        self.assertIsNotNone(out["message"])


# --- Weekly summary ----------------------------------------------------------


def stamp(day, hour=6):
    return f"{day.isoformat()}T{hour:02d}:00:00.000Z"


class WeeklyTests(unittest.TestCase):
    def test_week_starts_cross_the_year_boundary(self):
        self.assertEqual(iso_week_start(date(2026, 1, 1)), date(2025, 12, 29))
        self.assertEqual(
            week_starts(3, date(2026, 1, 7)),
            [date(2025, 12, 22), date(2025, 12, 29), date(2026, 1, 5)],
        )
        self.assertEqual(week_starts(1, date(2026, 1, 5)), [date(2026, 1, 5)])

    def test_rows_group_by_iso_week_across_new_year(self):
        sun_w52, mon_w01, thu_w01 = date(2025, 12, 28), date(2025, 12, 29), date(2026, 1, 1)
        sun_w01, mon_w02 = date(2026, 1, 4), date(2026, 1, 5)
        recovery = [
            {"created_at": stamp(d, 12), "score_state": "SCORED",
             "score": {"recovery_score": s, "hrv_rmssd_milli": h, "resting_heart_rate": r}}
            for d, s, h, r in [
                (sun_w52, 30, 40, 60),
                (mon_w01, 50, 50, 56),
                (sun_w01, 70, 60, 54),
                (mon_w02, 90, 70, 50),
            ]
        ] + [{"created_at": stamp(thu_w01, 12), "score_state": "PENDING_SCORE"}]
        sleep = [
            {"start": stamp(mon_w01, 3), "nap": False, "score_state": "SCORED", "score": {
                "stage_summary": {
                    "total_light_sleep_time_milli": 4 * HOUR,
                    "total_slow_wave_sleep_time_milli": 1.5 * HOUR,
                    "total_rem_sleep_time_milli": 1.5 * HOUR,
                },
                "sleep_performance_percentage": 88,
            }},
            {"start": stamp(thu_w01, 14), "nap": True, "score_state": "SCORED", "score": {
                "stage_summary": {
                    "total_light_sleep_time_milli": HOUR,
                    "total_slow_wave_sleep_time_milli": 0,
                    "total_rem_sleep_time_milli": 0,
                },
                "sleep_performance_percentage": 5,
            }},
        ]
        cycles = [
            {"start": stamp(mon_w01, 3), "score_state": "SCORED", "score": {"strain": 10.0}},
            {"start": stamp(thu_w01, 3), "score_state": "SCORED", "score": {"strain": 15.0}},
            {"start": stamp(sun_w01, 3), "score_state": "PENDING_SCORE"},
        ]
        workouts = [
            {"start": stamp(thu_w01, 18), "score_state": "SCORED", "score": {"strain": 9.0}},
            {"start": stamp(sun_w01, 18), "score_state": "SCORED", "score": {"strain": 7.0}},
            {"start": stamp(mon_w02, 18), "score_state": "UNSCORABLE"},
        ]
        out = build_weekly_summary(recovery, sleep, cycles, workouts)
        rows = out["rows"]
        self.assertEqual(out["weeks"], 3)
        self.assertEqual(
            [(r["week_start"], r["iso_week"]) for r in rows],
            [("2025-12-22", "2025-W52"), ("2025-12-29", "2026-W01"), ("2026-01-05", "2026-W02")],
        )
        w01 = rows[1]
        self.assertEqual(w01["avg_recovery_score"], 60)
        self.assertEqual(w01["avg_hrv_rmssd_milli"], 55)
        self.assertEqual(w01["avg_resting_heart_rate"], 55)
        self.assertEqual(w01["avg_hours_asleep"], 7.0)  # the nap is left out
        self.assertEqual(w01["avg_sleep_performance_percentage"], 88)
        self.assertEqual(w01["avg_day_strain"], 12.5)
        self.assertEqual(w01["total_day_strain"], 25.0)
        self.assertEqual(w01["workout_count"], 2)
        # Mon (recovery, sleep, cycle), Thu (cycle) and Sun (recovery).
        self.assertEqual(w01["days_with_data"], 3)
        self.assertEqual(rows[0]["avg_recovery_score"], 30)
        self.assertIsNone(rows[0]["avg_day_strain"])
        self.assertEqual(rows[2]["workout_count"], 0)  # the unscored workout is left out

    def test_requested_weeks_include_empty_ones_and_drop_the_rest(self):
        recovery = [{"created_at": stamp(date(2026, 1, 7)), "score_state": "SCORED",
                     "score": {"recovery_score": 80}}]
        old = [{"start": stamp(date(2025, 6, 2)), "score_state": "SCORED",
                "score": {"strain": 20.0}}]
        out = build_weekly_summary(recovery, [], old, [], starts=week_starts(2, date(2026, 1, 7)))
        empty, current = out["rows"]
        self.assertEqual(empty["week_start"], "2025-12-29")
        self.assertEqual(empty["days_with_data"], 0)
        self.assertIsNone(empty["avg_recovery_score"])
        self.assertIsNone(empty["total_day_strain"])
        self.assertEqual(empty["workout_count"], 0)
        self.assertEqual(current["avg_recovery_score"], 80)
        self.assertIsNone(current["total_day_strain"])


if __name__ == "__main__":
    unittest.main()
