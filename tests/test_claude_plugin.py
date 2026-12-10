"""The Claude Code plugin and its marketplace file stay valid and in step with the package.

The repository root is both the plugin and its marketplace: .claude-plugin/plugin.json,
.claude-plugin/marketplace.json and the skills under skills/. `claude plugin validate . --strict`
is the full check; these tests keep the rules from Claude Code's plugin manifest and marketplace
references that matter here, so CI needs no Claude Code install:
https://code.claude.com/docs/en/plugins/manifest-reference and
https://code.claude.com/docs/en/plugins/marketplace-reference (checked Dec 2026).
"""
import json
import re
import tomllib
import unittest
from pathlib import Path

import whoop_mcp
from whoop_mcp.cli import PACKAGE

ROOT = Path(__file__).resolve().parents[1]


def read_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


PLUGIN = read_json(".claude-plugin/plugin.json")
MARKETPLACE = read_json(".claude-plugin/marketplace.json")
MCP_JSON = read_json(".mcp.json")
MANIFEST = read_json("manifest.json")
PYPROJECT = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
SKILLS = sorted((ROOT / "skills").glob("*/SKILL.md"))

# plugin.json keys from the manifest reference's Fields table. Claude Code strips any other
# top-level key, and `claude plugin validate --strict` fails on it.
PLUGIN_KEYS = {
    "$schema", "name", "displayName", "version", "description", "author", "homepage",
    "repository", "license", "keywords", "metadata", "icon", "documentationUrl", "supportUrl",
    "privacyPolicyUrl", "termsOfServiceUrl", "defaultEnabled", "engines", "dependencies",
    "network", "userConfig", "types", "channels", "skills", "commands", "agents", "hooks",
    "mcpServers", "lspServers", "outputStyles", "workflows", "experimental",
}
# Entry fields that would add components to the plugin.json manifest, or that Claude Code
# ignores in an entry when the plugin has its own plugin.json.
ENTRY_COMPONENT_KEYS = {
    "commands", "agents", "skills", "hooks", "outputStyles", "themes",
    "mcpServers", "lspServers", "userConfig", "channels",
}
KEBAB = r"^[a-z0-9]+(?:-[a-z0-9]+)*$"
# Fields of the Agent Skills spec, the ones a skill can use outside Claude Code too.
SKILL_FIELDS = {"name", "description", "license", "compatibility", "metadata", "allowed-tools"}


def frontmatter(path: Path) -> dict[str, str]:
    """Top-level `key: value` lines between the opening and closing `---` of a SKILL.md."""
    lines = path.read_text(encoding="utf-8").splitlines()
    if not lines or lines[0] != "---" or "---" not in lines[1:]:
        raise AssertionError(f"{path}: frontmatter must start on line 1 and end with ---")
    fields = {}
    for line in lines[1:lines.index("---", 1)]:
        key, sep, value = line.partition(":")
        if sep and not line[0].isspace():
            fields[key.strip()] = value.strip()
    return fields


class PluginManifestTests(unittest.TestCase):
    def test_name_is_kebab_case_and_not_reserved(self):
        name = PLUGIN["name"]
        self.assertRegex(name, KEBAB)
        # `claude plugin validate` refuses or flags names that pass as Anthropic's own.
        self.assertFalse(name.startswith(("claude-", "anthropic-", "anthropics-", "cc-plugin-")))
        self.assertNotRegex(name, r"\b(claude|anthropics?)\b")

    def test_only_documented_fields_with_the_metadata_strict_validation_wants(self):
        self.assertEqual(set(PLUGIN) - PLUGIN_KEYS, set())
        for field in ("version", "description", "author"):
            self.assertTrue(PLUGIN.get(field), field)
        self.assertTrue(PLUGIN["author"].get("name"))
        self.assertTrue(PLUGIN["homepage"].startswith("https://"))
        self.assertIn("not affiliated with whoop", PLUGIN["description"].lower())

    def test_versions_agree_with_the_package(self):
        version = PYPROJECT["project"]["version"]
        self.assertEqual(PLUGIN["version"], version)
        self.assertEqual(whoop_mcp.__version__, version)
        # plugin.json's version wins over the entry's, and validate warns when both are set.
        for entry in MARKETPLACE["plugins"]:
            self.assertNotIn("version", entry)


