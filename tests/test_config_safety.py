"""Secrets files that other users can open, and config folder variables that hold a relative path.

Everything whoop-mcp says about either goes to stderr: stdout is the MCP channel.
"""
import io
import json
import os
import queue
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from whoop_mcp import cli, config

ROOT = Path(__file__).resolve().parents[1]
POSIX = os.name == "posix"


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


class SafetyTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ))  # restores every variable afterwards
        for key in ("WHOOP_MCP_HOME", "XDG_CONFIG_HOME", "APPDATA", "TOKEN_STORE_PATH",
                    "WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET"):
            os.environ.pop(key, None)
        config._notice.cache_clear()  # each test sees its own notices
        self.addCleanup(config._notice.cache_clear)

    def quietly(self, call, *args):
        """Run call(*args); return (its result, stdout, stderr)."""
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            result = call(*args)
        return result, out.getvalue(), err.getvalue()

    def doctor(self, *flags):
        return self.quietly(cli.main, ["doctor", *flags])


class RelativeFolderTests(SafetyTestCase):
    def test_a_relative_xdg_config_home_is_ignored_as_the_spec_says(self):
        for value in ("relative/config", "~/.config"):  # nothing expands ~ in an MCP client's env
            with self.subTest(value=value), patch.object(sys, "platform", "linux"):
                config._notice.cache_clear()
                os.environ["XDG_CONFIG_HOME"] = value
                folder, out, err = self.quietly(config.config_dir)
                self.assertEqual(folder, Path.home() / ".config" / "whoop-mcp")
                self.assertEqual(out, "")
                self.assertIn(f"ignoring XDG_CONFIG_HOME={value!r}: it isn't a full path", err)
                self.assertIn(f"Using {folder}.", err)
                self.assertEqual(config.ignored_settings(), ["XDG_CONFIG_HOME"])
                # Said once per process, not each time a path is looked up.
                _, _, again = self.quietly(config.token_path)
                self.assertEqual(again, "")

    def test_a_relative_appdata_is_ignored_on_windows(self):
        os.environ["APPDATA"] = "${APPDATA}"  # an unexpanded placeholder from a client's log
        with patch.object(sys, "platform", "win32"):
            folder, out, err = self.quietly(config.config_dir)
            self.assertEqual(config.ignored_settings(), ["APPDATA"])
        self.assertEqual(folder, Path.home() / "AppData" / "Roaming" / "whoop-mcp")
        self.assertEqual(out, "")
        self.assertIn("ignoring APPDATA='${APPDATA}'", err)

    def test_a_relative_whoop_mcp_home_falls_back_to_the_usual_folder(self):
        base = self.tmp / "base"
        os.environ.update(WHOOP_MCP_HOME="whoop-data", XDG_CONFIG_HOME=str(base), APPDATA=str(base))
        folder, out, err = self.quietly(config.config_dir)
        self.assertEqual(folder, base / "whoop-mcp")
        self.assertEqual(config.token_path(), base / "whoop-mcp" / "tokens.json")
        self.assertEqual(config.credentials_path(), base / "whoop-mcp" / "credentials.json")
        self.assertEqual(config.ignored_settings(), ["WHOOP_MCP_HOME"])
        self.assertEqual(out, "")
        self.assertIn("ignoring WHOOP_MCP_HOME='whoop-data'", err)

    def test_full_paths_and_a_home_relative_whoop_mcp_home_are_used_silently(self):
        os.environ["XDG_CONFIG_HOME"] = "relative"  # not consulted: WHOOP_MCP_HOME wins
        os.environ["WHOOP_MCP_HOME"] = "~/whoop-data"
        folder, out, err = self.quietly(config.config_dir)
        self.assertEqual(folder, Path.home() / "whoop-data")
        self.assertEqual(config.ignored_settings(), [])
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        folder, out2, err2 = self.quietly(config.config_dir)
        self.assertEqual(folder, self.tmp)
        self.assertEqual(out + err + out2 + err2, "")

    def test_nothing_is_saved_under_the_folder_whoop_mcp_starts_in(self):
        launch = self.tmp / "launch"
        launch.mkdir()
        cwd = os.getcwd()
        os.chdir(launch)
        self.addCleanup(os.chdir, cwd)
        base = self.tmp / "base"
        os.environ.update(WHOOP_MCP_HOME="whoop-data", XDG_CONFIG_HOME=str(base), APPDATA=str(base))
        path, out, _ = self.quietly(config.save_credentials, "synthetic-id", "synthetic-secret")
        self.assertEqual(path, base / "whoop-mcp" / "credentials.json")
        self.assertEqual(config.saved_credentials(), ("synthetic-id", "synthetic-secret"))
        self.assertEqual(list(launch.iterdir()), [])
        self.assertEqual(out, "")

    def test_doctor_reports_an_ignored_setting(self):
        base = self.tmp / "base"
        os.environ.update(WHOOP_MCP_HOME="whoop-data", XDG_CONFIG_HOME=str(base), APPDATA=str(base))
        status, out, err = self.doctor("--json")
        self.assertEqual(status, 1)  # nothing saved yet
        data = json.loads(out)  # stdout is the JSON alone
        self.assertEqual(data["ignored_settings"], ["WHOOP_MCP_HOME"])
        self.assertEqual(data["config_dir"], str(base / "whoop-mcp"))
        self.assertIn("ignoring WHOOP_MCP_HOME='whoop-data'", err)
        config._notice.cache_clear()
        status, out, err = self.doctor()
        self.assertEqual(out, "")
        self.assertIn("ignoring WHOOP_MCP_HOME='whoop-data'", err)
        self.assertIn(f"Config folder: {base / 'whoop-mcp'}", err)

    def test_doctor_json_lists_no_ignored_settings_when_there_are_none(self):
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        _, out, err = self.doctor("--json")
        data = json.loads(out)
        self.assertEqual(data["ignored_settings"], [])
        self.assertIsNone(data["tokens_file"])
        self.assertIsNone(data["credentials_file"])
        self.assertEqual(err, "")


