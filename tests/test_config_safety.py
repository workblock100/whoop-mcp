"""Secrets files that other users can open, and config folder variables that hold a relative path.

Everything whoop-mcp says about either goes to stderr: stdout is the MCP channel.
"""
import asyncio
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

from private_files import assert_owner_only, windows_access
from whoop_mcp import cli, client, config
from whoop_mcp.client import TokenStore

ROOT = Path(__file__).resolve().parents[1]
POSIX = os.name == "posix"
# Windows SIDs: Everyone, the Users group, Administrators; then made-up accounts for the
# tests that replace the access list reads.
EVERYONE, USERS, ADMINISTRATORS = "S-1-1-0", "S-1-5-32-545", "S-1-5-32-544"
ME, SOMEONE_ELSE = "S-1-5-21-1000-2000-3000-1001", "S-1-5-21-1000-2000-3000-1002"


def mode(path: Path) -> int:
    return stat.S_IMODE(path.stat().st_mode)


def open_to_others(path: Path, text: str = '{"refresh_token": "synthetic"}') -> Path:
    """A secrets file as a copy, a backup restore or an unzip can leave it: others can read it.

    POSIX: mode 0644. Windows: an entry that lets Everyone read it, beside the entries it
    inherits from its folder.
    """
    path.write_text(text, encoding="utf-8")
    if POSIX:
        os.chmod(path, 0o644)
    else:
        subprocess.run(["icacls", str(path), "/grant", f"*{EVERYONE}:R"], check=True,
                       capture_output=True)
    return path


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


class SimulatedWindowsTests(SafetyTestCase):
    """What ensure_private decides on Windows, with the access list calls replaced: runs on
    every system. WindowsAccessListTests runs the real calls on Windows."""

    def setUp(self):
        super().setUp()
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        self.path = self.tmp / "tokens.json"
        self.path.write_text('{"refresh_token": "synthetic"}', encoding="utf-8")
        self.enterContext(patch.object(sys, "platform", "win32"))
        # Elevated, as on CI: new files are owned by Administrators, not by your account.
        sids = {config.TOKEN_USER: ME, config.TOKEN_OWNER: ADMINISTRATORS}
        self.enterContext(patch.object(config, "_windows_token_sid", sids.__getitem__))
        self.made_private = self.enterContext(patch.object(config, "_make_windows_private"))

    def access_list(self, owner, others):
        """Make every existing file read as owned by `owner` and open to `others`."""
        def read(path):
            return (owner, list(others)) if path.exists() else None
        return patch.object(config, "_windows_access", read)

    def test_a_list_of_you_and_system_only_is_private(self):
        with self.access_list(ME, []):
            self.assertEqual(self.quietly(config.ensure_private, self.path), ("private", "", ""))
            self.assertIsNone(config.ensure_private(self.tmp / "missing.json"))
        self.made_private.assert_not_called()

    def test_a_file_you_own_gets_the_list_whoop_mcp_gives_its_own(self):
        for owner in (ME, ADMINISTRATORS):  # your account, or the owner your new files get
            with self.subTest(owner=owner), self.access_list(owner, [EVERYONE, USERS]):
                config._notice.cache_clear()
                self.made_private.reset_mock()
                found, out, err = self.quietly(config.ensure_private, self.path)
                self.assertEqual((found, out), ("tightened", ""))
                self.made_private.assert_called_once_with(self.path)
                self.assertIn(
                    f"other users could open {self.path} (access list not limited to you and "
                    "SYSTEM); changed it to you and SYSTEM only.", err,
                )

    def test_a_file_someone_else_owns_gets_the_icacls_command_that_fixes_it(self):
        with self.access_list(SOMEONE_ELSE, [EVERYONE, USERS, EVERYONE, None]):
            found, out, err = self.quietly(config.ensure_private, self.path)
        self.assertEqual((found, out), ("exposed", ""))
        self.made_private.assert_not_called()
        self.assertIn(f"warning: other users can open {self.path} (access list not limited to "
                      "you and SYSTEM), and the file isn't yours", err)
        self.assertIn(
            f'Have its owner run: icacls "{self.path}" /inheritance:r /grant:r *{ME}:F '
            f"*S-1-5-18:F /remove:g *{EVERYONE} *{USERS}\n", err,
        )

    def test_a_list_that_cannot_be_changed_is_reported(self):
        self.made_private.side_effect = PermissionError(13, "Access is denied")
        with self.access_list(ME, [USERS]):
            found, out, err = self.quietly(config.ensure_private, self.path)
        self.assertEqual((found, out), ("exposed", ""))
        self.assertIn("changing that failed (Access is denied). Run: icacls", err)

    def test_doctor_json_reports_windows_files_as_it_does_posix_ones(self):
        with self.access_list(ME, [USERS]):
            status, out, err = self.doctor("--json")
        self.assertEqual(status, 1)  # no credentials, so no WHOOP call
        data = json.loads(out)  # stdout is the JSON alone
        self.assertEqual((data["tokens_file"], data["credentials_file"]), ("tightened", None))
        self.assertIn(f"other users could open {self.path}", err)

    def test_an_access_list_that_cannot_be_read_is_unchecked_and_doctor_says_so(self):
        def unreadable(path):
            if path.exists():
                raise PermissionError(5, "Access is denied")
            return None

        with patch.object(config, "_windows_access", unreadable):
            self.assertEqual(self.quietly(config.ensure_private, self.path), ("unchecked", "", ""))
            status, out, err = self.doctor()
            _, json_out, _ = self.doctor("--json")
        self.made_private.assert_not_called()
        self.assertEqual(out, "")
        self.assertIn("Permissions:   not checked (Windows couldn't read a file's access list)", err)
        self.assertEqual(json.loads(json_out)["tokens_file"], "unchecked")


