"""The summary tools' outputSchema and structuredContent, and their unchanged text content.

Each case in structured_cases.CASES calls one summary tool through FastMCP, with a real
WhoopClient reading synthetic records through httpx.MockTransport and the tools' clock fixed at
structured_cases.NOW. TextUnchangedTests calls FastMCP in process, as test_tools_and_stdio.py
does: the text content must be exactly the case's file in tests/golden/, which holds what main
returned before the summary tools had output types. OutputSchemaTests makes the same calls
through an MCP client session, as Codex, Claude or Cursor would: each summary tool must list a
typed outputSchema, and its structuredContent must validate against it and be the same object
as the (unchanged) text.

After an intended change to a tool's output, rewrite the files with
WHOOP_MCP_UPDATE_GOLDEN=1 python -m unittest discover -s tests -p test_structured_output.py
and review the diff.
"""
import asyncio
import json
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import httpx
import jsonschema
from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from structured_cases import CASES, DATA, NOW, SUMMARY_TOOLS, golden_path, serve

from whoop_mcp import tools
from whoop_mcp.demo import DEMO_NOTICE, build_demo_server
from whoop_mcp.client import TokenStore, WhoopClient
from whoop_mcp.tools import register_tools

UPDATE = os.environ.get("WHOOP_MCP_UPDATE_GOLDEN") == "1"

# The tools that pass WHOOP's records through as they come; they keep FastMCP's generic schema.
RAW_TOOLS = (
    "get_profile",
    "get_body_measurements",
    "get_recent_recovery",
    "get_recent_sleep",
    "get_recent_workouts",
    "get_recent_cycles",
    "get_recovery_for_cycle",
    "get_workout",
    "get_sleep",
    "get_cycle",
)


class FrozenClock(datetime):
    """whoop_mcp.tools' datetime, with now() fixed at NOW."""

    @classmethod
    def now(cls, tz=None):
        return NOW if tz is None else NOW.astimezone(tz)


def frozen_clock():
    return patch.object(tools, "datetime", FrozenClock)


def build_server(tmp, data_name, server_class=FastMCP):
    """A FastMCP server whose WhoopClient answers from DATA[data_name]."""
    store = TokenStore(Path(tmp) / f"tokens-{data_name}.json")
    expires = int(time.time()) + 3600
    asyncio.run(store.update(access_token="synthetic", refresh_token="r", expires_at=expires))
    data = DATA[data_name]

    def answer(request: httpx.Request) -> httpx.Response:
        status, body = serve(data, request.url.path, dict(request.url.params))
        return httpx.Response(status, json=body)

    whoop = WhoopClient("id", "secret", store)
    whoop._http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    mcp = server_class("whoop-structured-test")
    register_tools(mcp, whoop)
    return mcp


async def over_mcp(server, calls):
    """List the server's tools and make each (name, arguments) call through a client session.

    The session checks each result's structuredContent against the tool's outputSchema, as
    the MCP Python client does for every call.
    """
    async with create_connected_server_and_client_session(server) as session:
        listed = {tool.name: tool for tool in (await session.list_tools()).tools}
        results = [await session.call_tool(name, args) for name, args in calls]
    return listed, results


def described(schema, defs):
    """Whether a property schema has a description, itself or on the definition it points to."""
    if "description" in schema:
        return True
    ref = schema.get("$ref", "")
    return ref.startswith("#/$defs/") and "description" in defs[ref.removeprefix("#/$defs/")]


def text_of(result):
    """The one text block of an in-process FastMCP.call_tool result."""
    content = result[0] if isinstance(result, tuple) else result
    assert len(content) == 1, content
    return content[0].text


class TextUnchangedTests(unittest.TestCase):
    maxDiff = None

    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.servers = {}

    def server(self, data_name):
        if data_name not in self.servers:
            self.servers[data_name] = build_server(self.tmp, data_name)
        return self.servers[data_name]

    def test_text_content_is_unchanged(self):
        for case, data_name, tool, args in CASES:
            with self.subTest(case=case), frozen_clock():
                text = text_of(asyncio.run(self.server(data_name).call_tool(tool, args)))
                path = golden_path(case)
                if UPDATE:
                    path.parent.mkdir(exist_ok=True)
                    path.write_text(text + "\n", encoding="utf-8")
                self.assertEqual(text + "\n", path.read_text(encoding="utf-8"))

    def test_every_golden_file_has_a_case(self):
        files = {p.stem for p in golden_path("x").parent.glob("*.json")}
        self.assertEqual(files, {case for case, *_ in CASES})

    def test_structured_result_is_the_text_parsed(self):
        for case, data_name, tool, args in CASES:
            with self.subTest(case=case), frozen_clock():
                result = asyncio.run(self.server(data_name).call_tool(tool, args))
                self.assertIsInstance(result, tuple)
                content, structured = result
                # Same keys, order, values and int/float types as the text.
                self.assertEqual(json.dumps(structured), json.dumps(json.loads(text_of(content))))


