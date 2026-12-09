"""The Codex plugin files are valid for Codex and agree with the package and each other.

The plugin is the whole repository: plugin.json (an Agent Plugins 1.0.0 manifest, which Codex
reads first), mcp.json (the server it starts), skills/ and .codex-plugin/plugin.json, which Codex
reads only for its `interface` (the name, descriptions and icon it shows) because plugin.json has
no `extensions.com.openai`. .agents/plugins/marketplace.json makes the repository a marketplace,
so `codex plugin marketplace add workblock100/whoop-mcp` works. Most rules checked here are the
ones Codex CLI 0.175.0 applies when it loads these files (codex-rs/core-plugins and
codex-rs/codex-mcp in openai/codex). The codex-cli job in .github/workflows/examples.yml installs
the plugin with the current Codex CLI and checks that Codex lists its server and puts its skill
in the model's prompt.
"""
import ast
import json
import re
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PLUGIN_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json"
MCP_SCHEMA = "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json"
# Fields of an Agent Plugins manifest; Codex ignores any other with a warning.
PLUGIN_FIELDS = {
    "$schema", "name", "version", "description", "author", "homepage",
    "repository", "license", "keywords", "extensions",
}
IDENTITY_FIELDS = ("name", "version", "description", "author", "homepage", "repository", "license", "keywords")
# Codex caps interface.defaultPrompt at 3 prompts of 512 characters; skill names at 64.
MAX_PROMPTS, MAX_PROMPT_LEN, MAX_SKILL_NAME_LEN = 3, 512, 64
# The awesome-codex-plugins catalog rejects icons over 50 KB.
MAX_ICON_BYTES = 50 * 1024


def read_json(name):
    return json.loads((ROOT / name).read_text(encoding="utf-8"))


PLUGIN = read_json("plugin.json")
OVERLAY = read_json(".codex-plugin/plugin.json")
MCP = read_json("mcp.json")
MARKETPLACE = read_json(".agents/plugins/marketplace.json")
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["project"]


def valid_plugin_name(name):
    """Codex's rule for an Agent Plugins name (is_valid_agent_plugin_name)."""
    return (
        isinstance(name, str)
        and 0 < len(name) <= 64
        and "--" not in name
        and ".." not in name
        and re.fullmatch(r"[a-z0-9.-]+", name) is not None
        and name[0].isalnum()
        and name[-1].isalnum()
    )


def server_tools():
    """{tool name: parameter names} for every tool registered in whoop_mcp/tools.py."""
    tree = ast.parse((ROOT / "whoop_mcp" / "tools.py").read_text(encoding="utf-8"))
    tools = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.AsyncFunctionDef | ast.FunctionDef) and any(
            isinstance(d, ast.Call) and getattr(d.func, "attr", None) == "tool"
            for d in node.decorator_list
        ):
            tools[node.name] = {arg.arg for arg in node.args.args}
    return tools


def frontmatter(text):
    """The `key: value` lines between the opening and closing --- of a SKILL.md."""
    match = re.match(r"---\n(.*?)\n---\n", text, re.S)
    if match is None:
        return None
    fields = {}
    for line in match.group(1).splitlines():
        key, sep, value = line.partition(":")
        if sep and not line.startswith(" "):
            fields[key.strip()] = value.strip()
    return fields


class ManifestTests(unittest.TestCase):
    def test_root_manifest_is_an_agent_plugins_manifest(self):
        self.assertEqual(PLUGIN["$schema"], PLUGIN_SCHEMA)
        self.assertLessEqual(set(PLUGIN), PLUGIN_FIELDS)
        self.assertTrue(valid_plugin_name(PLUGIN["name"]), PLUGIN["name"])
        for field in ("version", "description", "homepage", "repository", "license"):
            self.assertIsInstance(PLUGIN[field], str)
            self.assertTrue(PLUGIN[field].strip(), field)
        # Codex rejects an author with any other key.
        self.assertLessEqual(set(PLUGIN["author"]), {"name", "email", "url"})
        self.assertTrue(all(isinstance(k, str) and k for k in PLUGIN["keywords"]))

    def test_root_manifest_leaves_the_interface_to_the_overlay(self):
        # With extensions.com.openai in plugin.json, Codex would ignore .codex-plugin/plugin.json.
        self.assertNotIn("extensions", PLUGIN)

    def test_version_and_license_match_the_package(self):
        self.assertEqual(PLUGIN["version"], PYPROJECT["version"])
        self.assertEqual(PLUGIN["license"], PYPROJECT["license"])
        self.assertEqual(PLUGIN["repository"], PYPROJECT["urls"]["Source"])

    def test_overlay_repeats_the_identity_of_the_root_manifest(self):
        # Codex takes these from plugin.json; tools that read only .codex-plugin/plugin.json
        # (older Codex releases, plugin scanners) must see the same values.
        for field in IDENTITY_FIELDS:
            self.assertEqual(OVERLAY.get(field), PLUGIN[field], field)
        self.assertEqual(OVERLAY["skills"], "./skills/")
        self.assertEqual(OVERLAY["mcpServers"], "./mcp.json")

    def test_interface(self):
        interface = OVERLAY["interface"]
        for field in ("displayName", "shortDescription", "longDescription", "developerName", "category"):
            self.assertIsInstance(interface[field], str)
            self.assertTrue(interface[field].strip(), field)
        self.assertIn("not affiliated with WHOOP", interface["longDescription"])
        self.assertEqual(interface["capabilities"], ["Read"])
        for field in ("websiteURL", "privacyPolicyURL"):
            self.assertTrue(interface[field].startswith("https://"), field)
        prompts = interface["defaultPrompt"]
        self.assertLessEqual(len(prompts), MAX_PROMPTS)
        for prompt in prompts:
            self.assertTrue(0 < len(prompt) <= MAX_PROMPT_LEN, prompt)

    def test_icons_are_small_files_inside_the_plugin(self):
        for field in ("composerIcon", "logo"):
            path = OVERLAY["interface"][field]
            self.assertTrue(path.startswith("./"), f"{field} must start with ./")
            file = (ROOT / path).resolve()
            self.assertTrue(file.is_relative_to(ROOT), field)
            self.assertTrue(file.is_file(), field)
            self.assertLessEqual(file.stat().st_size, MAX_ICON_BYTES, field)

    def test_privacy_policy_is_this_repository_s_page(self):
        url = OVERLAY["interface"]["privacyPolicyURL"]
        prefix = f"{PLUGIN['repository']}/blob/main/"
        self.assertTrue(url.startswith(prefix), url)
        self.assertTrue((ROOT / url[len(prefix):]).is_file(), url)