@unittest.skipUnless(os.name == "nt", "Windows access lists")
class WindowsAccessListTests(SafetyTestCase):
    """The real access list calls, checked with .NET's reading of the list (private_files.py)."""

    def setUp(self):
        super().setUp()
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)

    def test_a_file_whoop_mcp_wrote_is_private(self):
        path = config.token_path()
        config.write_private_json(path, {"refresh_token": "synthetic"})
        self.assertEqual(self.quietly(config.ensure_private, path), ("private", "", ""))
        self.assertIsNone(config.ensure_private(self.tmp / "missing.json"))

    def test_a_file_you_own_gets_the_list_whoop_mcp_gives_its_own(self):
        path = open_to_others(config.token_path())
        self.assertIn(f"{EVERYONE},Allow,inherited:False", windows_access(path)[2])
        found, out, err = self.quietly(config.ensure_private, path)
        self.assertEqual((found, out), ("tightened", ""))
        self.assertIn(f"other users could open {path} (access list not limited to you and "
                      "SYSTEM); changed it to you and SYSTEM only.", err)
        assert_owner_only(self, path)
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")),
                         {"refresh_token": "synthetic"})
        self.assertEqual(self.quietly(config.ensure_private, path), ("private", "", ""))

    def test_a_file_someone_else_owns_gets_an_icacls_command_that_works(self):
        path = open_to_others(config.token_path())
        read = config._windows_access

        def someone_elses(file):
            access = read(file)
            return access and (SOMEONE_ELSE, access[1])

        with patch.object(config, "_windows_access", someone_elses):
            found, out, err = self.quietly(config.ensure_private, path)
        self.assertEqual((found, out), ("exposed", ""))
        self.assertIn(f"{EVERYONE},Allow,inherited:False", windows_access(path)[2])  # unchanged
        self.assertIn("the file isn't yours", err)
        command = err.split("Have its owner run: ", 1)[1].strip()
        self.assertTrue(command.startswith(f'icacls "{path}" /inheritance:r '), command)
        done = subprocess.run(command, shell=True, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        assert_owner_only(self, path)

    def test_doctor_json_reports_each_file(self):
        # One file at a time: with both, doctor would call WHOOP.
        for name, key in (("tokens.json", "tokens_file"), ("credentials.json", "credentials_file")):
            with self.subTest(file=name):
                config._notice.cache_clear()
                path = open_to_others(self.tmp / name)
                status, out, err = self.doctor("--json")
                self.assertEqual(status, 1)
                self.assertEqual(json.loads(out)[key], "tightened")
                self.assertIn(f"other users could open {path}", err)
                assert_owner_only(self, path)
                _, out, err = self.doctor("--json")
                self.assertEqual(json.loads(out)[key], "private")
                self.assertEqual(err, "")
                path.unlink()


class TokenStoreTests(SafetyTestCase):
    """TokenStore checks its file the first time it finds it, so hosted mode's TOKEN_STORE_PATH
    is checked as local mode's token file is, and on every system."""

    def check_calls(self):
        return self.enterContext(patch.object(client, "ensure_private", wraps=config.ensure_private))

    def test_hosted_mode_checks_the_token_store_path(self):
        from whoop_mcp import hosted

        path = open_to_others(self.tmp / "tokens.json")
        _, out, err = self.quietly(lambda: hosted.build_app(
            client_id="test-client", client_secret="test-client-secret",
            public_url="https://whoop.example", mcp_secret="test-only-placeholder-secret-value",
            token_store_path=str(path),
        ))
        self.assertEqual(out, "")
        self.assertIn(f"other users could open {path}", err)
        assert_owner_only(self, path)

    def test_local_mode_checks_the_token_file_once(self):
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        path = open_to_others(config.token_path())
        checks = self.check_calls()
        whoop, out, err = self.quietly(cli._client, "synthetic-id", "synthetic-secret")
        self.addCleanup(asyncio.run, whoop.aclose())
        checks.assert_called_once_with(path)
        self.assertEqual(out, "")
        self.assertEqual(err.count("other users could open"), 1)
        assert_owner_only(self, path)

    def test_the_file_is_checked_once_not_on_each_re_read(self):
        path = open_to_others(self.tmp / "tokens.json")
        checks = self.check_calls()
        store, out, err = self.quietly(TokenStore, path)
        assert_owner_only(self, path)
        for token in ("synthetic-2", "synthetic-three"):
            config.write_private_json(path, {"refresh_token": token})  # another process's refresh
            self.assertEqual(asyncio.run(store.get())["refresh_token"], token)
        checks.assert_called_once_with(path)
        self.assertEqual(out, "")
        self.assertEqual(err.count("other users could open"), 1)

    def test_a_store_made_before_the_file_exists_checks_it_when_it_appears(self):
        path = self.tmp / "tokens.json"
        checks = self.check_calls()
        store = TokenStore(path)
        open_to_others(path)  # copied in while the server runs
        tokens, out, err = self.quietly(asyncio.run, store.get())
        self.assertEqual(tokens["refresh_token"], "synthetic")
        asyncio.run(store.get())  # unchanged on disk: not read, not checked
        self.assertEqual(checks.call_count, 2)  # no file at first, then the copied one
        self.assertEqual(out, "")
        self.assertIn(f"other users could open {path}", err)
        assert_owner_only(self, path)


class StdioServerTests(SafetyTestCase):
    """Start `python -m whoop_mcp` as an MCP client does: its notices must stay off stdout."""

    def test_the_server_starts_with_only_mcp_messages_on_stdout(self):
        base, launch = self.tmp / "base", self.tmp / "launch"
        launch.mkdir()
        folder = base / "whoop-mcp"
        folder.mkdir(parents=True)
        tokens = open_to_others(folder / "tokens.json")
        creds = open_to_others(
            folder / "credentials.json",
            '{"client_id": "synthetic-id", "client_secret": "synthetic-secret"}',
        )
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
        for path in (tokens, creds):  # each said once
            self.assertEqual(err.count(f"other users could open {path}"), 1, err)
            assert_owner_only(self, path)


if __name__ == "__main__":
    unittest.main()