@unittest.skipUnless(POSIX, "POSIX permission bits")
class OpenFileTests(SafetyTestCase):
    def setUp(self):
        super().setUp()
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)

    def open_file(self, path: Path, permissions: int = 0o644) -> Path:
        """A secrets file as a copy, a backup restore or an unzip can leave it."""
        path.write_text('{"refresh_token": "synthetic"}', encoding="utf-8")
        os.chmod(path, permissions)
        return path

    def test_a_file_you_own_is_made_private(self):
        for permissions in (0o644, 0o640, 0o604, 0o660, 0o666):
            with self.subTest(permissions=oct(permissions)):
                path = self.open_file(self.tmp / f"tokens-{permissions:o}.json", permissions)
                found, out, err = self.quietly(config.ensure_private, path)
                self.assertEqual(found, "tightened")
                self.assertEqual(mode(path), 0o600)
                self.assertEqual(out, "")
                self.assertIn(f"other users could open {path} (mode {permissions:04o})", err)
                self.assertIn("changed it to 0600", err)
                found, out, err = self.quietly(config.ensure_private, path)
                self.assertEqual((found, out, err), ("private", "", ""))

    def test_a_private_or_missing_file_is_left_alone(self):
        for permissions in (0o600, 0o400):
            with self.subTest(permissions=oct(permissions)):
                path = self.open_file(self.tmp / "tokens.json", permissions)
                self.assertEqual(self.quietly(config.ensure_private, path), ("private", "", ""))
                self.assertEqual(mode(path), permissions)
        missing = self.tmp / "missing.json"
        self.assertEqual(self.quietly(config.ensure_private, missing), (None, "", ""))

    def test_a_file_someone_else_owns_is_reported_not_changed(self):
        path = self.open_file(self.tmp / "tokens.json")
        someone_else = path.stat().st_uid + 1
        with patch.object(config.os, "geteuid", return_value=someone_else), \
                patch.object(config.os, "chmod") as chmod:
            found, out, err = self.quietly(config.ensure_private, path)
        self.assertEqual(found, "exposed")
        chmod.assert_not_called()
        self.assertEqual(mode(path), 0o644)
        self.assertEqual(out, "")
        self.assertIn(f"warning: other users can open {path} (mode 0644)", err)
        self.assertIn("the file isn't yours", err)
        self.assertIn("Have its owner run: chmod 600", err)

    def test_a_file_that_cannot_be_changed_is_reported(self):
        path = self.open_file(self.tmp / "tokens.json")
        refused = PermissionError(1, "Operation not permitted")
        with patch.object(config.os, "chmod", side_effect=refused):
            found, out, err = self.quietly(config.ensure_private, path)
        self.assertEqual(found, "exposed")
        self.assertEqual(out, "")
        self.assertIn("changing that failed (Operation not permitted). Run: chmod 600", err)

    def test_saved_credentials_are_made_private_when_they_are_loaded(self):
        path = self.open_file(config.credentials_path())
        path.write_text('{"client_id": "synthetic-id", "client_secret": "synthetic-secret"}',
                        encoding="utf-8")
        creds, out, err = self.quietly(config.load_credentials)
        self.assertEqual(creds, ("synthetic-id", "synthetic-secret"))
        self.assertEqual(mode(path), 0o600)
        self.assertEqual(out, "")
        self.assertIn(f"other users could open {path}", err)
        self.assertNotIn("synthetic-secret", err)

    def test_doctor_tightens_and_reports_each_file(self):
        # One file at a time: with both, doctor would call WHOOP.
        for name, key in (("tokens.json", "tokens_file"), ("credentials.json", "credentials_file")):
            with self.subTest(file=name):
                config._notice.cache_clear()
                path = self.open_file(self.tmp / name)
                status, out, err = self.doctor("--json")
                self.assertEqual(status, 1)
                data = json.loads(out)  # stdout is the JSON alone
                self.assertEqual(data[key], "tightened")
                self.assertEqual(mode(path), 0o600)
                self.assertIn(f"other users could open {path}", err)
                _, out, err = self.doctor("--json")
                self.assertEqual(json.loads(out)[key], "private")
                self.assertEqual(err, "")
                os.chmod(path, 0o644)
                config._notice.cache_clear()
                status, out, err = self.doctor()
                self.assertEqual(out, "")
                self.assertIn(f"other users could open {path}", err)
                self.assertNotIn("Permissions:", err)  # the Windows note only
                path.unlink()

    def test_doctor_json_reports_a_file_it_could_not_fix(self):
        path = self.open_file(self.tmp / "tokens.json")
        with patch.object(config.os, "geteuid", return_value=path.stat().st_uid + 1):
            _, out, err = self.doctor("--json")
        self.assertEqual(json.loads(out)["tokens_file"], "exposed")
        self.assertIn("warning: other users can open", err)
        self.assertEqual(mode(path), 0o644)


