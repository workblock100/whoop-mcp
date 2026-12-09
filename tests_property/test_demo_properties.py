"""Property tests for demo mode (whoop_mcp/demo.py).

For Hypothesis-chosen values of WHOOP_MCP_DEMO_NOW (half of them a moment just after a sample
record appears), date windows, page sizes and tool arguments:

- the same moment gives the same sample data, however WHOOP_MCP_DEMO_NOW writes it, and a
  record never changes once it is visible, except that the cycle in progress grows;
- every record has the fields of a WHOOP v2 record, numbers in the ranges of the records
  test_summary_properties.py generates, a start before its end, nothing created or updated
  after now, and durations in milliseconds and energy in kilojoules that add up;
- following next_token over any window, with any page size, returns every record that meets
  the window exactly once, newest first, in full pages;
- every tool, with any argument it allows, answers with structured content that validates
  against the outputSchema it lists, and its result ends with the sample-data notice;
- a days, weeks, nights or baseline_days value outside the tool's range is refused with an
  error that names the tool, the argument and the range, instead of being clamped.

Like the rest of tests_property/, these need Hypothesis:

    python -m pip install -r requirements.txt hypothesis
    python -m unittest discover -s tests_property -v
"""
from __future__ import annotations

import asyncio
import json
import re
import unittest
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from typing import Any

import jsonschema

# Imported for what it does on import: it registers and loads the Hypothesis profiles.
import test_summary_properties  # noqa: F401
from hypothesis import given, settings
from hypothesis import strategies as st
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, TextContent

from whoop_mcp import demo
from whoop_mcp.client import MAX_PAGE_SIZE
from whoop_mcp.demo import (
    CYCLE_PATH,
    DEFAULT_PAGE_SIZE,
    DEMO_DAYS,
    DEMO_NOTICE,
    DEMO_NOW_ENV,
    DEMO_USER_ID,
    RECOVERY_PATH,
    SLEEP_PATH,
    WORKOUT_PATH,
    DemoData,
    DemoWhoopClient,
    build_demo_data,
    build_demo_server,
    demo_now,
    pinned_tool_clock,
    with_demo_notice,
)

UTC = timezone.utc
LIST_PATHS = (CYCLE_PATH, SLEEP_PATH, RECOVERY_PATH, WORKOUT_PATH)
DAY_MS = 86_400_000
# Offsets to write WHOOP_MCP_DEMO_NOW in: UTC, the fictional person's -05:00, and others.
ZONES = st.sampled_from([timezone(timedelta(minutes=m)) for m in (0, -300, 330, 525, 840, -660)])

STAMP = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")  # WHOOP's: UTC, milliseconds, Z
OFFSET = re.compile(r"[+-]\d\d:\d\d")
SCORE_STATES = {"SCORED", "PENDING_SCORE", "UNSCORABLE"}

# The fields every record of each kind carries, as in tests/test_demo.py (from WHOOP's API v2
# reference at developer.whoop.com/api).
CYCLE_KEYS = {"id", "user_id", "created_at", "updated_at", "start", "end", "timezone_offset",
              "score_state"}
CYCLE_SCORE_KEYS = {"strain", "kilojoule", "average_heart_rate", "max_heart_rate"}
SLEEP_KEYS = {"id", "cycle_id", "user_id", "created_at", "updated_at", "start", "end",
              "timezone_offset", "nap", "score_state"}
STAGE_PARTS = ("total_awake_time_milli", "total_no_data_time_milli",
               "total_light_sleep_time_milli", "total_slow_wave_sleep_time_milli",
               "total_rem_sleep_time_milli")
ASLEEP_PARTS = STAGE_PARTS[2:]
RECOVERY_KEYS = {"cycle_id", "sleep_id", "user_id", "created_at", "updated_at", "score_state"}
WORKOUT_KEYS = {"id", "user_id", "created_at", "updated_at", "start", "end", "timezone_offset",
                "sport_name", "score_state"}
WORKOUT_SCORE_KEYS = {"strain", "average_heart_rate", "max_heart_rate", "kilojoule",
                      "percent_recorded", "zone_durations"}
