"""The summary tools' text content, pinned to what main returned before they had output types.

Each case in structured_cases.CASES calls one summary tool through FastMCP, as
test_tools_and_stdio.py does, with a real WhoopClient reading synthetic records through
httpx.MockTransport and the tools' clock fixed at structured_cases.NOW. The text content must
be exactly the case's file in tests/golden/.

After an intended change to a tool's output, rewrite the files with
WHOOP_MCP_UPDATE_GOLDEN=1 python -m unittest discover -s tests -p test_structured_output.py
and review the diff.
"""
import asyncio
import os
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

import httpx
from mcp.server.fastmcp import FastMCP
from structured_cases import CASES, DATA, NOW, golden_path, serve

from whoop_mcp import tools
from whoop_mcp.client import TokenStore, WhoopClient
from whoop_mcp.tools import register_tools

UPDATE = os.environ.get("WHOOP_MCP_UPDATE_GOLDEN") == "1"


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


if __name__ == "__main__":
    unittest.main()