class OutputSchemaTests(unittest.TestCase):
    maxDiff = None

    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.listed = {}
        cls.results = {}
        for data_name in DATA:
            cases = [case for case in CASES if case[1] == data_name]
            server = build_server(cls.tmp.name, data_name)
            with frozen_clock():
                listed, results = asyncio.run(
                    over_mcp(server, [(tool, args) for _, _, tool, args in cases])
                )
            cls.listed = listed
            for (case, _, tool, _), result in zip(cases, results, strict=True):
                cls.results[case] = (tool, result)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_summary_tools_list_a_typed_output_schema(self):
        for name in SUMMARY_TOOLS:
            with self.subTest(tool=name):
                schema = self.listed[name].outputSchema
                self.assertIsNotNone(schema)
                jsonschema.Draft202012Validator.check_schema(schema)
                self.assertEqual(schema["type"], "object")
                self.assertIn("description", schema)
                defs = schema.get("$defs", {})
                for where, part in [("root", schema), *defs.items()]:
                    self.assertIs(part.get("additionalProperties"), False, where)
                    for key, prop in part["properties"].items():
                        self.assertTrue(described(prop, defs), f"{where}.{key}")

    def test_required_keys_are_the_keys_the_tool_always_returns(self):
        for case, (tool, result) in self.results.items():
            if tool == "get_today":
                continue
            with self.subTest(case=case):
                required = self.listed[tool].outputSchema["required"]
                self.assertEqual(required, list(result.structuredContent))

    def test_raw_tools_keep_the_generic_object_schema(self):
        for name in RAW_TOOLS:
            with self.subTest(tool=name):
                schema = self.listed[name].outputSchema
                self.assertEqual(schema["type"], "object")
                self.assertIs(schema["additionalProperties"], True)
                self.assertNotIn("properties", schema)
        self.assertEqual(set(self.listed), set(SUMMARY_TOOLS) | set(RAW_TOOLS))

    def test_structured_content_validates_and_equals_the_unchanged_text(self):
        for case, (tool, result) in self.results.items():
            with self.subTest(case=case):
                self.assertFalse(result.isError, result.content)
                jsonschema.validate(result.structuredContent, self.listed[tool].outputSchema)
                self.assertEqual(len(result.content), 1)
                text = result.content[0].text
                self.assertEqual(text + "\n", golden_path(case).read_text(encoding="utf-8"))
                structured = json.dumps(result.structuredContent)
                self.assertEqual(structured, json.dumps(json.loads(text)))

    def test_keys_left_out_stay_out(self):
        def structured(case):
            return self.results[case][1].structuredContent

        self.assertEqual(structured("short_strain")["high_strain"], {"days": 0})
        self.assertEqual(structured("short_strain")["lower_strain"], {"days": 2})
        self.assertIsNotNone(structured("short_strain")["message"])
        self.assertEqual(structured("empty_baseline")["metrics"], {})
        self.assertEqual(
            list(structured("errors_today")),
            ["current_cycle", "latest_recovery_error", "last_sleep_error"],
        )
        self.assertEqual(
            list(structured("full_today")), ["current_cycle", "latest_recovery", "last_sleep"]
        )


class DemoOutputSchemaTests(unittest.TestCase):
    """The demo server's sample data, over many windows, fits every summary tool's schema."""

    def test_demo_results_fit_the_schemas(self):
        windows = {
            "get_trends": [{"days": d} for d in (1, 7, 30, 90)],
            "get_strain_vs_next_night": [{"days": d} for d in (3, 14, 60, 90)],
            "get_weekly_summary": [{"weeks": w} for w in (1, 4, 13, 26)],
            "get_sleep_debt": [{"nights": n} for n in (1, 3, 14, 90)],
            "get_baseline_check": [{"baseline_days": d} for d in (7, 30, 90)],
            "get_sleep_timing": [{"nights": n} for n in (5, 14, 90)],
            "get_today": [{}],
        }
        calls = [(name, args) for name, argsets in windows.items() for args in argsets]
        with frozen_clock():
            listed, results = asyncio.run(over_mcp(build_demo_server(NOW), calls))
        for (name, args), result in zip(calls, results, strict=True):
            with self.subTest(tool=name, args=args):
                self.assertFalse(result.isError, result.content)
                jsonschema.validate(result.structuredContent, listed[name].outputSchema)
                self.assertEqual(result.content[-1].text, DEMO_NOTICE)
                text = result.content[0].text
                structured = json.dumps(result.structuredContent)
                self.assertEqual(structured, json.dumps(json.loads(text)))


if __name__ == "__main__":
    unittest.main()
