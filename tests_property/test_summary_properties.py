"""Property-based tests for whoop_mcp/summary.py.

They try to break the summary math with odd but valid WHOOP data: missing or null score
fields, unscored records (PENDING_SCORE, UNSCORABLE), naps, empty lists and records in any
order. Records follow the v2 API shapes on developer.whoop.com (cycle, sleep, recovery,
workout). All data is synthetic.

These need Hypothesis, which the main test run does not install:

    python -m pip install -r requirements.txt hypothesis
    python -m unittest discover -s tests_property -v

HYPOTHESIS_PROFILE=ci gives the fixed (derandomized) run the property-tests workflow uses.
"""
from __future__ import annotations

import math
import os
import unittest
import uuid
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from statistics import mean
from typing import Any

from hypothesis import example, given, settings
from hypothesis import strategies as st

from whoop_mcp.summary import (
    FIXED_HIGH_STRAIN,
    MIN_DAYS_FOR_THIRDS,
    MIN_DAYS_PER_GROUP,
    NEXT_NIGHT_MAX_GAP,
    NEXT_NIGHT_MIN_GAP,
    build_strain_vs_next_night,
    build_trends,
    build_weekly_summary,
    high_strain_cutoff,
    iso_week_start,
    pair_strain_with_next_night,
    stats,
    summarize_recovery,
    week_starts,
)

# "ci" tests the same examples on every run and keeps no example database, so a red build
# can be reproduced. "dev" tries new examples each run. Both print a reproduce blob on failure.
settings.register_profile(
    "ci", derandomize=True, database=None, deadline=None, max_examples=300, print_blob=True
)
settings.register_profile("dev", database=None, deadline=None, max_examples=100, print_blob=True)
settings.load_profile(os.environ.get("HYPOTHESIS_PROFILE", "dev"))

USER_ID = 10129
MS_PER_HOUR = 3_600_000
SCORE_STATES = ("SCORED", "PENDING_SCORE", "UNSCORABLE")
OFFSETS = ("-05:00", "-04:00", "+00:00", "+01:00", "+05:30", "+09:45", "+14:00", "-11:00")
SPORTS = ("running", "cycling", "weightlifting", "functional-fitness", "yoga", "hiit", "activity")
STAGE_PARTS = (
    "total_light_sleep_time_milli",
    "total_slow_wave_sleep_time_milli",
    "total_rem_sleep_time_milli",
)

# About four months across New Year, so records land in many ISO weeks, including the week
# (Monday 2025-12-29) that belongs to ISO year 2026.
MOMENTS = st.datetimes(min_value=datetime(2025, 11, 1), max_value=datetime(2026, 2, 28, 23, 59))


# ---------------------------------------------------------------------------
# Record strategies, shaped like WHOOP v2 records
# ---------------------------------------------------------------------------


def whoop_time(moment: datetime) -> str:
    """A naive UTC datetime written the way WHOOP sends it: 2026-01-05T03:00:00.000Z."""
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def number(low: float, high: float, integer: bool = False) -> st.SearchStrategy[Any]:
    whole = st.integers(math.ceil(low), math.floor(high))
    if integer:
        return whole
    return whole | st.floats(low, high, allow_nan=False, allow_infinity=False)


def millis(hours: float) -> st.SearchStrategy[int]:
    return st.integers(0, int(hours * MS_PER_HOUR))


def score_object(fields: dict[str, st.SearchStrategy[Any]]) -> st.SearchStrategy[dict]:
    """Every field present, or any of them missing or null."""
    complete = st.fixed_dictionaries(fields)
    patchy = st.fixed_dictionaries({}, optional={k: st.none() | v for k, v in fields.items()})
    return complete | patchy