class WindowsTests(SafetyTestCase):
    def test_windows_files_are_not_checked_and_doctor_says_so(self):
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        path = self.tmp / "tokens.json"
        path.write_text("{}", encoding="utf-8")
        before = mode(path)
        with patch.object(sys, "platform", "win32"):
            self.assertEqual(self.quietly(config.ensure_private, path), ("unchecked", "", ""))
            self.assertEqual(config.ensure_private(self.tmp / "missing.json"), None)
            status, out, err = self.doctor()
            _, json_out, _ = self.doctor("--json")
        self.assertEqual(mode(path), before)  # nothing was changed
        self.assertEqual(out, "")
        self.assertIn("Permissions:   not checked on Windows", err)
        self.assertEqual(json.loads(json_out)["tokens_file"], "unchecked")


class StdioServerTests(SafetyTestCase):
    """Start `python -m whoop_mcp` as an MCP client does: its notices must stay off stdout."""

    def test_the_server_starts_with_only_mcp_messages_on_stdout(self):
        base, launch = self.tmp / "base", self.tmp / "launch"
        launch.mkdir()
        folder = base / "whoop-mcp"
        folder.mkdir(parents=True)
        tokens, creds = folder / "tokens.json", folder / "credentials.json"
        tokens.write_text('{"refresh_token": "synthetic"}', encoding="utf-8")
        creds.write_text('{"client_id": "synthetic-id", "client_secret": "synthetic-secret"}',
                         encoding="utf-8")
        if POSIX:
            os.chmod(tokens, 0o644)
            os.chmod(creds, 0o644)
        env = dict(os.environ, PYTHONPATH=str(ROOT), WHOOP_MCP_HOME="whoop-data",
                   XDG_CONFIG_HOME=str(base), APPDATA=str(base))
        server = subprocess.Popen(
            [sys.executable, "-m", "whoop_mcp"], cwd=launch, env=env,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
        )
        for close in (server.stdout.close, server.stderr.close, server.stdin.close):
            self.addCleanup(close)
        self.addCleanup(server.wait)
        self.addCleanup(server.kill)  # runs first: ends a read still waiting on stdout
        initialize = {
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": "2025-06-18", "capabilities": {},
                       "clientInfo": {"name": "test", "version": "0"}},
        }
        server.stdin.write(json.dumps(initialize).encode() + b"\n")
        server.stdin.flush()
        lines = queue.Queue()
        threading.Thread(target=lambda: lines.put(server.stdout.readline()), daemon=True).start()
        first = lines.get(timeout=60)
        if not first:
            server.wait(timeout=30)
            self.fail(f"The server exited before replying: {server.stderr.read().decode()}")
        reply = json.loads(first)  # a notice here would not be JSON
        self.assertEqual((reply["jsonrpc"], reply["id"]), ("2.0", 1))
        self.assertIn("serverInfo", reply["result"])
        server.stdin.close()
        try:
            server.wait(timeout=30)
        except subprocess.TimeoutExpired:
            server.kill()
            server.wait()
        for line in server.stdout.read().splitlines():
            if line.strip():
                self.assertEqual(json.loads(line)["jsonrpc"], "2.0")
        err = server.stderr.read().decode()
        self.assertIn("ignoring WHOOP_MCP_HOME='whoop-data'", err)
        self.assertNotIn("no WHOOP credentials", err)  # found in the usual folder
        self.assertEqual(list(launch.iterdir()), [])
        if POSIX:
            self.assertIn(f"other users could open {tokens}", err)
            self.assertIn(f"other users could open {creds}", err)
            self.assertEqual((mode(tokens), mode(creds)), (0o600, 0o600))


if __name__ == "__main__":
    unittest.main()
