"""The WHOOP metrics glossary, served as the MCP resource whoop://glossary.

whoop_mcp/resources.py holds the glossary text and docs/glossary.md is a copy of it for the
documentation site. These tests keep the two the same, check that the glossary explains every
measurement field of WHOOP-shaped records, and read the resource from the local (stdio), demo
and hosted servers the way an MCP client does. Nothing here calls WHOOP.
"""
import asyncio
import os
import re
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from pydantic import AnyUrl

from test_hosted_e2e import HostedTestCase
from whoop_mcp.demo import (
    BODY_PATH,
    CYCLE_PATH,
    RECOVERY_PATH,
    SLEEP_PATH,
    WORKOUT_PATH,
    DemoWhoopClient,
)
from whoop_mcp.resources import GLOSSARY, GLOSSARY_URI

ROOT = Path(__file__).resolve().parents[1]
DOCS_PAGE = ROOT / "docs" / "glossary.md"
TITLE = "WHOOP metrics glossary"
MIME_TYPE = "text/markdown"
NOW = datetime(2026, 3, 18, 15, 30, tzinfo=timezone.utc)  # a fixed clock for the demo data
EVERYTHING = ("2000-01-01T00:00:00.000Z", "2100-01-01T00:00:00.000Z")
COPY_COMMAND = (
    "python -c \"from whoop_mcp.resources import GLOSSARY; "
    "open('docs/glossary.md', 'w', encoding='utf-8', newline='\\n').write(GLOSSARY)\""
)


def score_fields(value):
    """Every key in a record's score object, nested objects included."""
    if not isinstance(value, dict):
        return set()
    fields = set(value)
    for item in value.values():
        fields |= score_fields(item)
    return fields


def as_json(item):
    """A resource listing or contents entry as the JSON a client receives."""
    if isinstance(item, dict):
        return item
    return item.model_dump(mode="json", by_alias=True, exclude_none=True)


class GlossaryTextTests(unittest.TestCase):
    def test_docs_page_is_the_same_text(self):
        self.assertEqual(
            DOCS_PAGE.read_text(encoding="utf-8"),
            GLOSSARY,
            "docs/glossary.md differs from GLOSSARY in whoop_mcp/resources.py. Edit GLOSSARY, "
            f"then copy it to the docs page with: {COPY_COMMAND}",
        )

    def test_explains_every_measurement_field(self):
        client = DemoWhoopClient(NOW)
        fields = set(asyncio.run(client.request(BODY_PATH)))
        for path in (RECOVERY_PATH, SLEEP_PATH, CYCLE_PATH, WORKOUT_PATH):
            records = asyncio.run(client.collect(path, *EVERYTHING, max_records=100_000))
            for record in records:
                fields |= score_fields(record.get("score"))
        # The demo data has the optional fields too, so the check below covers them.
        self.assertLessEqual(
            {"spo2_percentage", "skin_temp_celsius", "distance_meter", "altitude_gain_meter",
             "zone_five_milli", "need_from_recent_nap_milli"},
            fields,
        )
        # Named in code style, alone or after the objects that hold it: `score.strain`.
        missing = sorted(f for f in fields if not re.search(rf"`(?:\w+\.)*{f}`", GLOSSARY))
        self.assertEqual(missing, [], "fields the glossary does not explain")

    def test_links_work_outside_the_docs_site(self):
        # MCP clients get the text on its own, so a link relative to docs/ would lead nowhere.
        links = re.findall(r"\]\(([^)\s]+)\)", GLOSSARY) + re.findall(r"<([^>\s]+)>", GLOSSARY)
        self.assertTrue(links)
        for link in links:
            self.assertTrue(link.startswith("https://"), link)

    def test_says_it_is_unofficial_and_not_medical_advice(self):
        text = " ".join(GLOSSARY.split())  # phrases may wrap across lines
        self.assertIn("not affiliated with or endorsed by WHOOP", text)
        self.assertIn("It is not medical advice", text)


class GlossaryChecks:
    """Assertions on what a server lists and returns for the glossary resource."""

    def assert_listed(self, resources):
        entries = {entry["uri"]: entry for entry in map(as_json, resources)}
        self.assertIn(GLOSSARY_URI, entries)
        entry = entries[GLOSSARY_URI]
        self.assertEqual(entry["name"], "glossary")
        self.assertEqual(entry["title"], TITLE)
        self.assertEqual(entry["mimeType"], MIME_TYPE)
        self.assertIn("not medical advice", entry["description"])

    def assert_read(self, contents):
        self.assertEqual(
            [as_json(item) for item in contents],
            [{"uri": GLOSSARY_URI, "mimeType": MIME_TYPE, "text": GLOSSARY}],
        )


async def read_over_stdio(args):
    """Start `python -m whoop_mcp ARGS` as an MCP client does; list and read the glossary."""
    with tempfile.TemporaryDirectory() as home:
        env = dict(os.environ, WHOOP_MCP_HOME=home, PYTHONPATH=str(ROOT))
        for key in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET"):
            env.pop(key, None)
        # Any network attempt would fail: proxies point at a closed local port.
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy"):
            env[key] = "http://127.0.0.1:9"
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "whoop_mcp", *args], env=env
        )
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                init = await session.initialize()
                listed = await session.list_resources()
                result = await session.read_resource(AnyUrl(GLOSSARY_URI))
                return init, listed.resources, result.contents


class StdioResourceTests(GlossaryChecks, unittest.TestCase):
    def check(self, args):
        init, resources, contents = asyncio.run(asyncio.wait_for(read_over_stdio(args), 90))
        self.assertIsNotNone(init.capabilities.resources)
        self.assert_listed(resources)
        self.assert_read(contents)

    def test_local_server(self):
        self.check([])

    def test_demo_server(self):
        self.check(["demo"])


class HostedResourceTests(GlossaryChecks, HostedTestCase):
    def test_hosted_server(self):
        client = self.start()
        session = self.mcp_session(client)
        self.assert_listed(session.result("resources/list")["resources"])
        self.assert_read(session.result("resources/read", {"uri": GLOSSARY_URI})["contents"])
        # The glossary needs no WHOOP sign-in and makes no WHOOP request.
        self.assertEqual((self.fake.token_requests, self.fake.api_requests), ([], []))


if __name__ == "__main__":
    unittest.main()
