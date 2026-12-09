"""Typed results of the summary tools, so MCP clients get an outputSchema and structuredContent.

FastMCP builds a tool's outputSchema from its return annotation. Each summary tool returns one
of the *Output models below, validated from the dict that whoop_mcp/summary.py (or get_today in
tools.py) builds. The models match those dicts key for key: the keys are declared in the order
summary.py writes them, keys that are sometimes left out are NotRequired, and numbers keep their
own int or float type (Number). So the JSON text of a result is the same as before the types were
added, and structuredContent holds the same object. Extra keys are forbidden, so a key added in
summary.py but not here fails the tests instead of going missing.

The schemas are kept small, because many clients put every tool's outputSchema into the model's
context in every session, and the summary tools exist to save context. The tool descriptions and
each result's how_to_read already explain what the numbers mean, so a schema gives types and
units only: a field's description is its unit or a few words, a field whose name says it all
has none, and an object whose fields aren't all described says what they hold. _output_schema()
then writes what pydantic generates more briefly, with the same meaning: no titles, no
`"additionalProperties": true` (the default), {"type": ["number", "null"]} for a nullable
number, each object used once written in place and each one used more than once in $defs.
The keys, types, required lists and `"additionalProperties": false` all stay.

Nested objects are TypedDicts, from typing_extensions because pydantic needs that on Python 3.11.
"""
from __future__ import annotations

from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, RootModel, WithJsonSchema, with_config
from typing_extensions import NotRequired, TypedDict

_STRICT_KEYS = ConfigDict(extra="forbid")
_NULL = {"type": "null"}
_DEFS = "#/$defs/"


def _without_null(branches: Any) -> Any:
    """The other branch of an anyOf that is [schema, {"type": "null"}] in either order."""
    if isinstance(branches, list) and len(branches) == 2 and _NULL in branches:
        return branches[1] if branches[0] == _NULL else branches[0]
    return None


def _compact(schema: dict[str, Any]) -> dict[str, Any]:
    """The schema without titles or `"additionalProperties": true`, and nullable scalars as a
    type list: {"anyOf": [{"type": "number"}, {"type": "null"}]} becomes
    {"type": ["number", "null"]}."""
    out: dict[str, Any] = {}
    for key, value in schema.items():
        if key == "title" or (key == "additionalProperties" and value is True):
            continue
        if key in ("properties", "$defs"):
            value = {name: _compact(sub) for name, sub in value.items()}
        elif key in ("items", "additionalProperties") and isinstance(value, dict):
            value = _compact(value)
        elif key == "anyOf":
            value = [_compact(sub) for sub in value]
        out[key] = value
    other = _without_null(out.get("anyOf"))
    if isinstance(other, dict) and isinstance(other.get("type"), str) and "enum" not in other:
        rest = {key: value for key, value in out.items() if key != "anyOf"}
        return {**other, "type": [other["type"], "null"], **rest}
    return out


def _ref(node: Any) -> tuple[str, bool] | None:
    """(definition name, nullable) for {"$ref": ...} or {"anyOf": [{"$ref": ...}, null]}."""
    if not isinstance(node, dict):
        return None
    other = _without_null(node.get("anyOf"))
    if isinstance(other, dict) and set(other) == {"$ref"}:
        node, nullable = other, True
    else:
        nullable = False
    ref = node.get("$ref")
    if isinstance(ref, str) and ref.startswith(_DEFS):
        return ref.removeprefix(_DEFS), nullable
    return None