class McpConfigTests(unittest.TestCase):
    def test_mcp_json_follows_the_agent_plugins_schema(self):
        # Codex refuses unknown keys in the file and in each stdio server.
        self.assertEqual(set(MCP), {"$schema", "mcpServers"})
        self.assertEqual(MCP["$schema"], MCP_SCHEMA)
        for name, server in MCP["mcpServers"].items():
            self.assertLessEqual(set(server), {"type", "command", "args", "env", "cwd"}, name)
            self.assertEqual(server["type"], "stdio", name)
            # Codex accepts a bare executable name or a ./ path inside the plugin.
            self.assertNotRegex(server["command"], r"[/\\]", name)
            self.assertTrue(all(isinstance(arg, str) for arg in server["args"]), name)

    def test_plugin_starts_the_same_server_as_the_other_configs(self):
        plugin = MCP["mcpServers"]["whoop"]
        mcp_json = read_json(".mcp.json")["mcpServers"]["whoop"]
        codex = tomllib.loads((ROOT / "examples/codex/config.toml").read_text(encoding="utf-8"))
        codex = codex["mcp_servers"]["whoop"]
        expected = [plugin["command"], *plugin["args"]]
        self.assertEqual([mcp_json["command"], *mcp_json["args"]], expected)
        self.assertEqual([codex["command"], *codex["args"]], expected)
        self.assertEqual(set(MCP["mcpServers"]), {"whoop"})


class SkillTests(unittest.TestCase):
    def test_every_skill_has_valid_frontmatter(self):
        skills = sorted((ROOT / "skills").glob("*/SKILL.md"))
        self.assertTrue(skills)
        for path in skills:
            fields = frontmatter(path.read_text(encoding="utf-8"))
            self.assertIsNotNone(fields, f"{path}: no frontmatter between --- lines")
            self.assertEqual(fields.get("name"), path.parent.name, path)
            self.assertLessEqual(len(fields["name"]), MAX_SKILL_NAME_LEN, path)
            self.assertTrue(fields.get("description"), f"{path}: empty description")

    def test_skills_call_tools_and_parameters_the_server_has(self):
        tools = server_tools()
        self.assertIn("get_weekly_summary", tools)
        for path in sorted((ROOT / "skills").glob("*/SKILL.md")):
            text = path.read_text(encoding="utf-8")
            named = set(re.findall(r"`(get_[a-z_]+)`", text))
            self.assertTrue(named, path)
            for tool in named:
                self.assertIn(tool, tools, f"{path}: no tool named {tool}")
            for tool, parameter in re.findall(r"`(get_[a-z_]+)` with `([a-z_]+)` set to", text):
                self.assertIn(parameter, tools[tool], f"{path}: {tool} has no parameter {parameter}")


class MarketplaceTests(unittest.TestCase):
    def test_marketplace_lists_this_repository_as_the_plugin(self):
        # Codex allows letters, digits, - and _ in a marketplace name (validate_plugin_segment).
        self.assertRegex(MARKETPLACE["name"], r"^[A-Za-z0-9_-]+$")
        (entry,) = MARKETPLACE["plugins"]
        self.assertEqual(entry["name"], PLUGIN["name"])
        # Local paths are relative to the folder that holds .agents/, the repository root.
        self.assertEqual(entry["source"], {"source": "local", "path": "./"})
        self.assertEqual(entry["policy"]["installation"], "AVAILABLE")
        self.assertIn(entry["policy"]["authentication"], {"ON_INSTALL", "ON_USE"})
        self.assertTrue(entry["category"])


if __name__ == "__main__":
    unittest.main()
