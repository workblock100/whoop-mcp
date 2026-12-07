"""Tool behaviour with a mocked WHOOP API, and an end-to-end stdio launch."""
import asyncio
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP

from whoop_mcp.client import TokenStore, WhoopClient
from whoop_mcp.tools import register_tools

ROOT = Path(__file__).resolve().parents[1]


def recovery(day, score):
    return {
        "created_at": f"2026-01-{day:02d}T10:00:00.000Z",
        "score_state": "SCORED",
        "score": {"recovery_score": score, "hrv_rmssd_milli": 50 + day, "resting_heart_rate": 60 - day},
    }


class FakeWhoop:
    """Serves two pages of recovery, so pagination is exercised."""

    def __init__(self):
        self.calls = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.calls.append(request)
        path = request.url.path
        token = request.url.params.get("nextToken")
        if path == "/developer/v2/recovery":
            if token is None:
                return httpx.Response(200, json={"records": [recovery(4, 90), recovery(3, 80)], "next_token": "page-2"})
            if token == "page-2":
                return httpx.Response(200, json={"records": [recovery(2, 40), recovery(1, 30)], "next_token": None})
        if path in ("/developer/v2/activity/sleep", "/developer/v2/cycle", "/developer/v2/activity/workout"):
            return httpx.Response(200, json={"records": []})
        return httpx.Response(404, json={"error": path})


def make_server(tmp):
    store = TokenStore(Path(tmp) / "tokens.json")
    asyncio.run(store.update(access_token="synthetic", refresh_token="r", expires_at=int(time.time()) + 3600))
    fake = FakeWhoop()
    whoop = WhoopClient("id", "secret", store)
    whoop._http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    mcp = FastMCP("whoop-test")
    register_tools(mcp, whoop)
    return mcp, fake


def structured(result):
    # FastMCP.call_tool returns (content, structured) for tools with structured output.
    if isinstance(result, tuple):
        return result[1]
    return result


class ToolTests(unittest.TestCase):
    def setUp(self):
        self.tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.mcp, self.fake = make_server(self.tmp)

    def call(self, name, args):
        return structured(asyncio.run(self.mcp.call_tool(name, args)))

    def test_all_tools_are_read_only(self):
        tools = asyncio.run(self.mcp.list_tools())
        names = {t.name for t in tools}
        self.assertIn("get_trends", names)
        self.assertGreaterEqual(len(names), 12)
        for tool in tools:
            self.assertTrue(tool.annotations and tool.annotations.readOnlyHint, tool.name)

    def test_list_tool_passes_next_token(self):
        first = self.call("get_recent_recovery", {"days": 7, "limit": 2})
        self.assertEqual(first["next_token"], "page-2")
        second = self.call("get_recent_recovery", {"days": 7, "next_token": "page-2"})
        self.assertEqual(len(second["records"]), 2)
        self.assertEqual(self.fake.calls[-1].url.params.get("nextToken"), "page-2")

    def test_limit_is_capped_at_whoop_maximum(self):
        self.call("get_recent_recovery", {"days": 7, "limit": 500})
        self.assertEqual(self.fake.calls[-1].url.params.get("limit"), "25")

    def test_trends_follow_every_page(self):
        out = self.call("get_trends", {"days": 30})
        rec = out["recovery"]["recovery_score"]
        self.assertEqual(rec["days_with_data"], 4)
        self.assertEqual(rec["avg"], 60)
        self.assertGreater(rec["change"], 0)
        self.assertEqual(out["workouts"]["count"], 0)


class StdioLaunchTests(unittest.TestCase):
    """Launch `python -m whoop_mcp` the way an MCP client does and list its tools."""

    def test_stdio_server_starts_and_lists_tools(self):
        async def run():
            with tempfile.TemporaryDirectory() as home:
                env = dict(os.environ, WHOOP_MCP_HOME=home, PYTHONPATH=str(ROOT))
                env.pop("WHOOP_CLIENT_ID", None)
                env.pop("WHOOP_CLIENT_SECRET", None)
                params = StdioServerParameters(command=sys.executable, args=["-m", "whoop_mcp"], env=env)
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = await session.list_tools()
                        names = {t.name for t in tools.tools}
                        result = await session.call_tool("get_profile", {})
                        return names, result

        names, result = asyncio.run(asyncio.wait_for(run(), 60))
        self.assertIn("get_today", names)
        self.assertTrue(result.isError)
        self.assertIn("whoop-mcp auth", result.content[0].text)


if __name__ == "__main__":
    unittest.main()
