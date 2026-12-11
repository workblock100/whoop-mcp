"""`whoop-mcp add CLIENT`, and the hint `whoop-mcp` prints when started from a terminal.

Every test works in a temporary folder that stands in for the home folder, AppData and the
whoop-mcp config folder, so no real client config is read or written.
"""
import asyncio
import io
import json
import os
import stat
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import MagicMock, patch

from whoop_mcp import cli, client_setup

ROOT = Path(__file__).resolve().parents[1]
WHOOP = {"command": "uvx", "args": ["mcp-whoop"]}
WHOOP_STDIO = {"type": "stdio", **WHOOP}
DEMO_STDIO = {"type": "stdio", "command": "uvx", "args": ["mcp-whoop", "demo"]}
HINT = "waiting for an MCP client"


class TempHome(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.home = self.root / "home"
        self.home.mkdir()
        self.env = {
            "APPDATA": str(self.root / "Roaming"),
            "LOCALAPPDATA": str(self.root / "Local"),
        }
        self.enterContext(patch.dict(os.environ, {"WHOOP_MCP_HOME": str(self.root / "whoop-mcp")}))
        os.environ.pop("TOKEN_STORE_PATH", None)

    def add(self, client, platform="darwin", **flags):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            status = client_setup.add_client(
                client, platform=platform, env=self.env, home=self.home, **flags
            )
        return status, out.getvalue(), err.getvalue()

    def desktop_config(self):
        return self.home / "Library" / "Application Support" / "Claude" / "claude_desktop_config.json"

    def files(self):
        return sorted(p.relative_to(self.root).as_posix() for p in self.root.rglob("*") if p.is_file())


class ConfigPathTests(TempHome):
    def test_each_client_uses_its_documented_path(self):
        roaming = Path(self.env["APPDATA"])
        support = self.home / "Library" / "Application Support"
        expected = {
            ("cursor", "darwin"): [self.home / ".cursor" / "mcp.json"],
            ("cursor", "win32"): [self.home / ".cursor" / "mcp.json"],
            ("cursor", "linux"): [self.home / ".cursor" / "mcp.json"],
            ("vscode", "darwin"): [support / "Code" / "User" / "mcp.json"],
            ("vscode", "win32"): [roaming / "Code" / "User" / "mcp.json"],
            ("vscode", "linux"): [self.home / ".config" / "Code" / "User" / "mcp.json"],
            ("claude-desktop", "darwin"): [support / "Claude" / "claude_desktop_config.json"],
            ("claude-desktop", "win32"): [roaming / "Claude" / "claude_desktop_config.json"],
            ("claude-desktop", "linux"): [],
        }
        for (client, platform), paths in expected.items():
            with self.subTest(client=client, platform=platform):
                self.assertEqual(client_setup.config_paths(client, platform, self.env, self.home), paths)

    def test_windows_without_appdata_uses_the_profile_folders(self):
        paths = client_setup.config_paths("claude-desktop", "win32", {}, self.home)
        self.assertEqual(
            paths, [self.home / "AppData" / "Roaming" / "Claude" / "claude_desktop_config.json"]
        )

    def test_store_install_copy_wins_only_when_it_exists(self):
        packages = Path(self.env["LOCALAPPDATA"]) / "Packages"
        tail = Path("LocalCache", "Roaming", "Claude", "claude_desktop_config.json")
        (packages / "Claude_pzs8sxrjxfjjc" / tail.parent).mkdir(parents=True)
        (packages / "NotClaude_abc" / tail.parent).mkdir(parents=True)
        (packages / "NotClaude_abc" / tail).write_text("{}", encoding="utf-8")
        # A package folder with no copy of the file: the app reads the real AppData one.
        paths = client_setup.config_paths("claude-desktop", "win32", self.env, self.home)
        self.assertEqual(paths, [Path(self.env["APPDATA"]) / "Claude" / "claude_desktop_config.json"])

        (packages / "Claude_pzs8sxrjxfjjc" / tail).write_text("{}", encoding="utf-8")
        paths = client_setup.config_paths("claude-desktop", "win32", self.env, self.home)
        self.assertEqual(paths, [packages / "Claude_pzs8sxrjxfjjc" / tail])

    def test_store_install_copy_is_the_file_changed(self):
        copy = (
            Path(self.env["LOCALAPPDATA"]) / "Packages" / "Claude_pzs8sxrjxfjjc" / "LocalCache"
            / "Roaming" / "Claude" / "claude_desktop_config.json"
        )
        copy.parent.mkdir(parents=True)
        copy.write_text('{"preferences": {"sidebarMode": "chat"}}', encoding="utf-8")
        status, out, _ = self.add("claude-desktop", platform="win32")
        self.assertEqual(status, 0)
        self.assertIn(str(copy), out)
        data = json.loads(copy.read_text(encoding="utf-8"))
        self.assertEqual(data, {"preferences": {"sidebarMode": "chat"}, "mcpServers": {"whoop": WHOOP}})
        self.assertFalse((Path(self.env["APPDATA"]) / "Claude").exists())


class AddJsonClientTests(TempHome):
    def test_creates_a_missing_file_with_only_the_whoop_entry(self):
        status, out, err = self.add("cursor")
        self.assertEqual((status, err), (0, ""))
        path = self.home / ".cursor" / "mcp.json"
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"mcpServers": {"whoop": WHOOP_STDIO}})
        self.assertEqual(self.files(), ["home/.cursor/mcp.json"])  # no backup of a new file
        self.assertIn(f"Added whoop to Cursor's config: {path}", out)
        self.assertIn("didn't exist, so whoop-mcp created it", out)
        self.assertIn("Restart Cursor", out)
        self.assertTrue(out.rstrip().endswith('Then ask: "How am I doing today?"'), out)

    def test_keeps_every_other_key_and_server_and_backs_up_first(self):
        path = self.desktop_config()
        path.parent.mkdir(parents=True)
        original = {
            "preferences": {"sidebarMode": "chat", "quickEntryShortcut": "off"},
            "mcpServers": {"files": {"command": "npx", "args": ["-y", "server-filesystem", "C:\\Users\\Zoë"]}},
            "globalShortcut": "",
        }
        raw = json.dumps(original, indent=2, ensure_ascii=False).encode("utf-8")
        path.write_bytes(raw)
        status, out, err = self.add("claude-desktop")
        self.assertEqual((status, err), (0, ""))
        data = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(list(data), ["preferences", "mcpServers", "globalShortcut"])
        self.assertEqual(data["preferences"], original["preferences"])
        self.assertEqual(data["globalShortcut"], "")
        self.assertEqual(data["mcpServers"], {**original["mcpServers"], "whoop": WHOOP})
        backups = list(path.parent.glob("claude_desktop_config.json.*.bak"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), raw)
        self.assertIn(f"The previous file is saved as {backups[0]}", out)
        self.assertIn("Quit Claude Desktop completely", out)
        self.assertEqual(sorted(p.name for p in path.parent.iterdir()), sorted([path.name, backups[0].name]))

    def test_second_run_changes_nothing_and_says_so(self):
        self.assertEqual(self.add("claude-desktop")[0], 0)
        path = self.desktop_config()
        before = path.read_bytes()
        status, out, err = self.add("claude-desktop")
        self.assertEqual((status, err), (0, ""))
        self.assertIn("already has this whoop entry", out)
        self.assertIn("Nothing changed", out)
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(list(path.parent.iterdir()), [path])  # no backup either

    def test_updates_an_old_entry_and_keeps_its_env(self):
        path = self.home / ".cursor" / "mcp.json"
        path.parent.mkdir()
        old = {"command": "python", "args": ["-m", "whoop_mcp"], "env": {"WHOOP_MCP_HOME": "/x"}}
        path.write_text(json.dumps({"mcpServers": {"whoop": old}}), encoding="utf-8")
        status, out, _ = self.add("cursor")
        self.assertEqual(status, 0)
        self.assertIn("Updated whoop in Cursor's config", out)
        entry = json.loads(path.read_text(encoding="utf-8"))["mcpServers"]["whoop"]
        self.assertEqual(entry, {**WHOOP_STDIO, "env": {"WHOOP_MCP_HOME": "/x"}})
        self.assertEqual(self.add("cursor")[1].count("Nothing changed"), 1)

    def test_invalid_json_is_refused_and_nothing_changes(self):
        path = self.home / ".cursor" / "mcp.json"
        path.parent.mkdir()
        raw = b'{\n  // my servers\n  "mcpServers": {}\n}\n'
        path.write_bytes(raw)
        status, out, err = self.add("cursor")
        self.assertEqual((status, out), (1, ""))
        self.assertIn(f"{path} isn't valid JSON (line 2", err)
        self.assertIn("The file was left as it was", err)
        self.assertIn('"mcpServers"', err)  # the snippet to add by hand
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(self.files(), ["home/.cursor/mcp.json"])

    def test_json_that_is_not_an_object_is_refused(self):
        path = self.home / ".cursor" / "mcp.json"
        path.parent.mkdir()
        for raw, message in (
            (b"[]", "doesn't hold a JSON object"),
            (b'{"mcpServers": ["whoop"]}', '"mcpServers" in'),
            (b"\xff\xfe{}", "isn't UTF-8 text"),
        ):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                status, _, err = self.add("cursor")
                self.assertEqual(status, 1)
                self.assertIn(message, err)
                self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(self.files(), ["home/.cursor/mcp.json"])

    def test_dry_run_prints_the_change_and_writes_nothing(self):
        status, out, _ = self.add("cursor", dry_run=True)
        self.assertEqual(status, 0)
        self.assertIn("Dry run: this would add whoop", out)
        self.assertIn('+      "type": "stdio",', out)
        self.assertIn("Nothing was written.", out)
        self.assertEqual(self.files(), [])
        self.assertFalse((self.home / ".cursor").exists())

        path = self.desktop_config()
        path.parent.mkdir(parents=True)
        raw = b'{"mcpServers": {"whoop": {"command": "whoop-mcp"}}}'
        path.write_bytes(raw)
        status, out, _ = self.add("claude-desktop", dry_run=True)
        self.assertEqual(status, 0)
        self.assertIn("Dry run: this would update whoop", out)
        self.assertIn(f"--- {path}", out)
        self.assertEqual(path.read_bytes(), raw)
        self.assertEqual(list(path.parent.iterdir()), [path])

    def test_vscode_gets_its_servers_format_and_keeps_its_tabs(self):
        path = self.home / ".config" / "Code" / "User" / "mcp.json"
        path.parent.mkdir(parents=True)
        path.write_text('{\n\t"servers": {},\n\t"inputs": []\n}', encoding="utf-8")
        status, out, _ = self.add("vscode", platform="linux")
        self.assertEqual(status, 0)
        text = path.read_text(encoding="utf-8")
        self.assertEqual(json.loads(text), {"servers": {"whoop": WHOOP_STDIO}, "inputs": []})
        self.assertIn('\n\t"servers": {\n\t\t"whoop": {', text)
        self.assertIn("default profile", out)
        self.assertIn("Restart VS Code", out)

    def test_demo_adds_whoop_demo_beside_whoop(self):
        self.add("cursor")
        status, out, _ = self.add("cursor", demo=True)
        self.assertEqual(status, 0)
        data = json.loads((self.home / ".cursor" / "mcp.json").read_text(encoding="utf-8"))
        self.assertEqual(data, {"mcpServers": {"whoop": WHOOP_STDIO, "whoop-demo": DEMO_STDIO}})
        self.assertIn("Added whoop-demo", out)
        self.assertIn("check that whoop-demo is switched on", out)
        self.assertNotIn("whoop-mcp auth", out)  # the demo needs no sign-in
        self.assertIn('Then ask: "How has my HRV moved over the last 30 days?"', out)

    def test_an_empty_file_or_a_bom_is_fine(self):
        path = self.home / ".cursor" / "mcp.json"
        path.parent.mkdir()
        for raw in (b"", b"  \n", b'\xef\xbb\xbf{"mcpServers": {}}'):
            with self.subTest(raw=raw):
                path.write_bytes(raw)
                self.assertEqual(self.add("cursor")[0], 0)
                self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"mcpServers": {"whoop": WHOOP_STDIO}})

    def test_sign_in_reminder_only_until_there_are_tokens(self):
        self.assertIn("run `whoop-mcp auth` first", self.add("cursor")[1])
        tokens = self.root / "whoop-mcp" / "tokens.json"
        tokens.parent.mkdir()
        tokens.write_text("{}", encoding="utf-8")
        self.assertNotIn("whoop-mcp auth", self.add("cursor")[1])

    @unittest.skipIf(sys.platform == "win32", "Windows has no POSIX mode bits")
    def test_file_and_backup_keep_the_files_mode(self):
        path = self.home / ".cursor" / "mcp.json"
        path.parent.mkdir()
        path.write_text("{}", encoding="utf-8")
        os.chmod(path, 0o640)
        self.assertEqual(self.add("cursor")[0], 0)
        (backup,) = path.parent.glob("mcp.json.*.bak")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
        self.assertEqual(stat.S_IMODE(backup.stat().st_mode), 0o640)

    def test_a_symlinked_config_stays_a_symlink(self):
        real = self.root / "dotfiles" / "mcp.json"
        real.parent.mkdir()
        real.write_text("{}", encoding="utf-8")
        link = self.home / ".cursor" / "mcp.json"
        link.parent.mkdir()
        try:
            link.symlink_to(real)
        except OSError:  # Windows without the right to create symlinks
            self.skipTest("can't create a symlink here")
        self.assertEqual(self.add("cursor")[0], 0)
        self.assertTrue(link.is_symlink())
        self.assertEqual(json.loads(real.read_text(encoding="utf-8")), {"mcpServers": {"whoop": WHOOP_STDIO}})

    def test_claude_desktop_without_a_documented_path_prints_the_snippet(self):
        status, out, err = self.add("claude-desktop", platform="linux")
        self.assertEqual((status, out), (1, ""))
        self.assertIn("macOS and Windows only", err)
        self.assertEqual(json.loads(err[err.index("{"):]), {"mcpServers": {"whoop": WHOOP}})
        self.assertEqual(self.files(), [])


