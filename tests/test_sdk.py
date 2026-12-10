"""whoop_mcp/_sdk.py: whoop-mcp's servers behave as on mcp 1.x whichever major is installed.

A Server lists each summary tool's outputSchema as its model's compact model_json_schema(),
even where the SDK builds another (as 2.x does), and turns a tool's ValueError or
WhoopAuthError into a ToolError with the same text, which is all 2.x sends the model. The demo
server passes on the context 2.x gives call_tool, and the helpers give each major its settings
where it takes them. The tests use only names that mcp 1.x and 2.x share.
"""
import asyncio
import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from typing import Any
from unittest.mock import Mock, patch

from mcp.types import CallToolResult, TextContent, Tool
from pydantic import BaseModel, TypeAdapter, ValidationError
from structured_cases import SUMMARY_TOOLS

from whoop_mcp import __version__, _sdk, log, schemas
from whoop_mcp._sdk import Server, ToolError, TransportSecuritySettings, http_app, server_kwargs
from whoop_mcp.client import TokenStore, WhoopAuthError, WhoopClient
from whoop_mcp.demo import DEMO_NOTICE, build_demo_server
from whoop_mcp.tools import INSTRUCTIONS, register_tools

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


def wire(tool):
    """A tool as tools/list sends it."""
    return tool.model_dump(by_alias=True, mode="json", exclude_none=True)


class OutputSchemaTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        client = WhoopClient("id", "secret", TokenStore(Path(tmp) / "tokens.json"))
        self.addCleanup(lambda: asyncio.run(client.aclose()))
        self.local = Server("whoop", **server_kwargs(INSTRUCTIONS))  # as `whoop-mcp serve` builds it
        register_tools(self.local, client)

    def test_summary_tools_list_their_models_compact_schema(self):
        self.assertEqual(set(MODELS), set(SUMMARY_TOOLS))
        for mode, server in (("local", self.local), ("demo", build_demo_server())):
            listed = {tool.name: wire(tool) for tool in asyncio.run(server.list_tools())}
            for name, model in MODELS.items():
                with self.subTest(mode=mode, tool=name):
                    self.assertEqual(listed[name]["outputSchema"], model.model_json_schema())

    def test_a_schema_the_sdk_builds_another_way_is_replaced(self):
        # mcp 2.x builds a model's schema with a TypeAdapter, which leaves out schemas.py's
        # compact form. Here the SDK lists that schema; the server lists the compact one.
        by_sdk = asyncio.run(_sdk._SDKServer.list_tools(self.local))

        async def as_2x_lists(_server):
            return [
                Tool.model_validate(
                    {**wire(tool), "outputSchema": TypeAdapter(MODELS[tool.name]).json_schema()}
                )
                if tool.name in MODELS
                else tool
                for tool in by_sdk
            ]

        with patch.object(_sdk._SDKServer, "list_tools", as_2x_lists):
            listed = {tool.name: wire(tool) for tool in asyncio.run(self.local.list_tools())}
        self.assertEqual([tool.name for tool in by_sdk], list(listed))
        for tool in by_sdk:
            with self.subTest(tool=tool.name):
                if tool.name in MODELS:
                    model = MODELS[tool.name]
                    compact = model.model_json_schema()
                    self.assertEqual(listed[tool.name]["outputSchema"], compact)
                    built = TypeAdapter(model).json_schema()
                    self.assertLess(len(json.dumps(compact)), len(json.dumps(built)))
                else:
                    self.assertEqual(listed[tool.name], wire(tool))


class Strict(BaseModel):
    days: int


class ToolErrorTests(unittest.TestCase):
    def raised(self, exc):
        """The ToolError from calling a tool on a Server that raises `exc`."""
        server = Server("whoop-sdk-test")

        @server.tool()
        async def fail() -> dict[str, Any]:
            raise exc

        with self.assertRaises(ToolError) as caught:
            asyncio.run(server.call_tool("fail", {}))
        return caught.exception

    def test_value_and_auth_errors_reach_the_model_with_their_text(self):
        for exc in (
            ValueError("fail takes days from 1 to 90; got 0."),
            WhoopAuthError("No refresh token. Run `whoop-mcp auth` in a terminal."),
        ):
            with self.subTest(error=type(exc).__name__):
                error = self.raised(exc)
                self.assertEqual(str(error), f"Error executing tool fail: {exc}")
                self.assertIs(type(error.__cause__), ToolError)  # raised by Server, same text
                self.assertEqual(str(error.__cause__), str(exc))
                self.assertIs(error.__cause__.__cause__, exc)

    def test_other_errors_are_raised_as_they_are(self):
        # A ValidationError is a ValueError too, but in a tool it means a result that doesn't
        # fit its model: a bug, which stays a crash.
        with self.assertRaises(ValidationError) as invalid:
            Strict.model_validate({})
        for exc in (invalid.exception, RuntimeError("a bug")):
            with self.subTest(error=type(exc).__name__):
                self.assertIs(self.raised(exc).__cause__, exc)

    def test_the_log_names_the_error_the_tool_raised(self):
        err = io.StringIO()
        self.addCleanup(log.configure)  # logs off again once WHOOP_MCP_LOG is back
        with patch.dict(os.environ, {log.ENV_VAR: "info"}), contextlib.redirect_stderr(err):
            server = Server("whoop-sdk-test")
            log.trace_tool_calls(server)

            @server.tool()
            async def fail() -> dict[str, Any]:
                raise WhoopAuthError("WHOOP API 500 on /developer/v2/cycle: proxy error")

            with self.assertRaises(ToolError):
                asyncio.run(server.call_tool("fail", {}))
        self.assertIn("whoop-mcp INFO tool fail() failed after ", err.getvalue())
        self.assertIn("WhoopAuthError: WHOOP API 500 on /developer/v2/cycle", err.getvalue())


class DemoCallToolTests(unittest.TestCase):
    def test_a_context_is_passed_on_only_when_given(self):
        calls = []

        async def call_tool(_server, *args):
            calls.append(args)
            return CallToolResult(content=[TextContent(type="text", text="result")])

        server = build_demo_server()
        context = object()  # mcp 2.x passes the request's context; 1.x passes none
        with patch.object(Server, "call_tool", call_tool):
            results = [
                asyncio.run(server.call_tool("get_today", {})),
                asyncio.run(server.call_tool("get_today", {}, context)),
            ]
        self.assertEqual(calls, [("get_today", {}), ("get_today", {}, context)])
        for result in results:
            self.assertEqual([block.text for block in result.content], ["result", DEMO_NOTICE])


class SettingsTests(unittest.TestCase):
    def test_each_major_gets_its_settings_where_it_takes_them(self):
        security = TransportSecuritySettings(
            enable_dns_rebinding_protection=True, allowed_hosts=["whoop.example"]
        )
        with patch.object(_sdk, "MCP_MAJOR", 1):
            server = Mock()
            self.assertEqual(
                server_kwargs("Read-only.", security),
                {"instructions": "Read-only.", "transport_security": security},
            )
            self.assertIs(http_app(server, security), server.streamable_http_app.return_value)
            server.streamable_http_app.assert_called_once_with()
        with patch.object(_sdk, "MCP_MAJOR", 2):
            server = Mock()
            self.assertEqual(
                server_kwargs("Read-only.", security),
                {"instructions": "Read-only.", "version": __version__},
            )
            self.assertIs(http_app(server, security), server.streamable_http_app.return_value)
            server.streamable_http_app.assert_called_once_with(transport_security=security)


if __name__ == "__main__":
    unittest.main()
