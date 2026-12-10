"""The tool surface that MCP clients and their models rely on, in every server mode.

Lists the tools of the local stdio server (`whoop-mcp serve`), the demo server
(`whoop-mcp demo`) and the hosted HTTP server (`whoop-mcp hosted`) the way a client does, and
checks each listing: every tool carries the READ_ONLY annotations from whoop_mcp/tools.py, names
are snake_case and unique, every parameter is explained under Args in the tool's description,
descriptions stay short, every tool has a short title of its own, the summary tools list an
outputSchema, and the three modes list the same tools. test_structured_output.py checks the
summary tools' outputSchemas in detail.
"""
import asyncio
import inspect
import re
import secrets
import tempfile
import unittest
from pathlib import Path

from mcp.server.fastmcp import FastMCP
from mcp.shared.memory import create_connected_server_and_client_session
from starlette.testclient import TestClient
from structured_cases import SUMMARY_TOOLS
from test_hosted_e2e import McpSession

from whoop_mcp import hosted
from whoop_mcp.client import TokenStore, WhoopClient
from whoop_mcp.demo import build_demo_server
from whoop_mcp.tools import INSTRUCTIONS, READ_ONLY, register_tools

PUBLIC_URL = "https://connector.example"
SNAKE_CASE = re.compile(r"[a-z][a-z0-9]*(?:_[a-z0-9]+)*")

# Many clients put every tool's description into the model's context in every session, so a
# description should tell the model what the tool returns and how to call it, and no more. The
# longest today is get_baseline_check's, at 1,000 characters; the bound leaves room to reword
# but not to double up. Raise it only for something a model needs to call a tool well. Lengths
# are measured after inspect.cleandoc: Python 3.13 strips docstring indentation when it compiles
# and 3.11 and 3.12 don't, so the raw description is longer on CI's older Pythons.
MAX_DESCRIPTION_CHARS = 1_100

# A client can show people a tool's title in place of its name, in tool lists and approval
# prompts, often on one line, so it should be a few plain words. The longest has 36 characters.
MAX_TITLE_CHARS = 40


class RecordingFastMCP(FastMCP):
    """FastMCP that notes the name of every tool it is asked to register.

    FastMCP keeps one tool per name and drops a repeated name with only a log warning, so
    tools/list alone cannot show that two tools were given the same name.
    """

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.registered = []

    def add_tool(self, fn, name=None, **kwargs):
        self.registered.append(name or fn.__name__)
        super().add_tool(fn, name=name, **kwargs)


async def listed_over_mcp(server):
    """The server's tools/list, through an MCP client session, as JSON the way it is sent."""
    async with create_connected_server_and_client_session(server) as session:
        tools = (await session.list_tools()).tools
    return [tool.model_dump(by_alias=True, mode="json", exclude_none=True) for tool in tools]


def documented_args(description):
    """The parameter names under Args: in a Google-style docstring, in order."""
    lines = inspect.cleandoc(description).splitlines()
    if "Args:" not in lines:
        return []
    names = []
    for line in lines[lines.index("Args:") + 1:]:
        if line and not line.startswith(" "):
            break  # the next section
        # "    name: what it is". Deeper-indented lines continue the entry above them.
        entry = re.match(r" {4}(\w+): \S", line)
        if entry:
            names.append(entry.group(1))
    return names


class ToolContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = Path(cls.enterClassContext(tempfile.TemporaryDirectory()))
        local = RecordingFastMCP("whoop", instructions=INSTRUCTIONS)
        register_tools(local, WhoopClient("id", "secret", TokenStore(tmp / "tokens.json")))
        cls.registered = local.registered

        # Listing tools needs no WHOOP sign-in, so nothing here calls WHOOP.
        mcp_secret = secrets.token_urlsafe(32)
        app = hosted.build_app(
            client_id="id",
            client_secret="secret",
            public_url=PUBLIC_URL,
            mcp_secret=mcp_secret,
            token_store_path=str(tmp / "hosted-tokens.json"),
        )
        client = cls.enterClassContext(TestClient(app, base_url=PUBLIC_URL))
        session = McpSession(client, f"/{mcp_secret}/mcp")
        session.initialize()

        cls.modes = {
            "local": asyncio.run(listed_over_mcp(local)),
            "demo": asyncio.run(listed_over_mcp(build_demo_server())),
            "hosted": session.result("tools/list")["tools"],
        }

    def each_tool(self):
        for mode, tools in self.modes.items():
            for tool in tools:
                yield mode, tool

    def test_every_tool_is_annotated_read_only(self):
        expected = READ_ONLY.model_dump(by_alias=True, mode="json", exclude_none=True)
        # The MCP spec makes destructiveHint default to true and gives it meaning only when
        # readOnlyHint is false. It is set to false so a client that reads it on its own still
        # sees a tool that changes nothing.
        self.assertIs(expected.get("readOnlyHint"), True)
        self.assertIs(expected.get("destructiveHint"), False)
        for mode, tool in self.each_tool():
            with self.subTest(mode=mode, tool=tool["name"]):
                self.assertEqual(tool.get("annotations"), expected)

    def test_names_are_snake_case_and_unique(self):
        # Every name register_tools asks for is listed once: none repeated, none dropped.
        self.assertCountEqual(self.registered, [tool["name"] for tool in self.modes["local"]])
        for mode, tools in self.modes.items():
            names = [tool["name"] for tool in tools]
            with self.subTest(mode=mode):
                self.assertEqual(len(names), len(set(names)), names)
                for name in names:
                    self.assertIsNotNone(SNAKE_CASE.fullmatch(name), name)

    def test_every_parameter_is_documented_under_args(self):
        for mode, tool in self.each_tool():
            with self.subTest(mode=mode, tool=tool["name"]):
                parameters = list(tool["inputSchema"].get("properties", {}))
                self.assertEqual(documented_args(tool["description"]), parameters)

    def test_descriptions_are_short(self):
        for mode, tool in self.each_tool():
            with self.subTest(mode=mode, tool=tool["name"]):
                description = inspect.cleandoc(tool.get("description", ""))
                self.assertTrue(description)
                self.assertLessEqual(len(description), MAX_DESCRIPTION_CHARS)

    def test_every_tool_has_a_short_title(self):
        for mode, tools in self.modes.items():
            titles = [tool.get("title") for tool in tools]
            with self.subTest(mode=mode):
                self.assertEqual(len(titles), len(set(titles)), titles)
            for tool in tools:
                with self.subTest(mode=mode, tool=tool["name"]):
                    title = tool.get("title")
                    self.assertIsInstance(title, str)
                    self.assertTrue(title.strip())
                    self.assertEqual(title, title.strip())
                    self.assertLessEqual(len(title), MAX_TITLE_CHARS)

    def test_summary_tools_list_an_output_schema(self):
        for mode, tools in self.modes.items():
            by_name = {tool["name"]: tool for tool in tools}
            for name in SUMMARY_TOOLS:
                with self.subTest(mode=mode, tool=name):
                    schema = by_name[name].get("outputSchema", {})
                    self.assertEqual(schema.get("type"), "object")
                    self.assertTrue(schema.get("properties"))

    def test_every_mode_lists_the_same_tools(self):
        local = {tool["name"]: tool for tool in self.modes["local"]}
        for mode in ("demo", "hosted"):
            with self.subTest(mode=mode):
                tools = {tool["name"]: tool for tool in self.modes[mode]}
                self.assertEqual(sorted(tools), sorted(local))
                # Descriptions, schemas and annotations too, not only the names.
                self.assertEqual(tools, local)


if __name__ == "__main__":
    unittest.main()
