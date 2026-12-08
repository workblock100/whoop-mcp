"""Typed results of the summary tools, so MCP clients get an outputSchema and structuredContent.

FastMCP builds a tool's outputSchema from its return annotation. Each summary tool returns one
of the *Output models below, validated from the dict that whoop_mcp/summary.py (or get_today in
tools.py) builds. The models match those dicts key for key: the keys are declared in the order
summary.py writes them, keys that are sometimes left out are NotRequired, and numbers keep their
own int or float type (Number). So the JSON text of a result is the same as before the types were
added, and structuredContent holds the same object. Extra keys are forbidden, so a key added in
summary.py but not here fails the tests instead of going missing.

Nested objects are TypedDicts, from typing_extensions because pydantic needs that on Python 3.11.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, WithJsonSchema, with_config
from typing_extensions import NotRequired, TypedDict


def _drop_property_titles(schema: dict[str, Any]) -> None:
    # pydantic titles every property after its name ("Window Days"), which adds nothing.
    for prop in schema.get("properties", {}).values():
        prop.pop("title", None)


_STRICT_KEYS = ConfigDict(extra="forbid", json_schema_extra=_drop_property_titles)


class _Output(BaseModel):
    """A tool result: exactly the declared keys, in the declared order."""

    model_config = _STRICT_KEYS


# int or float, kept as it came (a float field would turn 30 into 30.0 in the JSON text).
# JSON Schema's "number" covers both.
Number = Annotated[int | float, WithJsonSchema({"type": "number"})]


def _doc(text: str, **schema: Any) -> Any:
    """A field description, plus any extra JSON Schema keywords."""
    return Field(description=text, json_schema_extra=schema or None)


DATE = {"format": "date"}
WOKE_ON = "Local date the sleep ended, YYYY-MM-DD; null without an end time."
CLOCK = {"pattern": r"^\d{2}:\d{2}$"}

HOW_TO_READ = "Plain-language notes on how to read this result."
MESSAGE = "Why there are no numbers, when there is too little data; otherwise null."

# ---------------------------------------------------------------------------
# get_trends
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class Stats(TypedDict):
    """Average, range and direction of one metric over the window, in the metric's unit."""

    avg: Annotated[Number, _doc("Average over the window, rounded to 0.1.")]
    min: Annotated[Number, _doc("Lowest value in the window, rounded to 0.1.")]
    max: Annotated[Number, _doc("Highest value in the window, rounded to 0.1.")]
    days_with_data: Annotated[int, _doc("How many scored records had this value.")]
    change: Annotated[
        Number | None,
        _doc(
            "Average of the newer half minus average of the older half, rounded to 0.1; "
            "positive means it went up. Null with fewer than 4 values."
        ),
    ]


def _stats(what: str) -> Any:
    return _doc(f"{what}. Null when no scored record in the window has it.")


@with_config(_STRICT_KEYS)
class RecoveryTrends(TypedDict):
    """Scored recoveries in the window."""

    recovery_score: Annotated[Stats | None, _stats("Recovery score, percent (0-100)")]
    hrv_rmssd_milli: Annotated[
        Stats | None, _stats("Heart rate variability (RMSSD), milliseconds")
    ]
    resting_heart_rate: Annotated[Stats | None, _stats("Resting heart rate, beats per minute")]
    green_days: Annotated[int, _doc("Scored recoveries with a recovery score of 67 or more.")]
    yellow_days: Annotated[
        int, _doc("Scored recoveries with a recovery score of 34 or more and under 67.")
    ]
    red_days: Annotated[
        int, _doc("Scored recoveries with a recovery score under 34 (0 included).")
    ]


@with_config(_STRICT_KEYS)
class SleepTrends(TypedDict):
    """Scored main sleeps in the window (naps left out)."""

    hours_asleep: Annotated[
        Stats | None, _stats("Hours asleep (light + deep (SWS) + REM), hours")
    ]
    sleep_performance_percentage: Annotated[Stats | None, _stats("Sleep performance, percent")]
    sleep_efficiency_percentage: Annotated[Stats | None, _stats("Sleep efficiency, percent")]
    sleep_consistency_percentage: Annotated[Stats | None, _stats("Sleep consistency, percent")]
    respiratory_rate: Annotated[Stats | None, _stats("Respiratory rate, breaths per minute")]