WORKOUT_SCORE_OPTIONAL = {"distance_meter", "altitude_gain_meter", "altitude_change_meter"}
ZONE_KEYS = {f"zone_{n}_milli" for n in ("zero", "one", "two", "three", "four", "five")}


def parse(stamp: str) -> datetime:
    return datetime.fromisoformat(stamp.replace("Z", "+00:00"))


def whoop_stamp(moment: datetime) -> str:
    moment = moment.astimezone(UTC)
    return moment.strftime("%Y-%m-%dT%H:%M:%S.") + f"{moment.microsecond // 1000:03d}Z"


def records(data: DemoData, path: str) -> list[dict[str, Any]]:
    return [record for _, _, record in data.collection(path) or []]


def key(record: dict[str, Any]) -> Any:
    """What tells records of one kind apart: the id, or a recovery's cycle_id."""
    return record["id"] if "id" in record else record["cycle_id"]


def spans(data: DemoData, path: str) -> list[tuple[dict[str, Any], datetime, datetime | None]]:
    """Each record with the time span WHOOP filters and sorts it by, read from the records.

    A recovery has no start or end of its own; WHOOP sorts recoveries by the start of their
    sleep, so a recovery takes its sleep's span.
    """
    if path == RECOVERY_PATH:
        sleeps = {s["id"]: s for s in records(data, SLEEP_PATH)}
        return [
            (r, parse(sleeps[r["sleep_id"]]["start"]), parse(sleeps[r["sleep_id"]]["end"]))
            for r in records(data, path)
        ]
    return [
        (r, parse(r["start"]), parse(r["end"]) if r["end"] is not None else None)
        for r in records(data, path)
    ]


def forget_cached_days() -> None:
    """Empty demo.py's per-date caches, so the next build works out every number again."""
    for value in vars(demo).values():
        if callable(getattr(value, "cache_clear", None)):
            value.cache_clear()


async def follow(
    client: DemoWhoopClient, path: str, params: dict[str, Any]
) -> list[dict[str, Any]]:
    """Every page of a collection, following next_token until it runs out."""
    pages: list[dict[str, Any]] = []
    token = None
    while True:
        page = await client.request(path, {**params, "nextToken": token})
        pages.append(page)
        token = page["next_token"]
        if token is None:
            return pages
        if len(pages) > 1000:
            raise AssertionError(f"next_token never ran out on {path}")


@st.composite
def moments(draw: Any) -> datetime:
    """An aware date-time this century. Half the time it is within 150 seconds after a sample
    record appears, when the record's own updated_at is close to now."""
    moment = draw(
        st.datetimes(min_value=datetime(2000, 1, 1), max_value=datetime(2099, 12, 31),
                     timezones=ZONES)
    )
    if draw(st.booleans()):
        data = build_demo_data(moment)
        record = draw(st.sampled_from([r for path in LIST_PATHS for r in records(data, path)]))
        after = timedelta(milliseconds=draw(st.integers(0, 150_000)))
        moment = (parse(record["created_at"]) + after).astimezone(draw(ZONES))
    return moment


