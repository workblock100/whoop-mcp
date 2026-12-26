"""List and fetch the weekly prompt on each transport without a WHOOP account."""
import asyncio
import os
import sys
import tempfile
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from test_hosted_e2e import HostedTestCase

ROOT = Path(__file__).resolve().parents[1]
NAME = "weekly_check_in"


async def over_stdio(*args):
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, WHOOP_MCP_HOME=home, PYTHONPATH=str(ROOT))
        for key in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET"):
            env.pop(key, None)
        # As in the glossary tests, any network attempt hits a closed local port.
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            env[key] = "http://127.0.0.1:9"
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "whoop_mcp", *args], env=env
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                listed = await session.list_prompts()
                result = await session.get_prompt(NAME)
                return init.capabilities.prompts, listed.prompts, result.messages


class StdioPromptTests(unittest.TestCase):
    def check_prompt(self, *args):
        capability, prompts, messages = asyncio.run(asyncio.wait_for(over_stdio(*args), 60))
        self.assertIsNotNone(capability)
        entry = {p.name: p for p in prompts}[NAME]
        self.assertFalse(entry.arguments)
        self.assertEqual(len(messages), 1)
        self.assertEqual(messages[0].role, "user")
        text = messages[0].content.text
        for call in ("get_trends(days=7)", "get_trends(days=28)", "get_recent_workouts(days=7)"):
            self.assertIn(call, text)
        self.assertIn("baseline includes the last 7 days", text)
        self.assertIn("UTC", text)
        self.assertIn("medical advice", text)
        return entry.title, text

    def test_local_without_credentials(self):
        title, text = self.check_prompt()
        self.assertNotIn("sample data", title)
        self.assertNotIn("whoop-demo", text)

    def test_demo_is_labelled_before_selection_and_in_the_message(self):
        title, text = self.check_prompt("demo")
        self.assertIn("sample data", title)
        self.assertIn("fictional sample data", text)
        self.assertIn("whoop-demo only", text)


class HostedPromptTests(HostedTestCase):
    def test_listing_and_fetching_do_not_contact_whoop(self):
        session = self.mcp_session(self.start())
        listed = session.result("prompts/list")["prompts"]
        self.assertIn(NAME, {p["name"] for p in listed})
        result = session.result("prompts/get", {"name": NAME, "arguments": {}})
        text = result["messages"][0]["content"]["text"]
        self.assertIn("get_trends", text)
        self.assertNotIn("whoop-demo", text)
        self.assertEqual((self.fake.token_requests, self.fake.api_requests), ([], []))