class PrintCommandTests(TempHome):
    def test_codex_and_claude_code_get_their_own_command_and_nothing_is_written(self):
        commands = {
            ("codex", False): "codex mcp add whoop -- uvx mcp-whoop",
            ("codex", True): "codex mcp add whoop-demo -- uvx mcp-whoop demo",
            ("claude-code", False): "claude mcp add --transport stdio whoop -- uvx mcp-whoop",
            ("claude-code", True): "claude mcp add --transport stdio whoop-demo -- uvx mcp-whoop demo",
        }
        for (client, demo), command in commands.items():
            for dry_run in (False, True):
                with self.subTest(client=client, demo=demo, dry_run=dry_run):
                    status, out, err = self.add(client, demo=demo, dry_run=dry_run)
                    self.assertEqual((status, err), (0, ""))
                    self.assertIn(f"\n  {command}\n", out)
                    self.assertIn("Start a new", out)
                    self.assertIn("Then ask:", out)
        self.assertIn("config.toml", self.add("codex")[1])
        self.assertIn("--scope user", self.add("claude-code")[1])
        self.assertEqual(self.files(), [])


class CliTests(TempHome):
    def test_add_from_the_command_line(self):
        env = {"HOME": str(self.home), "USERPROFILE": str(self.home), **self.env}
        out = io.StringIO()
        with patch.dict(os.environ, env), redirect_stdout(out), redirect_stderr(io.StringIO()):
            self.assertEqual(cli.main(["add", "cursor", "--demo"]), 0)
            self.assertEqual(cli.main(["add", "cursor", "--demo", "--dry-run"]), 0)
        path = self.home / ".cursor" / "mcp.json"
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"mcpServers": {"whoop-demo": DEMO_STDIO}})
        self.assertIn("Nothing changed", out.getvalue())

    def test_an_unknown_client_is_a_usage_error(self):
        with redirect_stderr(io.StringIO()) as err, self.assertRaises(SystemExit) as stop:
            cli.main(["add", "notepad"])
        self.assertEqual(stop.exception.code, 2)
        self.assertIn("claude-desktop", err.getvalue())

    def test_help_lists_add(self):
        self.assertIn("add", cli.build_parser().format_help())


