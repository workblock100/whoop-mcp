"""Property tests: each summary fits its tool's outputSchema, and typing it leaves the text alone.

For Hypothesis-generated WHOOP records (the strategies in test_summary_properties.py), each
summary from whoop_mcp/summary.py goes through the output model its tool returns
(whoop_mcp/schemas.py), the way FastMCP handles a tool result. The checks:

- the model accepts the summary;
- its JSON text is byte for byte the text FastMCP made from the plain dict before the tools had
  output types (pydantic_core.to_json(result, fallback=str, indent=2), as mcp 1.30's FastMCP
  does for a dict);
- its structuredContent validates against the outputSchema that FastMCP lists for the tool,
  and is the same object as that text, int and float types included.
"""
from __future__ import annotations

import asyncio
import json
import tempfile
import unittest
from datetime import date
from pathlib import Path
from typing import Any

import jsonschema
import pydantic_core
from hypothesis import given
from hypothesis import strategies as st
from mcp.server.fastmcp import FastMCP
from pydantic import BaseModel
from test_summary_properties import (
    cycle_records,
    record_lists,
    recovery_records,
    sleep_records,
    strain_histories,
    workout_records,
)

from whoop_mcp import schemas
from whoop_mcp.client import TokenStore, WhoopClient
from whoop_mcp.summary import (
    build_baseline_check,
    build_sleep_debt,
    build_sleep_stages,
    build_sleep_timing,
    build_strain_vs_next_night,
    build_trends,
    build_weekly_summary,
    build_workout_breakdown,
    week_starts,
)
from whoop_mcp.tools import register_tools

MODELS: dict[str, type[BaseModel]] = {
    "get_trends": schemas.TrendsOutput,
    "get_strain_vs_next_night": schemas.StrainOutput,
    "get_weekly_summary": schemas.WeeklyOutput,
    "get_sleep_debt": schemas.SleepDebtOutput,
    "get_baseline_check": schemas.BaselineOutput,
    "get_sleep_timing": schemas.SleepTimingOutput,
    "get_workout_breakdown": schemas.WorkoutBreakdownOutput,
    "get_sleep_stages": schemas.SleepStagesOutput,
    "get_today": schemas.TodayOutput,
}


def listed_output_schemas() -> dict[str, dict[str, Any]]:
    """The outputSchema FastMCP lists for each summary tool."""
    with tempfile.TemporaryDirectory() as tmp:
        mcp = FastMCP("whoop-schema-properties")
        register_tools(mcp, WhoopClient("id", "secret", TokenStore(Path(tmp) / "tokens.json")))
        listed = asyncio.run(mcp.list_tools())
    return {tool.name: tool.outputSchema for tool in listed if tool.name in MODELS}


class OutputSchemaProperties(unittest.TestCase):
    validators: dict[str, jsonschema.Draft202012Validator]

    @classmethod
    def setUpClass(cls) -> None:
        cls.validators = {
            name: jsonschema.Draft202012Validator(schema)
            for name, schema in listed_output_schemas().items()
        }

    def assert_typed_output_matches(self, tool: str, result: dict[str, Any]) -> None:
        before = pydantic_core.to_json(result, fallback=str, indent=2).decode()
        typed = MODELS[tool].model_validate(result)
        self.assertEqual(pydantic_core.to_json(typed, fallback=str, indent=2).decode(), before)
        structured = typed.model_dump(mode="json", by_alias=True)
        self.validators[tool].validate(structured)
        self.assertEqual(json.dumps(structured), json.dumps(json.loads(before)))

    def test_the_schemas_are_listed(self) -> None:
        self.assertEqual(set(self.validators), set(MODELS))

    @given(*record_lists(), st.integers(1, 90))
    def test_trends(self, recovery, sleep, cycles, workouts, days) -> None:
        self.assert_typed_output_matches(
            "get_trends", build_trends(days, recovery, sleep, cycles, workouts)
        )

    @given(strain_histories(), st.integers(1, 90))
    def test_strain_vs_next_night(self, history, days) -> None:
        cycles, sleeps, recoveries = history
        result = build_strain_vs_next_night(days, cycles, sleeps, recoveries)
        self.assert_typed_output_matches("get_strain_vs_next_night", result)

    @given(
        *record_lists(),
        st.integers(1, 26),
        st.dates(min_value=date(2025, 11, 1), max_value=date(2026, 3, 31)),
    )
    def test_weekly_summary(self, recovery, sleep, cycles, workouts, weeks, today) -> None:
        self.assert_typed_output_matches(
            "get_weekly_summary", build_weekly_summary(recovery, sleep, cycles, workouts)
        )
        starts = week_starts(weeks, today)
        self.assert_typed_output_matches(
            "get_weekly_summary",
            build_weekly_summary(recovery, sleep, cycles, workouts, starts=starts),
        )

    @given(st.lists(sleep_records(), max_size=30), st.integers(1, 90))
    def test_sleep_debt(self, sleep, nights) -> None:
        self.assert_typed_output_matches("get_sleep_debt", build_sleep_debt(nights, sleep))

    @given(st.lists(sleep_records(), max_size=30), st.integers(5, 90))
    def test_sleep_timing(self, sleep, nights) -> None:
        self.assert_typed_output_matches("get_sleep_timing", build_sleep_timing(nights, sleep))

    @given(st.lists(workout_records(), max_size=30), st.integers(1, 90))
    def test_workout_breakdown(self, workouts, days) -> None:
        self.assert_typed_output_matches(
            "get_workout_breakdown", build_workout_breakdown(days, workouts)
        )

    @given(st.lists(sleep_records(), max_size=30), st.integers(1, 90))
    def test_sleep_stages(self, sleep, nights) -> None:
        self.assert_typed_output_matches("get_sleep_stages", build_sleep_stages(nights, sleep))

    @given(st.lists(recovery_records(), max_size=40), st.integers(7, 90))
    def test_baseline_check(self, recovery, baseline_days) -> None:
        self.assert_typed_output_matches(
            "get_baseline_check", build_baseline_check(baseline_days, recovery)
        )

    @given(strain_histories(), st.integers(7, 90))
    def test_baseline_check_with_patchy_links(self, history, baseline_days) -> None:
        self.assert_typed_output_matches(
            "get_baseline_check", build_baseline_check(baseline_days, history[2])
        )

    @given(
        st.none() | cycle_records(),
        st.none() | recovery_records(),
        st.none() | sleep_records(),
        st.lists(st.sampled_from(["current_cycle", "latest_recovery", "last_sleep"]), unique=True),
    )
    def test_today(self, cycle, recovery, sleep, failed) -> None:
        # get_today's result: each lookup's newest record (or None), or its error message.
        result: dict[str, Any] = {}
        for key, record in (
            ("current_cycle", cycle),
            ("latest_recovery", recovery),
            ("last_sleep", sleep),
        ):
            if key in failed:
                result[f"{key}_error"] = f"WHOOP API 503 on {key}: unavailable"
            else:
                result[key] = record
        self.assert_typed_output_matches("get_today", result)


if __name__ == "__main__":
    unittest.main()