CYCLE_SCORE = {
    "strain": number(0, 21),
    "kilojoule": number(0, 50_000),
    "average_heart_rate": number(25, 220, integer=True),
    "max_heart_rate": number(25, 250, integer=True),
}
SLEEP_SCORE = {
    "stage_summary": score_object(
        {
            "total_in_bed_time_milli": millis(16),
            "total_awake_time_milli": millis(8),
            "total_no_data_time_milli": millis(4),
            "total_light_sleep_time_milli": millis(12),
            "total_slow_wave_sleep_time_milli": millis(6),
            "total_rem_sleep_time_milli": millis(6),
            "sleep_cycle_count": st.integers(0, 20),
            "disturbance_count": st.integers(0, 80),
        }
    ),
    "sleep_needed": score_object(
        {
            "baseline_milli": millis(12),
            "need_from_sleep_debt_milli": millis(6),
            "need_from_recent_strain_milli": millis(3),
            "need_from_recent_nap_milli": st.integers(-3 * MS_PER_HOUR, 0),
        }
    ),
    "respiratory_rate": number(5, 40),
    "sleep_performance_percentage": number(0, 100),
    "sleep_consistency_percentage": number(0, 100),
    "sleep_efficiency_percentage": number(0, 100),
}
RECOVERY_SCORE = {
    "user_calibrating": st.booleans(),
    "recovery_score": number(0, 100, integer=True),
    "resting_heart_rate": number(25, 120, integer=True),
    "hrv_rmssd_milli": number(1, 300),
    "spo2_percentage": number(70, 100),
    "skin_temp_celsius": number(25, 40),
}
WORKOUT_SCORE = {
    "strain": number(0, 21),
    "average_heart_rate": number(25, 220, integer=True),
    "max_heart_rate": number(25, 250, integer=True),
    "kilojoule": number(0, 20_000),
    "percent_recorded": number(0, 100),
    "distance_meter": number(0, 200_000),
    "altitude_gain_meter": number(0, 5_000),
    "altitude_change_meter": number(-5_000, 5_000),
    "zone_durations": score_object(
        {
            f"zone_{name}_milli": millis(6)
            for name in ("zero", "one", "two", "three", "four", "five")
        }
    ),
}


def add_score(draw: Any, record: dict[str, Any], fields: dict) -> dict[str, Any]:
    """Set score_state and score the way the API does, plus odd leftovers.

    WHOOP sends a score only when score_state is SCORED. A null or leftover score on an
    unscored record checks that the summary still leaves that record out.
    """
    state = draw(st.sampled_from(SCORE_STATES))
    record["score_state"] = state
    if state == "SCORED":
        record["score"] = draw(score_object(fields))
    else:
        leftover = draw(st.sampled_from(("absent", "null", "stale")))
        if leftover == "null":
            record["score"] = None
        elif leftover == "stale":
            record["score"] = draw(score_object(fields))
    return record


@st.composite
def cycle_records(draw: Any, moments: st.SearchStrategy[datetime] = MOMENTS) -> dict[str, Any]:
    start = draw(moments)
    record = {
        "id": draw(st.integers(1, 2**40)),
        "user_id": USER_ID,
        "created_at": whoop_time(start + timedelta(minutes=1)),
        "updated_at": whoop_time(start + timedelta(minutes=2)),
        "start": whoop_time(start),
        "timezone_offset": draw(st.sampled_from(OFFSETS)),
    }
    # The cycle in progress has no end yet.
    if draw(st.booleans()):
        length = draw(st.timedeltas(timedelta(hours=1), timedelta(hours=40)))
        record["end"] = whoop_time(start + length)
    return add_score(draw, record, CYCLE_SCORE)


@st.composite
def sleep_records(draw: Any, moments: st.SearchStrategy[datetime] = MOMENTS) -> dict[str, Any]:
    start = draw(moments)
    end = start + draw(st.timedeltas(timedelta(minutes=10), timedelta(hours=14)))
    record = {
        "id": str(draw(st.uuids())),
        "v1_id": draw(st.integers(1, 2**40)),
        "user_id": USER_ID,
        "created_at": whoop_time(end),
        "updated_at": whoop_time(end + timedelta(minutes=1)),
        "start": whoop_time(start),
        "end": whoop_time(end),
        "timezone_offset": draw(st.sampled_from(OFFSETS)),
        "nap": draw(st.booleans()),
    }
    cycle_id = draw(st.none() | st.integers(1, 2**40))
    if cycle_id is not None:
        record["cycle_id"] = cycle_id
    return add_score(draw, record, SLEEP_SCORE)


