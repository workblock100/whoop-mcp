import unittest
from datetime import date, datetime, timedelta, timezone

from whoop_mcp.summary import (
    build_baseline_check,
    build_sleep_debt,
    build_sleep_timing,
    build_strain_vs_next_night,
    build_trends,
    build_weekly_summary,
    clock_spread,
    compare_with_baseline,
    high_strain_cutoff,
    iso_week_start,
    local_time,
    pair_strain_with_next_night,
    parse_offset,
    sleep_need_parts,
    sleep_need_rows,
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


# --- Sleep need versus sleep got ---------------------------------------------

# The scored sleep from WHOOP's sleep data model example (developer.whoop.com).
WHOOP_DOC_SLEEP = {
    "id": "ecfc6a15-4661-442f-a9a4-f160dd7afae8",
    "cycle_id": 93845,
    "start": "2022-04-24T02:25:44.774Z",
    "end": "2022-04-24T10:25:44.774Z",
    "timezone_offset": "-05:00",
    "nap": False,
    "score_state": "SCORED",
    "score": {
        "stage_summary": {
            "total_in_bed_time_milli": 30272735,
            "total_awake_time_milli": 1403507,
            "total_no_data_time_milli": 0,
            "total_light_sleep_time_milli": 14905851,
            "total_slow_wave_sleep_time_milli": 6630370,
            "total_rem_sleep_time_milli": 5879573,
            "sleep_cycle_count": 3,
            "disturbance_count": 12,
        },
        "sleep_needed": {
            "baseline_milli": 27395716,
            "need_from_sleep_debt_milli": 352230,
            "need_from_recent_strain_milli": 208595,
            "need_from_recent_nap_milli": -12312,
        },
        "respiratory_rate": 16.11328125,
        "sleep_performance_percentage": 98,
        "sleep_consistency_percentage": 90,
        "sleep_efficiency_percentage": 91.69533848,
    },
}


def need_sleep(day, asleep, baseline=8.0, debt=0.0, strain=0.0, nap_credit=0.0, nap=False,
               state="SCORED", offset="Z", end_hour=11):
    """A sleep that ends on Jan `day` at end_hour UTC, with its need given in hours."""
    return {
        "id": f"s{day}" + ("-nap" if nap else ""),
        "start": f"2026-01-{day:02d}T{end_hour - 8:02d}:00:00.000Z",
        "end": f"2026-01-{day:02d}T{end_hour:02d}:00:00.000Z",
        "timezone_offset": offset,
        "nap": nap,
        "score_state": state,
        "score": {
            "stage_summary": {
                "total_light_sleep_time_milli": asleep * 0.5 * HOUR,
                "total_slow_wave_sleep_time_milli": asleep * 0.25 * HOUR,
                "total_rem_sleep_time_milli": asleep * 0.25 * HOUR,
            },
            "sleep_needed": {
                "baseline_milli": baseline * HOUR,
                "need_from_sleep_debt_milli": debt * HOUR,
                "need_from_recent_strain_milli": strain * HOUR,
                "need_from_recent_nap_milli": -nap_credit * HOUR,
            },
            "sleep_performance_percentage": 90,
        },
    }


class SleepNeedTests(unittest.TestCase):
    def test_need_is_the_sum_of_its_parts(self):
        parts = sleep_need_parts(WHOOP_DOC_SLEEP["score"])
        self.assertAlmostEqual(parts["total"] * HOUR, 27944229)
        self.assertAlmostEqual(parts["from_recent_nap"] * HOUR, -12312)
        self.assertAlmostEqual(parts["without_debt"] * HOUR, 27395716 + 208595 - 12312)
        rows = sleep_need_rows([WHOOP_DOC_SLEEP], 7)
        row = rows[0]
        # WHOOP's own sleep performance for this sleep is 98%: asleep / WHOOP's full need.
        self.assertEqual(round(100 * row["hours_asleep"] / row["hours_needed_whoop"]), 98)
        self.assertAlmostEqual(row["hours_short_of_whoop_need"], (27944229 - 27415794) / HOUR)
        self.assertAlmostEqual(row["hours_short_without_debt"], (27591999 - 27415794) / HOUR)
        self.assertEqual(row["sleep_id"], WHOOP_DOC_SLEEP["id"])
        self.assertEqual(row["woke_on"], "2022-04-24")

    def test_missing_adjustments_count_as_zero_and_missing_baseline_is_unknown(self):
        only_baseline = {"sleep_needed": {"baseline_milli": 8 * HOUR}}
        self.assertEqual(sleep_need_parts(only_baseline)["total"], 8.0)
        self.assertIsNone(sleep_need_parts({"sleep_needed": {"need_from_sleep_debt_milli": HOUR}}))
        self.assertIsNone(sleep_need_parts({"sleep_needed": None}))
        self.assertIsNone(sleep_need_parts({}))

    def test_summary_over_nights(self):
        sleep = [
            need_sleep(3, 6.0, debt=0.5),  # needed 8.5, short 2.5
            need_sleep(1, 9.0),  # needed 8, 1 hour extra
            need_sleep(2, 7.0, strain=0.5, nap_credit=0.5),  # needed 8, short 1
        ]
        out = build_sleep_debt(14, sleep)
        self.assertIsNone(out["message"])
        self.assertEqual(out["nights_with_data"], 3)
        self.assertEqual([n["woke_on"] for n in out["nights"]],
                         ["2026-01-01", "2026-01-02", "2026-01-03"])
        self.assertEqual([n["hours_short_of_whoop_need"] for n in out["nights"]],
                         [-1.0, 1.0, 2.5])
        self.assertEqual([n["hours_short_without_debt"] for n in out["nights"]],
                         [-1.0, 1.0, 2.0])
        summary = out["summary"]
        self.assertEqual(summary["avg_hours_needed_without_debt"], 8.0)
        self.assertEqual(summary["avg_hours_asleep"], 7.33)
        self.assertEqual(summary["avg_hours_short"], 0.67)
        self.assertEqual(summary["total_hours_short"], 2.0)
        self.assertEqual(summary["nights_meeting_whoop_need"], 1)
        self.assertEqual(summary["sleep_debt_before_window_hours"], 0.0)
        latest = out["latest_need_breakdown_hours"]
        self.assertEqual(latest["woke_on"], "2026-01-03")
        self.assertEqual((latest["baseline"], latest["from_sleep_debt"], latest["total"]),
                         (8.0, 0.5, 8.5))
        self.assertNotIn("without_debt", latest)
        self.assertNotIn("need_parts", out["nights"][0])

    def test_total_counts_each_missed_hour_once(self):
        # Two nights of 7 hours asleep against an 8-hour baseline. WHOOP carries part of the
        # first night's missed hour into the second night's need as sleep debt, so adding up
        # "WHOOP's need minus asleep" would count it again: 1.0 + 1.5 = 2.5 hours.
        out = build_sleep_debt(14, [need_sleep(1, 7.0), need_sleep(2, 7.0, debt=0.5)])
        summary = out["summary"]
        self.assertEqual(summary["total_hours_short"], 2.0)
        self.assertEqual(summary["avg_hours_short"], 1.0)
        self.assertEqual(summary["avg_hours_needed_without_debt"], 8.0)
        second = out["nights"][1]
        self.assertEqual((second["hours_needed_whoop"], second["hours_short_of_whoop_need"]),
                         (8.5, 1.5))
        self.assertEqual(
            (second["hours_needed_without_debt"], second["hours_short_without_debt"]),
            (8.0, 1.0),
        )
        self.assertIn("do not add it up across nights", out["how_to_read"])

    def test_debt_from_before_the_window_is_reported_not_totalled(self):
        out = build_sleep_debt(14, [need_sleep(1, 8.0, debt=0.75), need_sleep(2, 7.5)])
        summary = out["summary"]
        self.assertEqual(summary["sleep_debt_before_window_hours"], 0.75)
        self.assertEqual(summary["total_hours_short"], 0.5)
        self.assertEqual(summary["nights_meeting_whoop_need"], 0)

    def test_naps_and_unscored_sleeps_are_left_out(self):
        sleep = [
            need_sleep(1, 7.0),
            need_sleep(1, 1.0, nap=True, end_hour=20),
            need_sleep(2, 3.0, state="PENDING_SCORE"),
            {"id": "u", "start": "2026-01-03T01:00:00.000Z", "nap": False,
             "score_state": "UNSCORABLE"},
        ]
        out = build_sleep_debt(14, sleep)
        self.assertEqual(out["nights_with_data"], 1)
        self.assertEqual(out["summary"]["avg_hours_asleep"], 7.0)

    def test_only_the_newest_nights_are_used(self):
        sleep = [need_sleep(day, 7.0 + day / 10) for day in range(1, 11)]
        out = build_sleep_debt(3, sleep)
        self.assertEqual([n["woke_on"][-2:] for n in out["nights"]], ["08", "09", "10"])

    def test_night_without_need_is_shown_but_not_summarised(self):
        incomplete = need_sleep(2, 6.0)
        del incomplete["score"]["sleep_needed"]
        out = build_sleep_debt(14, [need_sleep(1, 7.0), incomplete])
        self.assertEqual(out["nights_with_data"], 1)
        self.assertEqual(len(out["nights"]), 2)
        self.assertIsNone(out["nights"][1]["hours_needed_whoop"])
        self.assertIsNone(out["nights"][1]["hours_short_of_whoop_need"])
        self.assertIsNone(out["nights"][1]["hours_needed_without_debt"])
        self.assertIsNone(out["nights"][1]["hours_short_without_debt"])
        self.assertEqual(out["latest_need_breakdown_hours"]["woke_on"], "2026-01-01")

    def test_woke_on_is_the_local_date(self):
        # Ends 03:00 UTC on Jan 2, which is 22:00 on Jan 1 at UTC-05:00.
        rows = sleep_need_rows([need_sleep(2, 7.0, offset="-05:00", end_hour=3 + 8)], 1)
        self.assertEqual(rows[0]["woke_on"], "2026-01-02")
        late = need_sleep(2, 7.0, offset="-05:00")
        late["end"] = "2026-01-02T03:00:00.000Z"
        self.assertEqual(sleep_need_rows([late], 1)[0]["woke_on"], "2026-01-01")

    def test_no_data_gives_message_instead_of_numbers(self):
        for sleep in ([], [need_sleep(1, 1.0, nap=True)], [need_sleep(1, 7.0, state="UNSCORABLE")]):
            out = build_sleep_debt(14, sleep)
            self.assertEqual(out["nights_with_data"], 0)
            self.assertIsNone(out["summary"])
            self.assertIsNone(out["latest_need_breakdown_hours"])
            self.assertEqual(out["nights"], [])
            self.assertIn("Not enough data", out["message"])


# --- Latest recovery against the baseline -------------------------------------


def daily_recovery(day, score=60, hrv=50.0, rhr=55, extra=None, state="SCORED", month=1):
    record = {
        "cycle_id": month * 100 + day,
        "created_at": f"2026-{month:02d}-{day:02d}T11:00:00.000Z",
        "score_state": state,
        "score": {"user_calibrating": False, "recovery_score": score,
                  "hrv_rmssd_milli": hrv, "resting_heart_rate": rhr, **(extra or {})},
    }
    if state != "SCORED":
        record.pop("score")
    return record


class BaselineTests(unittest.TestCase):
    HISTORY = [48.0, 50.0, 52.0, 49.0, 51.0, 50.0, 50.0]  # mean 50, sample sd ~1.29

    def test_compare_within_above_and_below(self):
        within = compare_with_baseline(51.0, self.HISTORY)
        self.assertEqual(within["status"], "within_usual_range")
        self.assertEqual(within["baseline_avg"], 50.0)
        self.assertEqual(within["baseline_sd"], 1.29)
        self.assertEqual(within["usual_range"], [48.06, 51.94])
        self.assertEqual(within["sd_from_baseline"], 0.77)
        self.assertEqual(within["baseline_days_with_data"], 7)
        self.assertEqual(compare_with_baseline(53.0, self.HISTORY)["status"], "above_usual_range")
        below = compare_with_baseline(44.0, self.HISTORY)
        self.assertEqual(below["status"], "below_usual_range")
        self.assertLess(below["sd_from_baseline"], -1.5)

    def test_compare_needs_seven_days_and_a_latest_value(self):
        short = compare_with_baseline(30.0, self.HISTORY[:6])
        self.assertEqual(short["status"], "not_enough_history")
        self.assertIsNone(short["baseline_avg"])
        self.assertIsNone(short["usual_range"])
        missing = compare_with_baseline(None, self.HISTORY)
        self.assertEqual(missing["status"], "no_latest_value")
        self.assertIsNone(missing["baseline_avg"])

    def test_compare_with_a_flat_history(self):
        flat = compare_with_baseline(50.0, [50.0] * 7)
        self.assertEqual(flat["status"], "within_usual_range")
        self.assertEqual(flat["baseline_sd"], 0)
        self.assertEqual(flat["sd_used"], 0)
        self.assertIsNone(flat["sd_from_baseline"])
        self.assertEqual(compare_with_baseline(51.0, [50.0] * 7)["status"], "above_usual_range")

    def test_minimum_spread_keeps_trivial_changes_within_range(self):
        within = compare_with_baseline(95.1, [95.0] * 7, min_sd=0.5)
        self.assertEqual(within["status"], "within_usual_range")
        self.assertEqual((within["baseline_sd"], within["min_sd"], within["sd_used"]),
                         (0, 0.5, 0.5))
        self.assertEqual(within["usual_range"], [94.25, 95.75])
        self.assertEqual(within["sd_from_baseline"], 0.2)
        # The minimum only matters when the real spread is smaller.
        wide = compare_with_baseline(51.0, self.HISTORY, min_sd=0.5)
        self.assertEqual(wide["sd_used"], 1.29)
        self.assertEqual(compare_with_baseline(96.0, [95.0] * 7, min_sd=0.5)["status"],
                         "above_usual_range")

    def test_flat_baseline_does_not_flag_a_trivial_change(self):
        # Seven days of SpO2 at exactly 95.0, then 95.1: a zero spread flagged this before.
        records = [daily_recovery(d, extra={"spo2_percentage": 95.0}) for d in range(1, 8)]
        records.append(daily_recovery(8, extra={"spo2_percentage": 95.1}))
        out = build_baseline_check(30, records)
        spo2 = out["metrics"]["spo2_percentage"]
        self.assertEqual(spo2["status"], "within_usual_range")
        self.assertEqual(out["outside_usual_range"], [])
        self.assertEqual((spo2["min_sd"], spo2["sd_used"]), (0.5, 0.5))
        for entry in out["metrics"].values():
            self.assertGreater(entry["min_sd"], 0)
        self.assertIn("min_sd", out["how_to_read"])
        records[-1] = daily_recovery(8, extra={"spo2_percentage": 96.0})
        out = build_baseline_check(30, records)
        self.assertEqual(out["outside_usual_range"], ["spo2_percentage"])

    def test_calibrating_latest_recovery_gets_a_caveat(self):
        records = [daily_recovery(d) for d in range(1, 9)]
        self.assertIsNone(build_baseline_check(30, records).get("caveat"))
        records[-1]["score"]["user_calibrating"] = True
        out = build_baseline_check(30, records)
        self.assertIn("calibrating", out.get("caveat") or "")
        self.assertTrue(out["latest"]["user_calibrating"])
        # The comparison still runs; the caveat sits beside it.
        self.assertEqual(out["metrics"]["recovery_score"]["status"], "within_usual_range")
        self.assertIsNone(out["message"])

    def test_latest_compared_with_the_days_before_it(self):
        history = [daily_recovery(d, score=60 + d % 3, hrv=50.0 + d % 2, rhr=55 + d % 2)
                   for d in range(1, 15)]
        latest = daily_recovery(15, score=25, hrv=38.0, rhr=56,
                                extra={"spo2_percentage": 95.0, "skin_temp_celsius": 33.9})
        pending = daily_recovery(16, state="PENDING_SCORE")
        out = build_baseline_check(30, [pending, latest] + history[::-1])
        self.assertIsNone(out["message"])
        self.assertEqual(out["latest"]["created_at"], "2026-01-15T11:00:00.000Z")
        self.assertEqual(out["latest"]["cycle_id"], 115)
        self.assertFalse(out["latest"]["user_calibrating"])
        metrics = out["metrics"]
        self.assertEqual(metrics["hrv_rmssd_milli"]["unit"], "milliseconds")
        self.assertEqual(metrics["hrv_rmssd_milli"]["baseline_days_with_data"], 14)
        self.assertEqual(metrics["hrv_rmssd_milli"]["status"], "below_usual_range")
        self.assertEqual(metrics["recovery_score"]["status"], "below_usual_range")
        self.assertEqual(metrics["resting_heart_rate"]["status"], "within_usual_range")
        self.assertEqual(metrics["resting_heart_rate"]["unit"], "beats per minute")
        # The older records have no SpO2 or skin temperature (a 3.0 strap, say).
        self.assertEqual(metrics["spo2_percentage"]["status"], "not_enough_history")
        self.assertEqual(metrics["skin_temp_celsius"]["latest"], 33.9)
        self.assertEqual(out["outside_usual_range"], ["recovery_score", "hrv_rmssd_milli"])
        self.assertIn("not a medical alert or diagnosis", out["how_to_read"])

    def test_baseline_only_covers_the_chosen_days(self):
        old = [daily_recovery(d, hrv=90.0) for d in range(1, 11)]  # January, far back
        recent = [daily_recovery(d, hrv=50.0 + d % 2, month=2) for d in range(1, 9)]
        latest = daily_recovery(9, hrv=50.0, month=2)
        out = build_baseline_check(8, old + recent + [latest])
        hrv = out["metrics"]["hrv_rmssd_milli"]
        self.assertEqual(hrv["baseline_days_with_data"], 8)
        self.assertEqual(hrv["baseline_avg"], 50.5)
        self.assertEqual(hrv["status"], "within_usual_range")

    def test_short_history_gives_message(self):
        records = [daily_recovery(d) for d in range(1, 7)]  # five baseline days and the latest
        out = build_baseline_check(30, records)
        self.assertIn("Not enough history", out["message"])
        self.assertIn("has 5", out["message"])
        self.assertEqual(out["outside_usual_range"], [])
        for entry in out["metrics"].values():
            self.assertIsNone(entry["baseline_avg"])
        self.assertEqual(out["metrics"]["recovery_score"]["latest"], 60)

    def test_latest_without_values_gives_message(self):
        records = [daily_recovery(d) for d in range(1, 10)]
        records.append({"created_at": "2026-01-10T11:00:00.000Z", "score_state": "SCORED",
                        "score": {"user_calibrating": True}})
        out = build_baseline_check(30, records)
        self.assertTrue(out["latest"]["user_calibrating"])
        self.assertIn("none of these values", out["message"])

    def test_no_scored_recovery(self):
        out = build_baseline_check(30, [daily_recovery(1, state="UNSCORABLE")])
        self.assertIsNone(out["latest"])
        self.assertEqual(out["metrics"], {})
        self.assertIn("No scored recovery", out["message"])


# --- Sleep timing ------------------------------------------------------------


def timed_sleep(start, end, offset="-05:00", nap=False, state="SCORED"):
    record = {"id": start, "start": start, "end": end, "timezone_offset": offset, "nap": nap,
              "score_state": state}
    if state == "SCORED":
        record["score"] = {"sleep_performance_percentage": 90}
    return record


class LocalTimeTests(unittest.TestCase):
    def test_parse_offset(self):
        self.assertEqual(parse_offset("Z"), timedelta(0))
        self.assertEqual(parse_offset("-05:00"), timedelta(hours=-5))
        self.assertEqual(parse_offset("+05:30"), timedelta(hours=5, minutes=30))
        self.assertEqual(parse_offset("+0545"), timedelta(hours=5, minutes=45))
        self.assertEqual(parse_offset("-03:30"), -timedelta(hours=3, minutes=30))
        for bad in (None, "", "EST", "+5", "+15:00", "+05:60", 5):
            self.assertIsNone(parse_offset(bad), bad)

    def test_local_time(self):
        moment, ok = local_time("2026-01-02T04:30:00.000Z", "-05:00")
        self.assertTrue(ok)
        self.assertEqual((moment.date(), moment.hour, moment.minute), (date(2026, 1, 1), 23, 30))
        moment, ok = local_time("2026-01-02T04:30:00.000Z", None)
        self.assertFalse(ok)
        self.assertEqual(moment.hour, 4)
        self.assertEqual(local_time("not a time", "Z"), (None, False))


class ClockSpreadTests(unittest.TestCase):
    def test_average_across_midnight(self):
        out = clock_spread([23 * 60 + 30, 30])
        self.assertEqual(out["avg"], "00:00")
        self.assertEqual(out["spread_minutes"], 30)
        self.assertEqual((out["earliest"], out["latest"], out["range_minutes"]),
                         ("23:30", "00:30", 60))

    def test_daytime_sleep_for_night_shifts(self):
        out = clock_spread([8 * 60, 9 * 60, 10 * 60])
        self.assertEqual(out["avg"], "09:00")
        self.assertEqual(out["spread_minutes"], 49)
        self.assertEqual(out["range_minutes"], 120)

    def test_empty_or_evenly_spread(self):
        self.assertIsNone(clock_spread([]))
        self.assertIsNone(clock_spread([0, 720]))


class SleepTimingTests(unittest.TestCase):
    def nights(self, starts_utc, offset="-05:00"):
        return [
            timed_sleep(f"2026-01-{day:02d}T{start}:00.000Z", f"2026-01-{day:02d}T12:00:00.000Z",
                        offset)
            for day, start in enumerate(starts_utc, start=2)
        ]

    def test_local_times_and_spread(self):
        # 23:00, 23:30, 00:00, 00:30 and 01:00 local at UTC-05:00; wake 07:00 every day.
        sleep = self.nights(["04:00", "04:30", "05:00", "05:30", "06:00"])
        out = build_sleep_timing(14, sleep[::-1])
        self.assertIsNone(out["message"])
        self.assertEqual(out["nights_with_data"], 5)
        self.assertEqual(out["nights_in_utc"], 0)
        start = out["sleep_start"]
        self.assertEqual((start["avg"], start["earliest"], start["latest"]),
                         ("00:00", "23:00", "01:00"))
        self.assertEqual(start["range_minutes"], 120)
        self.assertEqual(start["spread_minutes"], 42)
        end = out["sleep_end"]
        self.assertEqual((end["avg"], end["spread_minutes"], end["range_minutes"]), ("07:00", 0, 0))
        first = out["nights"][0]
        self.assertEqual(first, {"woke_on": "2026-01-02", "sleep_start": "23:00",
                                 "sleep_end": "07:00", "timezone_offset": "-05:00"})

    def test_offset_change_keeps_local_clock_time(self):
        # Same 23:00 local bedtime and 07:00 wake before and after a move from UTC-5 to UTC-4.
        sleep = self.nights(["04:00"] * 3) + [
            timed_sleep(f"2026-01-{day:02d}T03:00:00.000Z", f"2026-01-{day:02d}T11:00:00.000Z",
                        "-04:00")
            for day in (5, 6)
        ]
        out = build_sleep_timing(14, sleep)
        self.assertEqual(out["sleep_start"]["spread_minutes"], 0)
        self.assertEqual(out["sleep_end"]["avg"], "07:00")

    def test_missing_offset_uses_utc_and_is_counted(self):
        sleep = self.nights(["04:00"] * 4) + [
            timed_sleep("2026-01-07T04:00:00.000Z", "2026-01-07T12:00:00.000Z", offset=None)
        ]
        out = build_sleep_timing(14, sleep)
        self.assertEqual(out["nights_in_utc"], 1)
        self.assertEqual(out["nights"][-1]["sleep_start"], "04:00")
        self.assertEqual(out["nights"][-1]["timezone_offset"], "UTC (no usable offset)")

    def test_naps_unscored_and_broken_records_are_left_out(self):
        sleep = self.nights(["04:00"] * 5) + [
            timed_sleep("2026-01-08T18:00:00.000Z", "2026-01-08T19:00:00.000Z", nap=True),
            timed_sleep("2026-01-09T09:00:00.000Z", "2026-01-09T15:00:00.000Z",
                        state="PENDING_SCORE"),
            timed_sleep("2026-01-10T09:00:00.000Z", "never"),
        ]
        out = build_sleep_timing(14, sleep)
        self.assertEqual(out["nights_with_data"], 5)
        self.assertEqual(out["sleep_start"]["avg"], "23:00")

    def test_only_the_newest_nights_are_used(self):
        sleep = self.nights(["01:00", "01:00", "04:00", "04:00", "04:00", "04:00", "04:00"])
        out = build_sleep_timing(5, sleep)
        self.assertEqual(out["nights_with_data"], 5)
        self.assertEqual(out["sleep_start"]["spread_minutes"], 0)

    def test_too_few_nights_gives_message_instead_of_numbers(self):
        out = build_sleep_timing(14, self.nights(["04:00"] * 4))
        self.assertEqual(out["nights_with_data"], 4)
        self.assertIsNone(out["sleep_start"])
        self.assertIsNone(out["sleep_end"])
        self.assertEqual(out["nights"], [])
        self.assertIn("at least 5", out["message"])


if __name__ == "__main__":
    unittest.main()