def _output_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """The schema FastMCP lists for an output model: pydantic's, written more briefly.

    After _compact(), each definition used once is written in place (also the definition that
    a RootModel's root points to). One used more than once stays in $defs, and when every use
    allows null, the definition allows null and each use is a plain $ref.
    """
    schema = _compact(schema)
    defs: dict[str, Any] = schema.pop("$defs", {})
    uses: dict[str, list[bool]] = {name: [] for name in defs}

    def count(node: Any) -> None:
        target = _ref(node)
        if target:
            uses[target[0]].append(target[1])
        elif isinstance(node, dict):
            for value in node.values():
                count(value)
        elif isinstance(node, list):
            for value in node:
                count(value)

    def rebuild(node: Any) -> Any:
        if isinstance(node, list):
            return [rebuild(value) for value in node]
        if not isinstance(node, dict):
            return node
        target = _ref(node)
        if target is None:
            return {key: rebuild(value) for key, value in node.items()}
        name, nullable = target
        rest = {key: value for key, value in node.items() if key not in ("$ref", "anyOf")}
        if len(uses[name]) > 1:
            return {"$ref": _DEFS + name, **rest} if all(uses[name]) else node
        body = rebuild(defs[name])
        if nullable:
            body["type"] = [body["type"], "null"]
        return {**body, **rest}

    count(schema)
    count(defs)
    shared: dict[str, Any] = {}
    for name, definition in defs.items():
        if len(uses[name]) > 1:
            shared[name] = rebuild(definition)
            if all(uses[name]):
                shared[name]["type"] = [shared[name]["type"], "null"]
    schema = rebuild(schema)
    return {**schema, "$defs": shared} if shared else schema


class _Output(BaseModel):
    """A tool result: exactly the declared keys, in the declared order."""

    model_config = _STRICT_KEYS

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return _output_schema(super().model_json_schema(*args, **kwargs))


# int or float, kept as it came (a float field would turn 30 into 30.0 in the JSON text).
# JSON Schema's "number" covers both.
Number = Annotated[int | float, WithJsonSchema({"type": "number"})]


def _doc(text: str) -> Any:
    return Field(description=text)


DATE = Field(json_schema_extra={"format": "date"})
CLOCK = Field(json_schema_extra={"pattern": r"^\d{2}:\d{2}$"})

PERCENT = _doc("%")
MS = _doc("ms")
BPM = _doc("bpm")
STRAIN = _doc("0-21")

# A class docstring becomes the object's description in the schema, so a TypedDict whose fields
# are all described has none.

# ---------------------------------------------------------------------------
# get_trends
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class Stats(TypedDict):
    """In the metric's unit."""

    avg: Number
    min: Number
    max: Number
    days_with_data: int
    change: Annotated[Number | None, _doc("Null under 4 values")]


@with_config(_STRICT_KEYS)
class RecoveryTrends(TypedDict):
    recovery_score: Annotated[Stats | None, PERCENT]
    hrv_rmssd_milli: Annotated[Stats | None, MS]
    resting_heart_rate: Annotated[Stats | None, BPM]
    green_days: Annotated[int, _doc("Score 67+")]
    yellow_days: Annotated[int, _doc("34 to <67")]
    red_days: Annotated[int, _doc("<34")]


@with_config(_STRICT_KEYS)
class SleepTrends(TypedDict):
    """Main sleeps."""

    hours_asleep: Stats | None
    sleep_performance_percentage: Stats | None
    sleep_efficiency_percentage: Stats | None
    sleep_consistency_percentage: Stats | None
    respiratory_rate: Annotated[Stats | None, _doc("breaths/min")]


@with_config(_STRICT_KEYS)
class CycleTrends(TypedDict):
    day_strain: Annotated[Stats | None, STRAIN]
    kilojoule: Annotated[Stats | None, _doc("kJ")]


@with_config(_STRICT_KEYS)
class WorkoutTrends(TypedDict):
    """Scored workouts."""

    count: int
    strain: Annotated[Stats | None, STRAIN]
    by_sport: dict[str, int]


class TrendsOutput(_Output):
    """Per-metric stats over the window."""

    window_days: int
    how_to_read: str
    recovery: RecoveryTrends
    sleep: SleepTrends
    cycles: CycleTrends
    workouts: WorkoutTrends


# ---------------------------------------------------------------------------
# get_strain_vs_next_night
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class StrainGroup(TypedDict):
    """Averages; only days when there is a message."""

    days: int
    avg_strain: NotRequired[Annotated[Number | None, STRAIN]]
    next_night_hours_asleep: NotRequired[Number | None]
    next_night_sleep_performance_percentage: NotRequired[Number | None]
    next_morning_recovery_score: NotRequired[Annotated[Number | None, PERCENT]]
    next_morning_hrv_rmssd_milli: NotRequired[Number | None]