@st.composite
def recovery_records(draw: Any, moments: st.SearchStrategy[datetime] = MOMENTS) -> dict[str, Any]:
    created = draw(moments)
    record = {
        "cycle_id": draw(st.integers(1, 2**40)),
        "sleep_id": str(draw(st.uuids())),
        "user_id": USER_ID,
        "created_at": whoop_time(created),
        "updated_at": whoop_time(created + timedelta(minutes=1)),
    }
    return add_score(draw, record, RECOVERY_SCORE)


@st.composite
def workout_records(draw: Any, moments: st.SearchStrategy[datetime] = MOMENTS) -> dict[str, Any]:
    start = draw(moments)
    end = start + draw(st.timedeltas(timedelta(minutes=1), timedelta(hours=6)))
    record = {
        "id": str(draw(st.uuids())),
        "v1_id": draw(st.integers(1, 2**40)),
        "user_id": USER_ID,
        "created_at": whoop_time(end),
        "updated_at": whoop_time(end),
        "start": whoop_time(start),
        "end": whoop_time(end),
        "timezone_offset": draw(st.sampled_from(OFFSETS)),
        "sport_id": draw(st.integers(-1, 300)),
    }
    sport = draw(st.none() | st.sampled_from(SPORTS))
    if sport is not None:
        record["sport_name"] = sport
    return add_score(draw, record, WORKOUT_SCORE)


def sleep_id(index: int) -> str:
    return str(uuid.UUID(int=index + 1))


@st.composite
def strain_histories(draw: Any) -> tuple[list, list, list]:
    """Cycles, sleeps and recoveries packed into ten days, so nights often follow days.

    Links between records (cycle_id, sleep_id) point at real records, at unknown ids, or are
    missing. Each scored sleep's sleep_performance_percentage is its index in the sleep list
    and each scored recovery's hrv_rmssd_milli is 10 plus its index, so a test can tell which
    night and which morning a pair used. Both stay inside their real ranges.
    """
    origin = draw(st.datetimes(datetime(2024, 1, 1), datetime(2027, 12, 1)))
    moment = st.integers(0, 10 * 24 * 60).map(lambda minutes: origin + timedelta(minutes=minutes))

    cycle_ids = draw(st.lists(st.integers(1, 10**6), max_size=16, unique=True))
    known_cycle = st.sampled_from(cycle_ids) if cycle_ids else st.nothing()
    cycle_link = st.none() | known_cycle | st.integers(1, 10**6)
    cycles = []
    for cycle_id in cycle_ids:
        start = draw(moment)
        record = {
            "id": cycle_id,
            "user_id": USER_ID,
            "start": whoop_time(start),
            "timezone_offset": draw(st.sampled_from(OFFSETS)),
        }
        if draw(st.booleans()):
            length = draw(st.timedeltas(timedelta(hours=1), timedelta(hours=40)))
            record["end"] = whoop_time(start + length)
        cycles.append(add_score(draw, record, CYCLE_SCORE))

    sleeps = []
    for index in range(draw(st.integers(0, 18))):
        start = draw(moment)
        end = start + draw(st.timedeltas(timedelta(minutes=10), timedelta(hours=14)))
        record = {
            "id": sleep_id(index),
            "user_id": USER_ID,
            "start": whoop_time(start),
            "end": whoop_time(end),
            "nap": draw(st.booleans()),
        }
        link = draw(cycle_link)
        if link is not None:
            record["cycle_id"] = link
        add_score(draw, record, SLEEP_SCORE)
        if isinstance(record.get("score"), dict):
            record["score"]["sleep_performance_percentage"] = index
        sleeps.append(record)

    known_sleep = st.sampled_from([s["id"] for s in sleeps]) if sleeps else st.nothing()
    recoveries = []
    for index in range(draw(st.integers(0, 18))):
        record = {"user_id": USER_ID, "created_at": whoop_time(draw(moment))}
        link = draw(cycle_link)
        if link is not None:
            record["cycle_id"] = link
        night = draw(st.none() | known_sleep | st.uuids().map(str))
        if night is not None:
            record["sleep_id"] = night
        add_score(draw, record, RECOVERY_SCORE)
        if isinstance(record.get("score"), dict):
            record["score"]["hrv_rmssd_milli"] = 10.0 + index
        recoveries.append(record)
    return cycles, sleeps, recoveries