@with_config(_STRICT_KEYS)
class CycleTrends(TypedDict):
    """Scored cycles (WHOOP's physiological days) in the window."""

    day_strain: Annotated[Stats | None, _stats("Day strain, WHOOP's 0-21 strain scale")]
    kilojoule: Annotated[Stats | None, _stats("Energy expended per cycle, kilojoules")]


@with_config(_STRICT_KEYS)
class WorkoutTrends(TypedDict):
    """Scored workouts in the window."""

    count: Annotated[int, _doc("Number of scored workouts.")]
    strain: Annotated[Stats | None, _stats("Workout strain, WHOOP's 0-21 strain scale")]
    by_sport: Annotated[
        dict[str, int],
        _doc("Workout count by WHOOP sport_name, most frequent first ('unknown' without one)."),
    ]


class TrendsOutput(_Output):
    """get_trends: averages, ranges and direction of change over the last N days."""

    window_days: Annotated[int, _doc("Length of the window, days.")]
    how_to_read: Annotated[str, _doc(HOW_TO_READ)]
    recovery: RecoveryTrends
    sleep: SleepTrends
    cycles: CycleTrends
    workouts: WorkoutTrends


# ---------------------------------------------------------------------------
# get_strain_vs_next_night
# ---------------------------------------------------------------------------

_AVG_STRAIN = "Average day strain, WHOOP's 0-21 strain scale"
_NIGHT_HOURS = "Average hours asleep in the main sleep after the day, hours"
_NIGHT_PERFORMANCE = "Average sleep performance of that sleep, percent"
_MORNING_RECOVERY = "Average recovery score the next morning, percent"
_MORNING_HRV = "Average HRV (RMSSD) the next morning, milliseconds"


def _group(what: str) -> Any:
    return _doc(
        f"{what}, rounded to 0.1. Null when no day in the group has it. Left out when the "
        "result is a message instead of numbers."
    )


def _difference(what: str) -> Any:
    return _doc(
        f"{what}: high-strain average minus lower-strain average, rounded to 0.1. Null when "
        "either group lacks it."
    )


@with_config(_STRICT_KEYS)
class StrainGroup(TypedDict):
    """One group of paired days and its averages."""

    days: Annotated[int, _doc("Paired days in this group.")]
    avg_strain: NotRequired[Annotated[Number | None, _group(_AVG_STRAIN)]]
    next_night_hours_asleep: NotRequired[Annotated[Number | None, _group(_NIGHT_HOURS)]]
    next_night_sleep_performance_percentage: NotRequired[
        Annotated[Number | None, _group(_NIGHT_PERFORMANCE)]
    ]
    next_morning_recovery_score: NotRequired[
        Annotated[Number | None, _group(_MORNING_RECOVERY)]
    ]
    next_morning_hrv_rmssd_milli: NotRequired[Annotated[Number | None, _group(_MORNING_HRV)]]


@with_config(_STRICT_KEYS)
class StrainDifference(TypedDict):
    """High-strain group minus lower-strain group, in each metric's unit."""

    avg_strain: Annotated[Number | None, _difference("Day strain")]
    next_night_hours_asleep: Annotated[Number | None, _difference("Hours asleep")]
    next_night_sleep_performance_percentage: Annotated[
        Number | None, _difference("Sleep performance, percentage points")
    ]
    next_morning_recovery_score: Annotated[
        Number | None, _difference("Recovery score, percentage points")
    ]
    next_morning_hrv_rmssd_milli: Annotated[Number | None, _difference("HRV, milliseconds")]


class StrainOutput(_Output):
    """get_strain_vs_next_night: nights and mornings after high-strain days versus the rest."""

    window_days: Annotated[int, _doc("Length of the window, days.")]
    paired_days: Annotated[
        int, _doc("Scored days paired with the main sleep or recovery that followed.")
    ]
    split_rule: Annotated[str, _doc("How days were split into high and lower strain.")]
    high_strain_cutoff: Annotated[
        Number,
        _doc("Day strain (WHOOP's 0-21 scale) from which a day counts as high strain, rounded."),
    ]
    high_strain: Annotated[StrainGroup, _doc("Days at or above the cutoff.")]
    lower_strain: Annotated[StrainGroup, _doc("Days below the cutoff.")]
    difference_high_minus_lower: Annotated[
        StrainDifference | None,
        _doc("High-strain minus lower-strain averages; null when there is a message."),
    ]
    message: Annotated[str | None, _doc(MESSAGE)]
    how_to_read: Annotated[str, _doc(HOW_TO_READ)]