@with_config(_STRICT_KEYS)
class StrainDifference(TypedDict):
    """High minus lower group's avg."""

    avg_strain: Number | None
    next_night_hours_asleep: Number | None
    next_night_sleep_performance_percentage: Number | None
    next_morning_recovery_score: Number | None
    next_morning_hrv_rmssd_milli: Number | None


class StrainOutput(_Output):
    """High-strain days vs the rest."""

    window_days: int
    paired_days: int
    split_rule: str
    high_strain_cutoff: Number
    high_strain: StrainGroup
    lower_strain: StrainGroup
    difference_high_minus_lower: StrainDifference | None
    message: str | None
    how_to_read: str


# ---------------------------------------------------------------------------
# get_weekly_summary
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class WeekRow(TypedDict):
    """One ISO week."""

    week_start: Annotated[str, DATE]
    iso_week: str
    days_with_data: int
    avg_recovery_score: Annotated[Number | None, PERCENT]
    avg_hrv_rmssd_milli: Number | None
    avg_resting_heart_rate: Annotated[Number | None, BPM]
    avg_hours_asleep: Number | None
    avg_sleep_performance_percentage: Number | None
    avg_day_strain: Annotated[Number | None, STRAIN]
    total_day_strain: Number | None
    workout_count: int


class WeeklyOutput(_Output):
    """One row per ISO week, oldest first."""

    weeks: int
    how_to_read: str
    rows: list[WeekRow]


# ---------------------------------------------------------------------------
# get_sleep_debt
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class SleepDebtSummary(TypedDict):
    """In hours."""

    total_hours_short: Number
    avg_hours_short: Number
    avg_hours_needed_without_debt: Number
    avg_hours_asleep: Number
    nights_meeting_whoop_need: int
    sleep_debt_before_window_hours: Number


@with_config(_STRICT_KEYS)
class NeedBreakdown(TypedDict):
    """Newest night's need, in hours."""

    woke_on: Annotated[str | None, DATE]
    baseline: Number
    from_sleep_debt: Number
    from_recent_strain: Number
    from_recent_nap: Number
    total: Number


@with_config(_STRICT_KEYS)
class SleepDebtNight(TypedDict):
    """In hours."""

    sleep_id: str | None
    woke_on: Annotated[str | None, DATE]
    hours_needed_whoop: Number | None
    hours_asleep: Number | None
    hours_short_of_whoop_need: Number | None
    hours_needed_without_debt: Number | None
    hours_short_without_debt: Number | None
    sleep_performance_percentage: Number | None


class SleepDebtOutput(_Output):
    """Sleep need vs hours asleep, per night."""

    nights_requested: int
    nights_with_data: int
    summary: SleepDebtSummary | None
    latest_need_breakdown_hours: NeedBreakdown | None
    nights: list[SleepDebtNight]
    message: str | None
    how_to_read: str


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
    """From the WHOOP record."""

    created_at: str
    cycle_id: int | None
    user_calibrating: bool | None


@with_config(_STRICT_KEYS)
class Metric(TypedDict):
    """In `unit`; null unless compared."""

    unit: Literal["percent", "milliseconds", "beats per minute", "degrees Celsius"]
    latest: Number | None
    baseline_days_with_data: int
    baseline_avg: Number | None
    baseline_sd: Number | None
    min_sd: Number
    sd_used: Number | None
    usual_range: Annotated[list[Number] | None, Field(min_length=2, max_length=2)]
    sd_from_baseline: Number | None
    status: Status


@with_config(_STRICT_KEYS)
class BaselineMetrics(TypedDict):
    recovery_score: NotRequired[Metric]
    hrv_rmssd_milli: NotRequired[Metric]
    resting_heart_rate: NotRequired[Metric]
    spo2_percentage: NotRequired[Metric]
    skin_temp_celsius: NotRequired[Metric]


class BaselineOutput(_Output):
    """Latest recovery vs own baseline."""

    baseline_days: int
    latest: LatestRecovery | None
    metrics: BaselineMetrics
    outside_usual_range: list[MetricName]
    caveat: str | None
    message: str | None
    how_to_read: str


