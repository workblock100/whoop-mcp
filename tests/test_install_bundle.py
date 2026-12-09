"""The Claude Desktop extension (manifest.json) and the one-click install links stay in sync
with the package, the tools and each other."""
import asyncio
import base64
import json
import os
import re
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path
from urllib.parse import unquote

import whoop_mcp
from whoop_mcp.cli import REPO_SPEC

ROOT = Path(__file__).resolve().parents[1]


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


MANIFEST = read_json("manifest.json")
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
# The files the PyPI description is built from (hatch-fancy-pypi-readme in pyproject.toml).
README_FILES = [
    fragment["path"]
    for fragment in PYPROJECT["tool"]["hatch"]["metadata"]["hooks"]["fancy-pypi-readme"]["fragments"]
    if "path" in fragment
]
WHOOP_ENTRY = read_json(".mcp.json")["mcpServers"]["whoop"]


class ManifestTests(unittest.TestCase):
    def test_versions_and_description_match_the_package(self):
        self.assertEqual(MANIFEST["version"], PYPROJECT["project"]["version"])
        self.assertEqual(MANIFEST["version"], whoop_mcp.__version__)
        self.assertEqual(MANIFEST["description"], read_json("server.json")["description"])

    def test_server_runs_the_entry_point_with_uv(self):
        server = MANIFEST["server"]
        self.assertEqual(MANIFEST["manifest_version"], "0.4")
        self.assertEqual(server["type"], "uv")
        self.assertTrue((ROOT / server["entry_point"]).is_file())
        config = server["mcp_config"]
        self.assertEqual(config["command"], "uv")
        self.assertEqual(config["args"], ["run", "--directory", "${__dirname}", server["entry_point"]])

    def test_credentials_are_optional_settings_passed_as_env(self):
        env = MANIFEST["server"]["mcp_config"]["env"]
        options = MANIFEST["user_config"]
        self.assertEqual(
            env,
            {
                "WHOOP_CLIENT_ID": "${user_config.whoop_client_id}",
                "WHOOP_CLIENT_SECRET": "${user_config.whoop_client_secret}",
            },
        )
        for key, option in options.items():
            self.assertFalse(option["required"], key)
            # An empty default makes the host pass "" rather than the raw placeholder,
            # so credentials saved by `whoop-mcp auth` are used.
            self.assertEqual(option["default"], "", key)
        self.assertTrue(options["whoop_client_secret"]["sensitive"])
        self.assertFalse(options["whoop_client_id"].get("sensitive", False))

    def test_icon_is_a_png(self):
        self.assertTrue((ROOT / MANIFEST["icon"]).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"))

    def test_pack_list_includes_everything_the_bundle_needs(self):
        lines = (ROOT / ".mcpbignore").read_text(encoding="utf-8").splitlines()
        included = {line[2:] for line in lines if line.startswith("!/")}
        self.assertIn("/*", lines)
        needed = {
            "manifest.json",
            MANIFEST["icon"],
            "pyproject.toml",
            *README_FILES,  # uv builds the project, which reads these and the license files
            *PYPROJECT["project"]["license-files"],
            "whoop_mcp",
            MANIFEST["server"]["entry_point"].split("/")[0],
        }
        self.assertEqual(included, needed)
        for name in needed:
            self.assertTrue((ROOT / name).exists(), name)


class InstallLinkTests(unittest.TestCase):
    def test_mcp_json_uses_the_documented_install_command(self):
        self.assertEqual(
            WHOOP_ENTRY,
            {"type": "stdio", "command": "uvx", "args": ["--from", REPO_SPEC, "whoop-mcp"]},
        )

    def test_cursor_link_installs_the_same_server(self):
        text = (ROOT / "docs/clients/cursor.md").read_text(encoding="utf-8")
        links = re.findall(r"cursor://anysphere\.cursor-deeplink/mcp/install\?name=whoop&config=([^)\s]+)", text)
        self.assertEqual(len(links), 2)  # the link and the copyable line
        self.assertEqual(len(set(links)), 1)
        config = json.loads(base64.b64decode(unquote(links[0])))
        self.assertEqual(config, WHOOP_ENTRY)

    def test_vscode_link_installs_the_same_server(self):
        text = (ROOT / "docs/clients/vscode.md").read_text(encoding="utf-8")
        links = re.findall(r"https://vscode\.dev/redirect\?url=([^)\s]+)", text)
        self.assertEqual(len(links), 1)
        target = unquote(links[0])
        prefix = "vscode:mcp/install?"
        self.assertTrue(target.startswith(prefix), target)
        config = json.loads(unquote(target[len(prefix):]))
        self.assertEqual(config, {"name": "whoop", **WHOOP_ENTRY})


class BundleServerTests(unittest.TestCase):
    def test_manifest_lists_every_tool(self):
        from mcp.server.fastmcp import FastMCP

        from whoop_mcp.client import TokenStore, WhoopClient
        from whoop_mcp.tools import register_tools

        with tempfile.TemporaryDirectory() as tmp:
            mcp = FastMCP("whoop-test")
            register_tools(mcp, WhoopClient("id", "secret", TokenStore(Path(tmp) / "tokens.json")))
            tools = asyncio.run(mcp.list_tools())
        registered = {t.name: t.description.strip().splitlines()[0] for t in tools}
        listed = {t["name"]: t["description"] for t in MANIFEST["tools"]}
        self.assertEqual(listed, registered)

    def test_entry_point_starts_the_stdio_server_from_source(self):
        """Runs mcpb/server.py without PYTHONPATH, from another folder, as uv would."""
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        entry = ROOT / MANIFEST["server"]["entry_point"]

        async def run():
            with tempfile.TemporaryDirectory() as home:
                env = dict(os.environ, WHOOP_MCP_HOME=home, WHOOP_CLIENT_ID="", WHOOP_CLIENT_SECRET="")
                env.pop("PYTHONPATH", None)
                params = StdioServerParameters(command=sys.executable, args=[str(entry)], env=env, cwd=home)
                async with stdio_client(params) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        tools = await session.list_tools()
                        result = await session.call_tool("get_profile", {})
                        return {t.name for t in tools.tools}, result

        names, result = asyncio.run(asyncio.wait_for(run(), 60))
        self.assertEqual(names, {t["name"] for t in MANIFEST["tools"]})
        self.assertTrue(result.isError)
        self.assertIn("whoop-mcp auth", result.content[0].text)


if __name__ == "__main__":
    unittest.main()