# ---------------------------------------------------------------------------
# get_weekly_summary
# ---------------------------------------------------------------------------


def _week_avg(what: str) -> Any:
    return _doc(f"{what}, rounded to 0.1. Null when the week has no such data.")


@with_config(_STRICT_KEYS)
class WeekRow(TypedDict):
    """One ISO week (Monday to Sunday, UTC)."""

    week_start: Annotated[str, _doc("The Monday that starts the week, YYYY-MM-DD.", **DATE)]
    iso_week: Annotated[str, _doc("ISO week, like 2026-W03.")]
    days_with_data: Annotated[
        int, _doc("Days with any scored recovery, main sleep or cycle (0-7).")
    ]
    avg_recovery_score: Annotated[Number | None, _week_avg("Average recovery score, percent")]
    avg_hrv_rmssd_milli: Annotated[Number | None, _week_avg("Average HRV (RMSSD), milliseconds")]
    avg_resting_heart_rate: Annotated[
        Number | None, _week_avg("Average resting heart rate, beats per minute")
    ]
    avg_hours_asleep: Annotated[Number | None, _week_avg("Average hours asleep per main sleep")]
    avg_sleep_performance_percentage: Annotated[
        Number | None, _week_avg("Average sleep performance, percent")
    ]
    avg_day_strain: Annotated[
        Number | None, _week_avg("Average day strain, WHOOP's 0-21 strain scale")
    ]
    total_day_strain: Annotated[Number | None, _week_avg("Sum of the week's day strains")]
    workout_count: Annotated[int, _doc("Scored workouts that started in the week.")]


class WeeklyOutput(_Output):
    """get_weekly_summary: one row per ISO week, oldest first."""

    weeks: Annotated[int, _doc("Number of rows.")]
    how_to_read: Annotated[str, _doc(HOW_TO_READ)]
    rows: Annotated[list[WeekRow], _doc("One row per week, oldest first.")]


# ---------------------------------------------------------------------------
# get_sleep_debt
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class SleepDebtSummary(TypedDict):
    """Totals and averages over the nights with complete data, in hours."""

    total_hours_short: Annotated[
        Number,
        _doc("Sum of hours_short_without_debt over the nights, hours; positive means too little."),
    ]
    avg_hours_short: Annotated[Number, _doc("Average hours_short_without_debt per night, hours.")]
    avg_hours_needed_without_debt: Annotated[
        Number, _doc("Average sleep need without the sleep-debt part, hours.")
    ]
    avg_hours_asleep: Annotated[Number, _doc("Average hours asleep per night, hours.")]
    nights_meeting_whoop_need: Annotated[
        int, _doc("Nights with hours asleep at or above WHOOP's full sleep need.")
    ]
    sleep_debt_before_window_hours: Annotated[
        Number, _doc("Sleep debt WHOOP carried into the first night, hours.")
    ]


@with_config(_STRICT_KEYS)
class NeedBreakdown(TypedDict):
    """The newest night's WHOOP sleep need split into its parts, in hours."""

    woke_on: Annotated[str | None, _doc(WOKE_ON, **DATE)]
    baseline: Annotated[Number, _doc("Baseline sleep need, hours.")]
    from_sleep_debt: Annotated[Number, _doc("Sleep debt going into that sleep, hours.")]
    from_recent_strain: Annotated[Number, _doc("Extra need from recent strain, hours.")]
    from_recent_nap: Annotated[Number, _doc("Credit for recent naps, hours (zero or negative).")]
    total: Annotated[Number, _doc("WHOOP's full sleep need, the sum of the parts, hours.")]


def _night_hours(what: str) -> Any:
    return _doc(f"{what}, hours, rounded to 0.01. Null when the record lacks the data.")