def record_lists(size: int = 20) -> tuple[st.SearchStrategy[list], ...]:
    """Recovery, sleep, cycle and workout lists, each possibly empty."""
    return (
        st.lists(recovery_records(), max_size=size),
        st.lists(sleep_records(), max_size=size),
        st.lists(cycle_records(), max_size=size),
        st.lists(workout_records(), max_size=size),
    )


# ---------------------------------------------------------------------------
# Independent helpers for the expected results
# ---------------------------------------------------------------------------


def parse(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00")).astimezone(timezone.utc)


def is_scored(record: dict[str, Any]) -> bool:
    state = record.get("score_state", "SCORED")
    return state == "SCORED" and isinstance(record.get("score"), dict)


def is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def numbers_in(records: list[dict[str, Any]], field: str) -> list[float]:
    return [r["score"][field] for r in records if is_number(r["score"].get(field))]


def has_stage_hours(score: dict[str, Any]) -> bool:
    stages = score.get("stage_summary") or {}
    return all(is_number(stages.get(part)) for part in STAGE_PARTS)


def new_week() -> dict[str, Any]:
    return {"days": set(), "recovery": [], "strain": [], "workouts": 0}


def expected_weeks(recovery, sleep, cycles, workouts) -> dict[date, dict[str, Any]]:
    """Scored records grouped by the Monday of their own UTC day, worked out separately."""
    weeks: dict[date, dict[str, Any]] = defaultdict(new_week)

    def week_of(timestamp: str) -> tuple[date, dict[str, Any]]:
        day = parse(timestamp).date()
        return day, weeks[day - timedelta(days=day.weekday())]

    for record in recovery:
        if is_scored(record):
            day, week = week_of(record["created_at"])
            week["days"].add(day)
            week["recovery"] += numbers_in([record], "recovery_score")
    for record in sleep:
        if is_scored(record) and not record.get("nap"):
            day, week = week_of(record["start"])
            week["days"].add(day)
    for record in cycles:
        if is_scored(record):
            day, week = week_of(record["start"])
            week["days"].add(day)
            week["strain"] += numbers_in([record], "strain")
    for record in workouts:
        if is_scored(record):
            week_of(record["start"])[1]["workouts"] += 1
    return weeks


class PropertyTestCase(unittest.TestCase):
    def assert_finite(self, value: Any, path: str = "result") -> None:
        """No NaN or infinity anywhere in a result."""
        if isinstance(value, float):
            self.assertTrue(math.isfinite(value), f"{path} is {value!r}")
        elif isinstance(value, dict):
            for key, item in value.items():
                self.assert_finite(item, f"{path}.{key}")
        elif isinstance(value, (list, tuple)):
            for index, item in enumerate(value):
                self.assert_finite(item, f"{path}[{index}]")

    def assert_rounded(self, actual: Any, expected: float | None) -> None:
        """Equal to the expected value after rounding to one decimal place."""
        if expected is None:
            self.assertIsNone(actual)
        else:
            self.assertIsNotNone(actual)
            self.assertAlmostEqual(actual, expected, delta=0.05 + 1e-9)

    def assert_series(self, summary: dict[str, Any] | None, values: list[float]) -> None:
        """A stats() result that covers exactly these values."""
        if not values:
            self.assertIsNone(summary)
            return
        self.assertEqual(summary["days_with_data"], len(values))
        self.assertLessEqual(summary["min"], summary["avg"])
        self.assertLessEqual(summary["avg"], summary["max"])
        self.assert_rounded(summary["min"], min(values))
        self.assert_rounded(summary["max"], max(values))


# ---------------------------------------------------------------------------
# stats()
# ---------------------------------------------------------------------------


class StatsProperties(PropertyTestCase):
    @given(st.lists(st.none() | number(-1e9, 1e9), max_size=60))
    def test_stats_invariants(self, values):
        numbers = [v for v in values if v is not None]
        out = stats(values)
        if not numbers:
            self.assertIsNone(out)
            return
        self.assert_finite(out)
        self.assertEqual(out["days_with_data"], len(numbers))
        self.assertLessEqual(out["min"], out["avg"])
        self.assertLessEqual(out["avg"], out["max"])
        self.assertEqual(out["min"], round(min(numbers), 1))
        self.assertEqual(out["max"], round(max(numbers), 1))
        if len(numbers) < 4:
            self.assertIsNone(out["change"])
        else:
            # Each half's average lies inside the range, so their difference cannot exceed it.
            spread = max(numbers) - min(numbers)
            slack = 0.05 + 1e-6 * (1 + max(abs(n) for n in numbers))
            self.assertLessEqual(abs(out["change"]), spread + slack)


# ---------------------------------------------------------------------------
# summarize_* and build_trends
# ---------------------------------------------------------------------------


class TrendProperties(PropertyTestCase):
    @given(*record_lists(), st.integers(1, 365))
    @example([], [], [], [], 30)
    def test_trends_survive_odd_records(self, recovery, sleep, cycles, workouts, days):
        out = build_trends(days, recovery, sleep, cycles, workouts)
        self.assert_finite(out)
        self.assertEqual(out["window_days"], days)

        mornings = [r for r in recovery if is_scored(r)]
        for field in ("recovery_score", "hrv_rmssd_milli", "resting_heart_rate"):
            self.assert_series(out["recovery"][field], numbers_in(mornings, field))

        # Naps and unscored sleeps are left out; hours need all three sleep stages.
        nights = [r for r in sleep if is_scored(r) and not r.get("nap")]
        with_hours = [r for r in nights if has_stage_hours(r["score"])]
        self.assertEqual(
            (out["sleep"]["hours_asleep"] or {}).get("days_with_data", 0), len(with_hours)
        )
        for field in (
            "sleep_performance_percentage",
            "sleep_efficiency_percentage",
            "sleep_consistency_percentage",
            "respiratory_rate",
        ):
            self.assert_series(out["sleep"][field], numbers_in(nights, field))

        days_scored = [r for r in cycles if is_scored(r)]
        self.assert_series(out["cycles"]["day_strain"], numbers_in(days_scored, "strain"))
        self.assert_series(out["cycles"]["kilojoule"], numbers_in(days_scored, "kilojoule"))

        sessions = [r for r in workouts if is_scored(r)]
        self.assertEqual(out["workouts"]["count"], len(sessions))
        self.assertEqual(sum(out["workouts"]["by_sport"].values()), len(sessions))
        self.assert_series(out["workouts"]["strain"], numbers_in(sessions, "strain"))

    @given(st.lists(recovery_records(), max_size=40))
    def test_every_scored_recovery_gets_exactly_one_colour(self, records):
        out = summarize_recovery(records)
        scores = numbers_in([r for r in records if is_scored(r)], "recovery_score")
        colours = (out["green_days"], out["yellow_days"], out["red_days"])
        self.assertEqual(
            colours,
            (
                sum(1 for s in scores if s >= 67),
                sum(1 for s in scores if 34 <= s < 67),
                sum(1 for s in scores if s < 34),
            ),
        )
        self.assertEqual(sum(colours), len(scores))


# ---------------------------------------------------------------------------
# Strain versus the next night
# ---------------------------------------------------------------------------


class StrainProperties(PropertyTestCase):
    @given(st.lists(number(0, 21), max_size=60))
    def test_high_strain_cutoff_splits_the_list_into_two_groups_that_cover_it(self, strains):
        cutoff, rule = high_strain_cutoff(strains)
        high = [s for s in strains if s >= cutoff]
        lower = [s for s in strains if s < cutoff]
        self.assertEqual(len(high) + len(lower), len(strains))
        self.assertEqual(sorted(high + lower), sorted(strains))
        if high and lower:
            self.assertGreater(min(high), max(lower))
        if len(strains) < MIN_DAYS_FOR_THIRDS:
            self.assertEqual((cutoff, rule), (FIXED_HIGH_STRAIN, "fixed"))
        else:
            # The top third of days, plus any ties at the cutoff.
            self.assertEqual(rule, "top_third")
            self.assertIn(cutoff, strains)
            third = math.ceil(len(strains) / 3)
            self.assertGreaterEqual(len(high), third)
            self.assertLess(sum(1 for s in strains if s > cutoff), third)

    @given(strain_histories())
    def test_a_day_is_never_paired_with_an_earlier_night(self, history):
        cycles, sleeps, recoveries = history
        by_id = {c["id"]: c for c in cycles}
        for pair in pair_strain_with_next_night(cycles, sleeps, recoveries):
            cycle = by_id[pair["cycle_id"]]
            start = parse(cycle["start"])
            self.assertTrue(is_scored(cycle))
            self.assertEqual(pair["strain"], cycle["score"]["strain"])

            tag = pair["sleep_performance_percentage"]
            if tag is not None:
                night = sleeps[tag]
                self.assertTrue(is_scored(night))
                self.assertFalse(night["nap"])
                night_start = parse(night["start"])
                self.assertGreater(night_start, start)
                self.assertLessEqual(start + NEXT_NIGHT_MIN_GAP, night_start)
                self.assertLessEqual(night_start, start + NEXT_NIGHT_MAX_GAP)

            hrv = pair["hrv_rmssd_milli"]
            if hrv is not None:
                morning = recoveries[int(hrv - 10)]
                self.assertTrue(is_scored(morning))
                after_that_night = tag is not None and morning.get("sleep_id") == sleeps[tag]["id"]
                if not after_that_night:
                    # Otherwise the morning belongs to the cycle that follows this one.
                    follower = by_id.get(morning.get("cycle_id"))
                    self.assertIsNotNone(follower)
                    self.assertNotEqual(follower["id"], cycle["id"])
                    follower_start = parse(follower["start"])
                    self.assertLessEqual(start, follower_start)
                    self.assertLessEqual(follower_start, start + NEXT_NIGHT_MAX_GAP)

            self.assertTrue(tag is not None or hrv is not None)

    @given(strain_histories())
    def test_every_scored_day_with_a_next_night_is_paired_once_in_order(self, history):
        cycles, sleeps, recoveries = history
        pairs = pair_strain_with_next_night(cycles, sleeps, recoveries)
        paired = [p["cycle_id"] for p in pairs]
        self.assertEqual(len(paired), len(set(paired)))
        starts = [parse(p["cycle_start"]) for p in pairs]
        self.assertEqual(starts, sorted(starts))

        nights = [parse(s["start"]) for s in sleeps if is_scored(s) and not s.get("nap")]
        for cycle in cycles:
            if not is_scored(cycle) or not is_number(cycle["score"].get("strain")):
                self.assertNotIn(cycle["id"], paired)
                continue
            start = parse(cycle["start"])
            if any(start + NEXT_NIGHT_MIN_GAP <= n <= start + NEXT_NIGHT_MAX_GAP for n in nights):
                self.assertIn(cycle["id"], paired)

    @given(strain_histories(), st.integers(1, 365))
    def test_strain_groups_cover_every_paired_day(self, history, days):
        cycles, sleeps, recoveries = history
        out = build_strain_vs_next_night(days, cycles, sleeps, recoveries)
        self.assert_finite(out)
        self.assertEqual(out["paired_days"], len(pair_strain_with_next_night(*history)))
        high, lower = out["high_strain"]["days"], out["lower_strain"]["days"]
        self.assertEqual(high + lower, out["paired_days"])
        compared = min(high, lower) >= MIN_DAYS_PER_GROUP
        self.assertEqual(out["message"] is None, compared)
        self.assertEqual(out["difference_high_minus_lower"] is not None, compared)


# ---------------------------------------------------------------------------
# Week-by-week summary
# ---------------------------------------------------------------------------


class WeekProperties(PropertyTestCase):
    @given(st.integers(-3, 60), st.dates(date(2000, 1, 1), date(2100, 12, 31)))
    def test_week_starts_are_consecutive_mondays_in_order(self, weeks, today):
        starts = week_starts(weeks, today)
        self.assertEqual(len(starts), max(weeks, 0))
        for monday in starts:
            self.assertEqual(monday.weekday(), 0)
        for older, newer in zip(starts, starts[1:], strict=False):
            self.assertEqual(newer - older, timedelta(weeks=1))
        if starts:
            self.assertEqual(starts[-1], iso_week_start(today))
            self.assertTrue(0 <= (today - starts[-1]).days < 7)

    def check_row(self, row: dict[str, Any], week: dict[str, Any]) -> None:
        self.assertEqual(date.fromisoformat(row["week_start"]).weekday(), 0)
        self.assertEqual(row["workout_count"], week["workouts"])
        self.assertEqual(row["days_with_data"], len(week["days"]))
        self.assertLessEqual(row["days_with_data"], 7)
        strain, scores = week["strain"], week["recovery"]
        self.assert_rounded(row["total_day_strain"], math.fsum(strain) if strain else None)
        self.assert_rounded(row["avg_day_strain"], mean(strain) if strain else None)
        self.assert_rounded(row["avg_recovery_score"], mean(scores) if scores else None)

    @given(*record_lists())
    def test_each_record_counts_in_exactly_one_week(self, recovery, sleep, cycles, workouts):
        out = build_weekly_summary(recovery, sleep, cycles, workouts)
        self.assert_finite(out)
        expected = expected_weeks(recovery, sleep, cycles, workouts)
        rows = out["rows"]
        self.assertEqual(out["weeks"], len(rows))
        mondays = sorted(expected)
        self.assertEqual([r["week_start"] for r in rows], [m.isoformat() for m in mondays])
        for row in rows:
            self.check_row(row, expected[date.fromisoformat(row["week_start"])])
        self.assertEqual(
            sum(r["workout_count"] for r in rows), sum(1 for w in workouts if is_scored(w))
        )

    @given(*record_lists(), st.integers(0, 26), st.dates(date(2025, 11, 1), date(2026, 3, 31)))
    def test_requested_weeks_only(self, recovery, sleep, cycles, workouts, weeks, today):
        starts = week_starts(weeks, today)
        out = build_weekly_summary(recovery, sleep, cycles, workouts, starts=starts)
        self.assert_finite(out)
        rows = out["rows"]
        self.assertEqual([r["week_start"] for r in rows], [m.isoformat() for m in starts])
        expected = expected_weeks(recovery, sleep, cycles, workouts)
        for row in rows:
            self.check_row(row, expected.get(date.fromisoformat(row["week_start"]), new_week()))
        inside = sum(expected[m]["workouts"] for m in starts if m in expected)
        self.assertEqual(sum(r["workout_count"] for r in rows), inside)


if __name__ == "__main__":
    unittest.main()