class FakeStdin(io.StringIO):
    def __init__(self, tty):
        super().__init__()
        self.tty = tty

    def isatty(self):
        return self.tty


class ServeHintTests(unittest.TestCase):
    """`whoop-mcp` with no command, started in a terminal, says what it is, then serves as usual."""

    def serve(self, stdin):
        server = MagicMock()
        err = io.StringIO()
        with (
            tempfile.TemporaryDirectory() as home,
            patch.dict(os.environ, {"WHOOP_MCP_HOME": home}),
            patch("sys.stdin", stdin),
            patch("whoop_mcp._sdk.Server", return_value=server),
            patch("whoop_mcp.tools.register_tools"),
            patch("whoop_mcp.resources.register_resources"),
            redirect_stderr(err),
        ):
            self.assertEqual(cli.main([]), 0)
        server.run.assert_called_once_with(transport="stdio")
        return err.getvalue()

    def test_terminal_gets_one_hint_and_the_server_still_runs(self):
        err = self.serve(FakeStdin(tty=True))
        self.assertEqual(err.count(HINT), 1)
        for command in ("whoop-mcp --help", "whoop-mcp auth", "whoop-mcp add", "whoop-mcp demo"):
            self.assertIn(command, err)

    def test_a_pipe_gets_no_hint(self):
        self.assertNotIn(HINT, self.serve(FakeStdin(tty=False)))

    def test_no_stdin_gets_no_hint(self):
        self.assertNotIn(HINT, self.serve(None))

    def test_an_mcp_client_sees_no_hint(self):
        """Launch `python -m whoop_mcp` as a client does, over pipes, and read its stderr."""
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        async def run(errlog):
            with tempfile.TemporaryDirectory() as home:
                env = dict(os.environ, WHOOP_MCP_HOME=home, PYTHONPATH=str(ROOT))
                env.pop("WHOOP_CLIENT_ID", None)
                env.pop("WHOOP_CLIENT_SECRET", None)
                params = StdioServerParameters(command=sys.executable, args=["-m", "whoop_mcp"], env=env)
                async with stdio_client(params, errlog=errlog) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        return await session.list_tools()

        with tempfile.TemporaryFile("w+", encoding="utf-8") as errlog:
            tools = asyncio.run(asyncio.wait_for(run(errlog), 60))
            errlog.seek(0)
            stderr = errlog.read()
        self.assertIn("get_today", {t.name for t in tools.tools})
        self.assertIn("no WHOOP credentials found", stderr)  # stderr was captured
        self.assertNotIn(HINT, stderr)


if __name__ == "__main__":
    unittest.main()