@with_config(_STRICT_KEYS)
class SleepDebtNight(TypedDict):
    """One main sleep."""

    sleep_id: Annotated[str | None, _doc("WHOOP sleep id (UUID).")]
    woke_on: Annotated[str | None, _doc(WOKE_ON, **DATE)]
    hours_needed_whoop: Annotated[
        Number | None, _night_hours("WHOOP's full sleep need for the night, sleep debt included")
    ]
    hours_asleep: Annotated[Number | None, _night_hours("Light + deep (SWS) + REM sleep")]
    hours_short_of_whoop_need: Annotated[
        Number | None,
        _night_hours("hours_needed_whoop minus hours_asleep; for this night only, not to add up"),
    ]
    hours_needed_without_debt: Annotated[
        Number | None, _night_hours("Sleep need without the sleep-debt part")
    ]
    hours_short_without_debt: Annotated[
        Number | None, _night_hours("hours_needed_without_debt minus hours_asleep")
    ]
    sleep_performance_percentage: Annotated[
        Number | None, _doc("WHOOP's sleep performance for the night, percent.")
    ]


class SleepDebtOutput(_Output):
    """get_sleep_debt: sleep need versus hours asleep, night by night, in hours."""

    nights_requested: Annotated[int, _doc("Main sleeps asked for.")]
    nights_with_data: Annotated[
        int, _doc("Main sleeps with both a sleep need and sleep stage totals.")
    ]
    summary: Annotated[SleepDebtSummary | None, _doc("Null when there is a message.")]
    latest_need_breakdown_hours: Annotated[
        NeedBreakdown | None, _doc("Null when there is a message.")
    ]
    nights: Annotated[
        list[SleepDebtNight], _doc("One row per main sleep, oldest first; empty with a message.")
    ]
    message: Annotated[str | None, _doc(MESSAGE)]
    how_to_read: Annotated[str, _doc(HOW_TO_READ)]


# ---------------------------------------------------------------------------
# get_baseline_check
# ---------------------------------------------------------------------------

Status = Literal[
    "above_usual_range",
    "below_usual_range",
    "within_usual_range",
    "not_enough_history",
    "no_latest_value",
]
MetricName = Literal[
    "recovery_score",
    "hrv_rmssd_milli",
    "resting_heart_rate",
    "spo2_percentage",
    "skin_temp_celsius",
]


@with_config(_STRICT_KEYS)
class LatestRecovery(TypedDict):
    """The newest scored recovery, as WHOOP returned it."""

    created_at: Annotated[str, _doc("When WHOOP created the recovery, ISO 8601 UTC.")]
    cycle_id: Annotated[int | None, _doc("WHOOP cycle id the recovery belongs to.")]
    user_calibrating: Annotated[
        bool | None, _doc("True while WHOOP is still calibrating for the user.")
    ]


@with_config(_STRICT_KEYS)
class MetricComparison(TypedDict):
    """The latest value of one metric against its baseline. Values are in `unit`."""

    unit: Annotated[
        Literal["percent", "milliseconds", "beats per minute", "degrees Celsius"],
        _doc("Unit of latest, baseline_avg, baseline_sd, min_sd, sd_used and usual_range."),
    ]
    latest: Annotated[Number | None, _doc("Latest value, rounded to 0.01; null if missing.")]
    baseline_days_with_data: Annotated[int, _doc("Baseline days that have this metric.")]
    baseline_avg: Annotated[
        Number | None, _doc("Baseline average, rounded to 0.01; null unless compared.")
    ]
    baseline_sd: Annotated[
        Number | None,
        _doc("Baseline sample standard deviation, rounded to 0.01; null unless compared."),
    ]
    min_sd: Annotated[Number, _doc("Smallest standard deviation used for this metric.")]
    sd_used: Annotated[
        Number | None, _doc("The larger of baseline_sd and min_sd; null unless compared.")
    ]
    usual_range: Annotated[
        list[Number] | None,
        Field(
            description="[low, high]: baseline_avg minus and plus 1.5 times sd_used; null "
            "unless compared.",
            min_length=2,
            max_length=2,
        ),
    ]
    sd_from_baseline: Annotated[
        Number | None,
        _doc(
            "(latest - baseline_avg) / sd_used, rounded to 0.01; negative means lower. Null "
            "unless compared."
        ),
    ]
    status: Annotated[Status, _doc("Where the latest value falls.")]


@with_config(_STRICT_KEYS)
class BaselineMetrics(TypedDict):
    """One comparison per metric; empty when there is no scored recovery."""

    recovery_score: NotRequired[Annotated[MetricComparison, _doc("Recovery score, percent.")]]
    hrv_rmssd_milli: NotRequired[
        Annotated[MetricComparison, _doc("Heart rate variability (RMSSD), milliseconds.")]
    ]
    resting_heart_rate: NotRequired[
        Annotated[MetricComparison, _doc("Resting heart rate, beats per minute.")]
    ]
    spo2_percentage: NotRequired[
        Annotated[MetricComparison, _doc("Blood oxygen saturation (SpO2), percent.")]
    ]
    skin_temp_celsius: NotRequired[
        Annotated[MetricComparison, _doc("Skin temperature, degrees Celsius.")]
    ]