class PluginServerTests(unittest.TestCase):
    def test_server_is_the_one_in_mcp_json(self):
        servers = PLUGIN["mcpServers"]
        # Claude Code also loads .mcp.json from the plugin root, which is the repository root.
        # The same name makes this entry replace that one instead of starting a second server.
        self.assertEqual(set(servers), set(MCP_JSON["mcpServers"]))
        for name, server in servers.items():
            without_env = {key: value for key, value in server.items() if key != "env"}
            self.assertEqual(without_env, MCP_JSON["mcpServers"][name])

    def test_server_runs_the_package_from_pypi(self):
        server = PLUGIN["mcpServers"]["whoop"]
        self.assertEqual(server["type"], "stdio")
        self.assertEqual(server["command"], "uvx")
        self.assertEqual(server["args"], [PACKAGE])
        self.assertEqual(PYPROJECT["project"]["name"], PACKAGE)
        self.assertIn(PACKAGE, PYPROJECT["project"]["scripts"])

    def test_credentials_come_from_the_environment(self):
        env = PLUGIN["mcpServers"]["whoop"]["env"]
        # The same variables the Claude Desktop extension sets.
        self.assertEqual(set(env), set(MANIFEST["server"]["mcp_config"]["env"]))
        for key, value in env.items():
            # Empty when unset, so Claude Code doesn't warn about a missing variable and the
            # server falls back to the credentials `whoop-mcp auth` saved.
            self.assertEqual(value, f"${{{key}:-}}")


class MarketplaceTests(unittest.TestCase):
    def test_required_fields_and_name(self):
        # Letters, digits, ".", "_" and "-", starting with a letter or digit, and no "..".
        name = MARKETPLACE["name"]
        self.assertRegex(name, r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
        self.assertNotIn("..", name)
        self.assertTrue(MARKETPLACE["owner"].get("name"))
        self.assertTrue(MARKETPLACE.get("description"))
        self.assertIn("not affiliated with whoop", MARKETPLACE["description"].lower())

    def test_one_entry_for_the_plugin_at_the_repository_root(self):
        (entry,) = MARKETPLACE["plugins"]
        # Installs fail with "not found in marketplace" when these two names differ.
        self.assertEqual(entry["name"], PLUGIN["name"])
        self.assertEqual(entry["source"], "./")
        self.assertEqual(entry["description"], PLUGIN["description"])
        # plugin.json is the only manifest: the entry adds no components to it.
        self.assertEqual(set(entry) & ENTRY_COMPONENT_KEYS, set())


class SkillTests(unittest.TestCase):
    def test_plugin_has_a_skill(self):
        self.assertTrue(SKILLS)

    def test_skills_follow_the_agent_skills_spec(self):
        for path in SKILLS:
            with self.subTest(skill=path.parent.name):
                fields = frontmatter(path)
                self.assertEqual(set(fields) - SKILL_FIELDS, set())
                self.assertEqual(fields.get("name"), path.parent.name)
                self.assertRegex(path.parent.name, KEBAB)
                self.assertTrue(fields.get("description"))

    def test_skills_name_only_tools_the_server_has(self):
        tools = {tool["name"] for tool in MANIFEST["tools"]}
        for path in SKILLS:
            with self.subTest(skill=path.parent.name):
                named = set(re.findall(r"`(get_[a-z_]+)`", path.read_text(encoding="utf-8")))
                self.assertTrue(named)
                self.assertEqual(named - tools, set())


class DocsTests(unittest.TestCase):
    def test_claude_code_guide_installs_this_plugin(self):
        guide = (ROOT / "docs" / "clients" / "claude-code.md").read_text(encoding="utf-8")
        plugin, marketplace = PLUGIN["name"], MARKETPLACE["name"]
        self.assertIn("/plugin marketplace add workblock100/whoop-mcp", guide)
        self.assertIn(f"/plugin install {plugin}@{marketplace}", guide)
        self.assertIn(f"claude plugin install {plugin} --marketplace workblock100/whoop-mcp", guide)
        for path in SKILLS:
            self.assertIn(f"/{plugin}:{path.parent.name}", guide)


if __name__ == "__main__":
    unittest.main()