# ---------------------------------------------------------------------------
# get_sleep_timing
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class Clock(TypedDict):
    """Null with a message or evenly spread times."""

    avg: Annotated[str, CLOCK]
    spread_minutes: int
    earliest: Annotated[str, CLOCK]
    latest: Annotated[str, CLOCK]
    range_minutes: int


@with_config(_STRICT_KEYS)
class TimingNight(TypedDict):
    """Local time."""

    woke_on: Annotated[str, DATE]
    sleep_start: Annotated[str, CLOCK]
    sleep_end: Annotated[str, CLOCK]
    timezone_offset: str


class SleepTimingOutput(_Output):
    """Sleep times, in local clock time."""

    nights_requested: int
    nights_with_data: int
    nights_in_utc: int
    sleep_start: Clock | None
    sleep_end: Clock | None
    nights: list[TimingNight]
    message: str | None
    how_to_read: str


# ---------------------------------------------------------------------------
# get_workout_breakdown
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class ZoneMinutes(TypedDict):
    """Minutes per heart rate zone."""

    zone_zero: Number
    zone_one: Number
    zone_two: Number
    zone_three: Number
    zone_four: Number
    zone_five: Number


@with_config(_STRICT_KEYS)
class WorkoutGroup(TypedDict):
    """Scored workouts; null when none has the value."""

    count: int
    total_minutes: Number | None
    avg_minutes: Number | None
    total_strain: Number | None
    avg_strain: Annotated[Number | None, STRAIN]
    total_kilojoule: Annotated[Number | None, _doc("kJ")]
    zone_minutes: ZoneMinutes | None


class WorkoutBreakdownOutput(_Output):
    """Workouts by sport, and totals."""

    window_days: int
    unscored_skipped: int
    totals: WorkoutGroup
    by_sport: dict[str, WorkoutGroup]
    message: str | None
    how_to_read: str


# ---------------------------------------------------------------------------
# get_sleep_stages
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class StageAverage(TypedDict):
    """Per night: minutes, counts, % of time in bed."""

    in_bed_minutes: Number
    light_minutes: Number
    deep_minutes: Number
    rem_minutes: Number
    awake_minutes: Number
    light_pct: Number
    deep_pct: Number
    rem_pct: Number
    awake_pct: Number
    sleep_cycles: Number | None
    disturbances: Number | None
    sleep_efficiency_percentage: Number | None


@with_config(_STRICT_KEYS)
class StageNight(TypedDict):
    """Minutes, counts, % of time in bed."""

    sleep_id: str | None
    woke_on: Annotated[str | None, DATE]
    in_bed_minutes: Number | None
    light_minutes: Number | None
    deep_minutes: Number | None
    rem_minutes: Number | None
    awake_minutes: Number | None
    light_pct: Number | None
    deep_pct: Number | None
    rem_pct: Number | None
    awake_pct: Number | None
    sleep_cycles: Number | None
    disturbances: Number | None
    sleep_efficiency_percentage: Number | None


class SleepStagesOutput(_Output):
    """Time in each sleep stage, per night."""

    nights_requested: int
    nights_with_data: int
    unscored_skipped: int
    naps_left_out: int
    average: StageAverage | None
    nights: list[StageNight]
    message: str | None
    how_to_read: str


# ---------------------------------------------------------------------------
# get_today
# ---------------------------------------------------------------------------


@with_config(_STRICT_KEYS)
class TodayResult(TypedDict, total=False):
    current_cycle: dict[str, Any] | None
    current_cycle_error: str
    latest_recovery: dict[str, Any] | None
    latest_recovery_error: str
    last_sleep: dict[str, Any] | None
    last_sleep_error: str


class TodayOutput(RootModel[TodayResult]):
    """Newest records of the last 2 days, or why a lookup failed."""

    @classmethod
    def model_json_schema(cls, *args: Any, **kwargs: Any) -> dict[str, Any]:
        return _output_schema(super().model_json_schema(*args, **kwargs))