class BaselineOutput(_Output):
    """get_baseline_check: the latest recovery against the user's own recent baseline."""

    baseline_days: Annotated[int, _doc("Days of history before the latest recovery.")]
    latest: Annotated[
        LatestRecovery | None, _doc("The recovery compared; null when there is none.")
    ]
    metrics: BaselineMetrics
    outside_usual_range: Annotated[
        list[MetricName], _doc("Metrics whose status is above or below the usual range.")
    ]
    caveat: Annotated[
        str | None, _doc("Set when WHOOP marks the latest recovery as calibrating; else null.")
    ]
    message: Annotated[str | None, _doc(MESSAGE)]
    how_to_read: Annotated[str, _doc(HOW_TO_READ)]


# ---------------------------------------------------------------------------
# get_sleep_timing
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class ClockSpread(TypedDict):
    """Average and spread of a local clock time (24-hour HH:MM)."""

    avg: Annotated[str, _doc("Average clock time, HH:MM.", **CLOCK)]
    spread_minutes: Annotated[int, _doc("Standard deviation from the average, minutes.")]
    earliest: Annotated[str, _doc("Time furthest before the average, HH:MM.", **CLOCK)]
    latest: Annotated[str, _doc("Time furthest after the average, HH:MM.", **CLOCK)]
    range_minutes: Annotated[int, _doc("Minutes from earliest to latest.")]


@with_config(_STRICT_KEYS)
class TimingNight(TypedDict):
    """One main sleep, in local time."""

    woke_on: Annotated[str, _doc("Local date the sleep ended, YYYY-MM-DD.", **DATE)]
    sleep_start: Annotated[str, _doc("Local start time, HH:MM.", **CLOCK)]
    sleep_end: Annotated[str, _doc("Local end time, HH:MM.", **CLOCK)]
    timezone_offset: Annotated[
        str,
        _doc("The record's UTC offset (like -05:00), or 'UTC (no usable offset)'."),
    ]


def _spread(what: str) -> Any:
    return _doc(
        f"{what}. Null when there is a message, or when the times are spread evenly around "
        "the clock."
    )


class SleepTimingOutput(_Output):
    """get_sleep_timing: how regular sleep start and end times are, in local clock time."""

    nights_requested: Annotated[int, _doc("Main sleeps asked for.")]
    nights_with_data: Annotated[int, _doc("Main sleeps with a start and end time.")]
    nights_in_utc: Annotated[int, _doc("Nights shown in UTC for lack of a usable offset.")]
    sleep_start: Annotated[ClockSpread | None, _spread("When main sleeps started")]
    sleep_end: Annotated[ClockSpread | None, _spread("When main sleeps ended")]
    nights: Annotated[
        list[TimingNight], _doc("One row per main sleep, oldest first; empty with a message.")
    ]
    message: Annotated[str | None, _doc(MESSAGE)]
    how_to_read: Annotated[str, _doc(HOW_TO_READ)]


# ---------------------------------------------------------------------------
# get_today
# ---------------------------------------------------------------------------


def _record(what: str) -> Any:
    return _doc(
        f"The newest {what} from the last 2 days, as the WHOOP API returns it, or null when "
        "there is none. Left out when the lookup failed."
    )


def _error(what: str) -> Any:
    return _doc(f"Why the {what} lookup failed. Present only then.")


@with_config(_STRICT_KEYS)
class TodayResult(TypedDict, total=False):
    current_cycle: Annotated[dict[str, Any] | None, _record("cycle (strain so far)")]
    current_cycle_error: Annotated[str, _error("cycle")]
    latest_recovery: Annotated[dict[str, Any] | None, _record("recovery")]
    latest_recovery_error: Annotated[str, _error("recovery")]
    last_sleep: Annotated[dict[str, Any] | None, _record("sleep (nap or main sleep)")]
    last_sleep_error: Annotated[str, _error("sleep")]


class TodayOutput(RootModel[TodayResult]):
    """get_today: the current cycle, latest recovery and last sleep."""