class DemoDataProperties(unittest.TestCase):
    def number(self, value: Any, low: float, high: float, integer: bool = False) -> None:
        kinds: tuple[type, ...] = (int,) if integer else (int, float)
        self.assertIsInstance(value, kinds)
        self.assertNotIsInstance(value, bool)
        self.assertTrue(low <= value <= high, (value, low, high))

    def check_common(
        self, record: dict[str, Any], keys: set[str], now: datetime
    ) -> tuple[datetime | None, datetime | None]:
        """The fields every record has; returns its start and end."""
        self.assertLessEqual(keys, set(record))
        self.assertEqual(record["user_id"], DEMO_USER_ID)
        for name in ("created_at", "updated_at", "start", "end"):
            if record.get(name) is not None:
                self.assertRegex(record[name], STAMP)
        created, updated = parse(record["created_at"]), parse(record["updated_at"])
        self.assertTrue(created <= updated <= now, (record["created_at"], record["updated_at"]))
        if "timezone_offset" in keys:
            self.assertRegex(record["timezone_offset"], OFFSET)
        self.assertIn(record["score_state"], SCORE_STATES)
        self.assertEqual("score" in record, record["score_state"] == "SCORED")
        start = parse(record["start"]) if "start" in record else None
        end = parse(record["end"]) if record.get("end") is not None else None
        if start is not None and end is not None:
            self.assertLess(start, end)
        return start, end

    def check_records(self, moment: datetime) -> None:
        now = moment.astimezone(UTC)
        data = DemoWhoopClient(moment).data()
        cycles, sleeps, recoveries, workouts = (records(data, path) for path in LIST_PATHS)
        self.assertGreaterEqual(len(cycles), DEMO_DAYS - 1)

        # Cycles: a chain, newest first, where each one ends as the next starts.
        self.assertIsNone(cycles[0]["end"])
        for newer, older in zip(cycles, cycles[1:], strict=False):
            self.assertEqual(older["end"], newer["start"])
            self.assertLess(older["id"], newer["id"])
        cycle_spans: dict[int, tuple[datetime | None, datetime | None]] = {}
        for cycle in cycles:
            cycle_spans[cycle["id"]] = self.check_common(cycle, CYCLE_KEYS, now)
            self.assertIsInstance(cycle["id"], int)
            score = cycle["score"]
            self.assertEqual(set(score), CYCLE_SCORE_KEYS)
            self.number(score["strain"], 0, 21)
            self.number(score["kilojoule"], 0, 50_000)
            self.number(score["average_heart_rate"], 25, 220, integer=True)
            self.number(score["max_heart_rate"], score["average_heart_rate"], 250, integer=True)
        by_id = {cycle["id"]: cycle for cycle in cycles}

        def owners(start: datetime, end: datetime) -> list[int]:
            """The cycles a span falls inside."""
            return [
                cycle_id for cycle_id, (c_start, c_end) in cycle_spans.items()
                if c_start is not None and c_start <= start and (c_end is None or end <= c_end)
            ]

        # Sleeps: one main sleep starts each cycle; naps fall inside one.
        activities: list[tuple[datetime, datetime]] = []
        self.assertEqual(sorted(s["cycle_id"] for s in sleeps if not s["nap"]), sorted(by_id))
        for sleep in sleeps:
            start, end = self.check_common(sleep, SLEEP_KEYS, now)
            assert start is not None and end is not None
            uuid.UUID(sleep["id"])
            self.assertIsInstance(sleep["nap"], bool)
            self.assertEqual(owners(start, end), [sleep["cycle_id"]])
            if not sleep["nap"]:
                self.assertEqual(sleep["start"], by_id[sleep["cycle_id"]]["start"])
            self.assertGreaterEqual(parse(sleep["created_at"]), end)
            activities.append((start, end))
            score = sleep["score"]
            stages = score["stage_summary"]
            for part in STAGE_PARTS:
                self.number(stages[part], 0, 16 * 3_600_000, integer=True)
            in_bed = stages["total_in_bed_time_milli"]
            self.assertEqual(in_bed, sum(stages[part] for part in STAGE_PARTS))
            self.assertEqual(in_bed, (end - start) // timedelta(milliseconds=1))
            asleep = sum(stages[part] for part in ASLEEP_PARTS)
            self.assertAlmostEqual(score["sleep_efficiency_percentage"], 100 * asleep / in_bed,
                                   delta=0.005 + 1e-9)
            self.number(stages["sleep_cycle_count"], 0, 20, integer=True)
            self.number(stages["disturbance_count"], 0, 80, integer=True)
            need = score["sleep_needed"]
            self.number(need["baseline_milli"], 1, 12 * 3_600_000, integer=True)
            self.number(need["need_from_sleep_debt_milli"], 0, 6 * 3_600_000, integer=True)
            self.number(need["need_from_recent_strain_milli"], 0, 3 * 3_600_000, integer=True)
            self.number(need["need_from_recent_nap_milli"], -3 * 3_600_000, 0, integer=True)
            self.number(score["respiratory_rate"], 5, 40)
            for name in ("sleep_performance_percentage", "sleep_consistency_percentage",
                         "sleep_efficiency_percentage"):
                self.number(score[name], 0, 100)

        # Recoveries: at most one a cycle, for its main sleep, made after waking.
        main_sleeps = {s["id"]: s for s in sleeps if not s["nap"]}
        self.assertEqual(len({r["cycle_id"] for r in recoveries}), len(recoveries))
        for recovery in recoveries:
            self.check_common(recovery, RECOVERY_KEYS, now)
            sleep = main_sleeps[recovery["sleep_id"]]
            self.assertEqual(sleep["cycle_id"], recovery["cycle_id"])
            self.assertGreaterEqual(parse(recovery["created_at"]), parse(sleep["end"]))
            score = recovery["score"]
            self.assertIsInstance(score["user_calibrating"], bool)
            self.number(score["recovery_score"], 0, 100, integer=True)
            self.number(score["resting_heart_rate"], 25, 120, integer=True)
            self.number(score["hrv_rmssd_milli"], 1, 300)
            self.number(score["spo2_percentage"], 70, 100)
            self.number(score["skin_temp_celsius"], 25, 40)

        # Workouts: inside one cycle, recorded after they end, zones adding up to the time.
        workout_kj: Counter[int] = Counter()
        for workout in workouts:
            start, end = self.check_common(workout, WORKOUT_KEYS, now)
            assert start is not None and end is not None
            uuid.UUID(workout["id"])
            self.assertTrue(workout["sport_name"])
            self.assertGreaterEqual(parse(workout["created_at"]), end)
            owner = owners(start, end)
            self.assertEqual(len(owner), 1, workout["start"])
            activities.append((start, end))
            if "score" not in workout:
                continue
            score = workout["score"]
            self.assertLessEqual(WORKOUT_SCORE_KEYS, set(score))
            self.assertLessEqual(set(score), WORKOUT_SCORE_KEYS | WORKOUT_SCORE_OPTIONAL)
            self.number(score["strain"], 0, 21)
            self.number(score["average_heart_rate"], 25, 220, integer=True)
            self.number(score["max_heart_rate"], score["average_heart_rate"], 250, integer=True)
            self.number(score["kilojoule"], 0, 20_000)
            self.number(score["percent_recorded"], 0, 100)
            seconds = (end - start).total_seconds()
            self.assertEqual(set(score["zone_durations"]), ZONE_KEYS)
            for zone in score["zone_durations"].values():
                self.number(zone, 0, seconds * 1000, integer=True)
            self.assertLess(abs(sum(score["zone_durations"].values()) - seconds * 1000), 1000)
            if "distance_meter" in score:  # meters over seconds: a human speed
                self.number(score["distance_meter"], 0, 15 * seconds)
            if "altitude_gain_meter" in score:
                self.number(score["altitude_gain_meter"], 0, 5_000)
                self.number(score["altitude_change_meter"], -5_000, 5_000)
            workout_kj[owner[0]] += score["kilojoule"]

        # No one sleeps and works out at once; a finished day burns at least its workouts.
        activities.sort()
        for earlier, later in zip(activities, activities[1:], strict=False):
            self.assertLessEqual(earlier[1], later[0])
        for cycle_id, kilojoule in workout_kj.items():
            if by_id[cycle_id]["end"] is not None:
                self.assertGreaterEqual(by_id[cycle_id]["score"]["kilojoule"], kilojoule)

    def check_same_data(self, moment: datetime, other: datetime) -> None:
        utc = moment.astimezone(UTC)
        spellings = [
            moment.isoformat(),
            utc.isoformat().replace("+00:00", "Z"),
            utc.replace(tzinfo=None).isoformat(),  # no offset means UTC
            f"  {moment.astimezone(demo.LOCAL).isoformat()} ",
        ]
        for spelling in spellings:
            read = demo_now({DEMO_NOW_ENV: spelling})
            self.assertEqual(read, utc, spelling)
            self.assertIs(read.tzinfo, UTC, spelling)
        first = DemoWhoopClient(utc).data()
        # Work out every date again, after another moment's dates, from empty caches.
        forget_cached_days()
        build_demo_data(other)
        self.assertEqual(DemoWhoopClient(moment).data(), first)

    def check_never_changes(self, moment: datetime, later: timedelta) -> None:
        early, late = build_demo_data(moment), build_demo_data(moment + later)
        oldest = late.cycles[-1][0]
        for path in LIST_PATHS:
            now_visible = {key(r): r for r in records(late, path)}
            for start, _, record in early.collection(path) or []:
                if start < oldest:  # older than the window late covers
                    self.assertNotIn(key(record), now_visible)
                    continue
                newer = now_visible[key(record)]
                if path == CYCLE_PATH and record["end"] is None:
                    # The cycle in progress: same cycle, and the day's totals only go up.
                    for name in ("id", "created_at", "start"):
                        self.assertEqual(newer[name], record[name])
                    for name in ("strain", "kilojoule", "max_heart_rate"):
                        self.assertGreaterEqual(newer["score"][name], record["score"][name])
                    continue
                self.assertEqual(newer, record, path)

    def check_paging(
        self,
        client: DemoWhoopClient,
        path: str,
        limit: int | None,
        start: str | None,
        end: str | None,
    ) -> None:
        params = {"start": start, "end": end, "limit": limit}
        pages = asyncio.run(follow(client, path, params))
        low = parse(start) if start is not None else None
        high = parse(end) if end is not None else None
        # Start inclusive, end exclusive: a record counts if its span meets the window.
        expected = [
            (record, rec_start)
            for record, rec_start, rec_end in spans(client.data(), path)
            if (high is None or rec_start < high)
            and (low is None or rec_end is None or rec_end >= low)
        ]
        got = [record for page in pages for record in page["records"]]
        self.assertEqual(got, [record for record, _ in expected])
        self.assertEqual(len({key(r) for r in got}), len(got))
        starts = [rec_start for _, rec_start in expected]
        self.assertEqual(starts, sorted(starts, reverse=True))
        size = limit or DEFAULT_PAGE_SIZE
        sizes = [len(page["records"]) for page in pages]
        self.assertTrue(all(n == size for n in sizes[:-1]), sizes)
        self.assertTrue(1 <= sizes[-1] <= size if got else sizes == [0], sizes)
        for page in pages[:-1]:
            self.assertIsInstance(page["next_token"], str)

    # Each example below builds 120 days of sample data, so they try fewer examples than the
    # Hypothesis profile's default.
    @settings(max_examples=40)
    @given(moments(), moments())
    def test_a_moment_gives_the_same_data_however_it_is_written(
        self, moment: datetime, other: datetime
    ) -> None:
        self.check_same_data(moment, other)

    @settings(max_examples=80)
    @given(moments(), st.timedeltas(timedelta(0), timedelta(days=30)))
    def test_a_record_never_changes_once_it_is_visible(
        self, moment: datetime, later: timedelta
    ) -> None:
        self.check_never_changes(moment, later)

    @settings(max_examples=100)
    @given(moments())
    def test_records_look_like_whoop_records(self, moment: datetime) -> None:
        self.check_records(moment)

    @settings(max_examples=150)
    @given(
        moments(),
        st.sampled_from(LIST_PATHS),
        st.none() | st.integers(1, MAX_PAGE_SIZE),
        st.data(),
    )
    def test_next_token_returns_any_window_once_newest_first(
        self, moment: datetime, path: str, limit: int | None, data: st.DataObject
    ) -> None:
        client = DemoWhoopClient(moment)
        now = moment.astimezone(UTC)
        edges = sorted(
            {t for _, s, e in spans(client.data(), path) for t in (s, e) if t is not None}
        )
        # Record boundaries test start inclusive and end exclusive exactly.
        instant = st.sampled_from(edges) | st.integers(-130 * DAY_MS, 2 * DAY_MS).map(
            lambda ms: now + timedelta(milliseconds=ms)
        )
        low, high = sorted(data.draw(st.lists(instant, min_size=2, max_size=2)))
        start = data.draw(st.none() | st.just(whoop_stamp(low)), label="start")
        end = data.draw(st.none() | st.just(whoop_stamp(high)), label="end")
        self.check_paging(client, path, limit, start, end)


def optional(**fields: st.SearchStrategy[Any]) -> st.SearchStrategy[dict[str, Any]]:
    return st.fixed_dictionaries({}, optional=fields)


LIST_ARGUMENTS = optional(days=st.integers(1, 3 * DEMO_DAYS), limit=st.integers(1, MAX_PAGE_SIZE))
# Each summary tool's range argument and the lowest and highest values its description allows.
# Outside them the tool refuses the call instead of clamping.
RANGES: dict[str, tuple[str, int, int]] = {
    "get_trends": ("days", 1, 90),
    "get_strain_vs_next_night": ("days", 1, 90),
    "get_workout_breakdown": ("days", 1, 90),
    "get_weekly_summary": ("weeks", 1, 26),
    "get_sleep_debt": ("nights", 1, 90),
    "get_baseline_check": ("baseline_days", 7, 90),
    "get_sleep_timing": ("nights", 5, 90),
    "get_sleep_stages": ("nights", 1, 90),
}
# Each tool's arguments, in the ranges its description allows. Tools that take a record id
# get one from the sample data (ID_ARGUMENTS).
ARGUMENTS: dict[str, st.SearchStrategy[dict[str, Any]]] = {
    "get_profile": st.just({}),
    "get_body_measurements": st.just({}),
    "get_today": st.just({}),
    "get_recent_recovery": LIST_ARGUMENTS,
    "get_recent_sleep": LIST_ARGUMENTS,
    "get_recent_workouts": LIST_ARGUMENTS,
    "get_recent_cycles": LIST_ARGUMENTS,
    **{
        tool: optional(**{name: st.integers(low, high)})
        for tool, (name, low, high) in RANGES.items()
    },
}
# Tool -> (argument, collection the id comes from, field holding it).
ID_ARGUMENTS = {
    "get_cycle": ("cycle_id", CYCLE_PATH, "id"),
    "get_recovery_for_cycle": ("cycle_id", RECOVERY_PATH, "cycle_id"),
    "get_sleep": ("sleep_id", SLEEP_PATH, "id"),
    "get_workout": ("workout_id", WORKOUT_PATH, "id"),
}
LIST_TOOLS = {"get_recent_recovery", "get_recent_sleep", "get_recent_workouts",
              "get_recent_cycles"}


def unknown_ids(known: set[Any]) -> st.SearchStrategy[Any]:
    """Ids in WHOOP's format (a positive int or a UUID) that the sample data does not have.

    Ids in any other format are refused before the lookup; test_id_validation.py covers them.
    """
    if all(isinstance(value, int) for value in known):
        return st.integers(1, 10**12).filter(lambda value: value not in known)
    return st.uuids().map(str).filter(lambda value: value not in known)


class DemoToolProperties(unittest.TestCase):
    server: Any
    tools: dict[str, Any]
    inputs: dict[str, jsonschema.Draft202012Validator]
    outputs: dict[str, jsonschema.Draft202012Validator]

    @classmethod
    def setUpClass(cls) -> None:
        cls.server = build_demo_server()
        cls.tools = {tool.name: tool for tool in asyncio.run(cls.server.list_tools())}
        cls.inputs = {
            name: jsonschema.Draft202012Validator(tool.inputSchema)
            for name, tool in cls.tools.items()
        }
        cls.outputs = {
            name: jsonschema.Draft202012Validator(tool.outputSchema)
            for name, tool in cls.tools.items()
            if tool.outputSchema is not None
        }

    def answer(self, server: Any, name: str, args: dict[str, Any]) -> dict[str, Any]:
        """A tool's structured content, checked against its outputSchema and its text."""
        content, structured = asyncio.run(server.call_tool(name, args))
        self.outputs[name].validate(structured)
        self.assertEqual(len(content), 2, name)
        self.assertEqual(json.loads(content[0].text), structured, name)
        self.assertEqual(content[-1], TextContent(type="text", text=DEMO_NOTICE), name)
        return structured

    def test_every_tool_has_arguments_to_try(self) -> None:
        self.assertEqual(set(ARGUMENTS) | set(ID_ARGUMENTS), set(self.tools))
        self.assertFalse(set(ARGUMENTS) & set(ID_ARGUMENTS))
        self.assertEqual(set(self.outputs), set(self.tools))  # every tool lists an outputSchema

    # Each example calls every tool, some of them twice or three times.
    @settings(max_examples=20)
    @given(moments(), st.data())
    def test_every_tool_fits_its_output_schema_and_says_sample_data(
        self, moment: datetime, data: st.DataObject
    ) -> None:
        server = build_demo_server(moment)
        sample = DemoWhoopClient(moment).data()
        with pinned_tool_clock(moment):
            for name in sorted(self.tools):
                if name in ID_ARGUMENTS:
                    argument, path, field = ID_ARGUMENTS[name]
                    known = {record[field] for record in records(sample, path)}
                    args = {argument: data.draw(st.sampled_from(sorted(known)), label=name)}
                else:
                    args = data.draw(ARGUMENTS[name], label=name)
                self.inputs[name].validate(args)
                structured = self.answer(server, name, args)
                if name in LIST_TOOLS and structured["next_token"] is not None:
                    older = self.answer(
                        server, name, {**args, "next_token": structured["next_token"]}
                    )
                    first = {key(record) for record in structured["records"]}
                    self.assertFalse(first & {key(record) for record in older["records"]})
                if name in ID_ARGUMENTS:
                    # An id the sample data lacks: an error that says it is demo data.
                    missing = data.draw(unknown_ids(known), label=f"{name} unknown")
                    with self.assertRaisesRegex(ToolError, "demo sample data"):
                        asyncio.run(server.call_tool(name, {argument: missing}))

    @given(st.data())
    def test_a_value_outside_the_range_is_refused_with_the_range(
        self, data: st.DataObject
    ) -> None:
        tool = data.draw(st.sampled_from(sorted(RANGES) + sorted(LIST_TOOLS)), label="tool")
        if tool in LIST_TOOLS:
            name, value = "days", data.draw(st.integers(-10_000, 0), label="days")
            expected = f"{tool} takes days of at least 1; got {value}."
        else:
            name, low, high = RANGES[tool]
            value = data.draw(
                st.integers(-10_000, low - 1) | st.integers(high + 1, 10_000), label=name
            )
            expected = f"{tool} takes {name} from {low} to {high}; got {value}."
        self.inputs[tool].validate({name: value})
        with self.assertRaisesRegex(ToolError, re.escape(expected)):
            asyncio.run(self.server.call_tool(tool, {name: value}))


JSON_VALUES = st.recursive(
    st.none() | st.booleans() | st.integers()
    | st.floats(allow_nan=False, allow_infinity=False) | st.text(max_size=10),
    lambda inner: st.lists(inner, max_size=3) | st.dictionaries(st.text(max_size=10), inner,
                                                                 max_size=3),
    max_leaves=8,
)
TEXT_BLOCKS = st.lists(
    st.text(max_size=20).map(lambda text: TextContent(type="text", text=text)), max_size=4
)


class DemoNoticeProperties(unittest.TestCase):
    @given(
        TEXT_BLOCKS,
        st.dictionaries(st.text(max_size=10), JSON_VALUES, max_size=5),
        st.sampled_from(["call_tool_result", "pair", "dict", "list"]),
        st.booleans(),
    )
    def test_any_result_gets_the_notice_once_at_the_end(
        self,
        content: list[TextContent],
        structured: dict[str, Any],
        shape: str,
        is_error: bool,
    ) -> None:
        notice = TextContent(type="text", text=DEMO_NOTICE)
        given_content = list(content)
        if shape == "call_tool_result":
            result = CallToolResult(content=given_content, structuredContent=structured,
                                    isError=is_error)
            out = with_demo_notice(result)
            self.assertEqual(out.content, [*content, notice])
            self.assertEqual(out.structuredContent, structured)
            self.assertEqual(out.isError, is_error)
            self.assertEqual(result.content, content)
        elif shape == "pair":
            out_content, out_structured = with_demo_notice((given_content, structured))
            self.assertEqual(out_content, [*content, notice])
            self.assertIs(out_structured, structured)
        elif shape == "dict":
            out_content, out_structured = with_demo_notice(structured)
            self.assertEqual(len(out_content), 2)
            self.assertEqual(json.loads(out_content[0].text), structured)
            self.assertEqual(out_content[1], notice)
            self.assertIs(out_structured, structured)
        else:
            self.assertEqual(with_demo_notice(given_content), [*content, notice])
        self.assertEqual(given_content, content)


if __name__ == "__main__":
    unittest.main()
