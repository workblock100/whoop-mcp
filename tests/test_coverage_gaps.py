"""Behaviour that the rest of the suite left unmeasured, found from CI's coverage report.

Each test checks something a user relies on: where files live, what happens to a damaged
credentials file, every way `whoop-mcp auth` gets its values, the stdio and demo servers as
the CLI starts them, sign-out where files can't be locked, the edges of the demo data, and
unusual records in the strain pairing.
The launches run in process (FastMCP.run replaced) so coverage counts them; the stdio tests
in other files launch the same commands as real processes. Synthetic values only, no network.
"""
import asyncio
import base64
import contextlib
import errno
import io
import json
import os
import runpy
import sys
import tempfile
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qsl

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.types import CallToolResult, TextContent

from private_files import assert_owner_only
from test_cli_signin import (
    CLIENT_ID,
    CLIENT_SECRET,
    ENV_CREDENTIALS,
    Browser,
    CliTestCase,
    FakeWhoop,
    free_port,
)
from test_summary import cycle_rec, sleep_rec
from whoop_mcp import cli, config, demo, tools
from whoop_mcp.client import WhoopAuthError
from whoop_mcp.demo import (
    CYCLE_PATH,
    DEMO_NOTICE,
    DEMO_NOW_ENV,
    RECOVERY_PATH,
    SLEEP_PATH,
    DemoWhoopClient,
    build_demo_data,
    cycle_id,
    with_demo_notice,
)
from whoop_mcp.local_auth import wait_for_callback
from whoop_mcp.summary import pair_strain_with_next_night

NOW = datetime(2026, 3, 18, 15, 30, tzinfo=timezone.utc)
REAL_CLIENT = cli._client  # taken at import, before any test replaces it


def run_cli(*argv):
    """(exit status, stdout, stderr) of `whoop-mcp argv...` run in this process."""
    out, err = io.StringIO(), io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        status = cli.main(list(argv))
    return status, out.getvalue(), err.getvalue()


# --- Where files live, and damaged files ------------------------------------------------


class ConfigFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ))  # restores every variable afterwards
        for key in ("WHOOP_MCP_HOME", "XDG_CONFIG_HOME", "APPDATA", "TOKEN_STORE_PATH",
                    "WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET", "WHOOP_REDIRECT_URI"):
            os.environ.pop(key, None)

    def test_config_folder_on_windows_and_elsewhere(self):
        with patch.object(sys, "platform", "win32"):
            os.environ["APPDATA"] = str(self.tmp / "Roaming")
            self.assertEqual(config.config_dir(), self.tmp / "Roaming" / "whoop-mcp")
            del os.environ["APPDATA"]
            self.assertEqual(config.config_dir(), Path.home() / "AppData" / "Roaming" / "whoop-mcp")
        with patch.object(sys, "platform", "linux"):
            os.environ["XDG_CONFIG_HOME"] = str(self.tmp / "xdg")
            self.assertEqual(config.config_dir(), self.tmp / "xdg" / "whoop-mcp")
            del os.environ["XDG_CONFIG_HOME"]
            self.assertEqual(config.config_dir(), Path.home() / ".config" / "whoop-mcp")
            os.environ["WHOOP_MCP_HOME"] = str(self.tmp / "custom")  # the override wins
            self.assertEqual(config.config_dir(), self.tmp / "custom")

    def test_token_store_path_moves_only_the_tokens(self):
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        os.environ["TOKEN_STORE_PATH"] = "~/elsewhere/tokens.json"
        self.assertEqual(config.token_path(), Path.home() / "elsewhere" / "tokens.json")
        self.assertEqual(config.credentials_path(), self.tmp / "credentials.json")

    def test_the_default_redirect_url(self):
        # The README tells you to register exactly this URL in your WHOOP app.
        self.assertEqual(config.redirect_uri(), "http://localhost:8765/callback")

    def test_a_damaged_credentials_file_counts_as_missing(self):
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        os.environ["WHOOP_CLIENT_ID"] = "env-id-without-a-secret"  # half a pair is no pair
        for raw in (b"{not json", b"\xff\xfe\x00", b"null", b"[]", b'{"client_id": "id-only"}'):
            with self.subTest(raw=raw):
                config.credentials_path().write_bytes(raw)
                self.assertIsNone(config.saved_credentials())
                self.assertIsNone(config.load_credentials())
                status, _, err = run_cli("doctor")
                self.assertEqual(status, 1)
                self.assertIn("Credentials:   missing (run whoop-mcp auth)", err)

    def test_a_failed_write_keeps_the_old_file_and_leaves_no_temp_file(self):
        # WHOOP spends the old refresh token when it issues a new one, so a write that fails
        # halfway must leave the last good file in place, not an empty or partial one.
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        path = config.token_path()
        config.write_private_json(path, {"refresh_token": "old"})
        with self.assertRaises(TypeError):
            config.write_private_json(path, {"refresh_token": object()})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"refresh_token": "old"})
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["tokens.json"])

    def test_files_are_written_where_permissions_cannot_be_set(self):
        # Some drives (FAT, some network shares) refuse chmod.
        os.environ["WHOOP_MCP_HOME"] = str(self.tmp)
        path = config.token_path()
        with (
            patch.object(config.os, "chmod", side_effect=OSError("not permitted")),
        ):
            config.write_private_json(path, {"refresh_token": "rt"})
        self.assertEqual(json.loads(path.read_text(encoding="utf-8")), {"refresh_token": "rt"})
        self.assertEqual([p.name for p in self.tmp.iterdir()], ["tokens.json"])
        if os.name == "posix":  # mkstemp made the file 0600 before anything was written
            assert_owner_only(self, path)


# --- whoop-mcp auth: where its values come from, and its failures ------------------------


class ScriptedWhoop(FakeWhoop):
    """FakeWhoop whose token endpoint or API answers with an error instead."""

    def __init__(self, token_error=None, api_error=None):
        super().__init__()
        self.token_error = token_error  # (status, JSON body), or None to hand out tokens
        self.api_error = api_error  # (status, JSON body), or None to answer normally

    def __call__(self, request):
        is_token = request.url.path == "/oauth/oauth2/token"
        error = self.token_error if is_token else self.api_error
        if error is None:
            return super().__call__(request)
        if is_token:
            self.token_forms.append(dict(parse_qsl(request.content.decode())))
        return httpx.Response(error[0], json=error[1])


class SignInTests(CliTestCase):
    def use_whoop(self, whoop):
        """Send the CLI's WHOOP traffic to `whoop` instead of the default FakeWhoop."""
        self.whoop = whoop

        def make(client_id, client_secret):
            client = REAL_CLIENT(client_id, client_secret)
            client._http = httpx.AsyncClient(transport=httpx.MockTransport(whoop))
            return client

        self.enterContext(patch.object(cli, "_client", make))

    def sign_in(self, *extra, typed_id="", typed_secret="", browser=None):
        """Run `whoop-mcp auth` with these answers typed at its prompts."""
        redirect = f"http://localhost:{free_port()}/callback"
        with (
            patch("builtins.input", return_value=typed_id) as ask_id,
            patch.object(cli.getpass, "getpass", return_value=typed_secret) as ask_secret,
            patch.object(cli.webbrowser, "open", browser or Browser()),
        ):
            status, err = self.run_cli("auth", "--redirect-uri", redirect, "--timeout", "5", *extra)
        return status, err, ask_id, ask_secret

    def test_asks_for_the_app_credentials_and_saves_them_privately(self):
        status, err, _, _ = self.sign_in(typed_id="  typed-id ", typed_secret=" typed-secret ")
        self.assertEqual(status, 0, err)
        self.assertEqual(config.saved_credentials(), ("typed-id", "typed-secret"))
        assert_owner_only(self, config.credentials_path())
        form = self.whoop.token_forms[0]
        self.assertEqual((form["client_id"], form["client_secret"]), ("typed-id", "typed-secret"))
        self.assertNotIn("typed-secret", err)

    def test_reset_asks_again_and_replaces_the_saved_credentials(self):
        config.save_credentials("old-id", "old-secret")
        status, err, ask_id, _ = self.sign_in("--reset", typed_id="new-id", typed_secret="new-secret")
        self.assertEqual(status, 0, err)
        ask_id.assert_called_once()
        self.assertEqual(config.saved_credentials(), ("new-id", "new-secret"))
        self.assertEqual(self.whoop.token_forms[0]["client_id"], "new-id")

    def test_only_the_value_missing_from_the_environment_is_asked_for(self):
        with patch.dict(os.environ, {"WHOOP_CLIENT_ID": CLIENT_ID}):
            status, err, ask_id, ask_secret = self.sign_in(typed_secret=CLIENT_SECRET)
        self.assertEqual(status, 0, err)
        ask_id.assert_not_called()
        ask_secret.assert_called_once()
        self.assertEqual(config.saved_credentials(), (CLIENT_ID, CLIENT_SECRET))

    def test_an_empty_answer_stops_before_anything_is_saved_or_opened(self):
        browser = Browser()
        status, err, _, _ = self.sign_in(typed_id="", typed_secret="secret", browser=browser)
        self.assertEqual(status, 2)
        self.assertIn("Both values are required.", err)
        self.assertFalse(config.credentials_path().exists())
        self.assertEqual(browser.opened, [])

    def test_no_browser_prints_the_link_for_you_to_open(self):
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)
        you = Browser()
        real_say = cli._say

        def say(message=""):
            real_say(message)
            if "oauth2/auth" in message:  # you copy the printed link into a browser
                you(message)

        opener = Mock()
        with patch.object(cli, "_say", say), patch.object(cli.webbrowser, "open", opener):
            status, err = self.run_cli("auth", "--no-browser", "--redirect-uri",
                                       f"http://localhost:{free_port()}/callback", "--timeout", "5")
        self.assertEqual(status, 0, err)
        opener.assert_not_called()
        self.assertEqual(you.status, 200)
        self.assertIn(you.opened[0], err)

    def test_the_redirect_url_can_come_from_the_environment(self):
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)
        redirect = f"http://localhost:{free_port()}/callback"
        os.environ["WHOOP_REDIRECT_URI"] = redirect  # CliTestCase restores the environment
        browser = Browser()
        with patch.object(cli.webbrowser, "open", browser):
            status, err = self.run_cli("auth", "--timeout", "5")
        self.assertEqual(status, 0, err)
        self.assertEqual(browser.status, 200)
        self.assertIn(f"Redirect URL must be exactly: {redirect}", err)
        self.assertEqual(self.whoop.token_forms[0]["redirect_uri"], redirect)

    def test_a_refused_code_exchange_saves_nothing(self):
        refusal = {"error": "invalid_grant", "error_description": "The authorization code expired"}
        self.use_whoop(ScriptedWhoop(token_error=(400, refusal)))
        with patch.dict(os.environ, ENV_CREDENTIALS):
            status, err = self.auth(Browser())
        self.assertEqual(status, 1)
        self.assertIn("Not connected: WHOOP didn't accept the sign-in code (invalid_grant)", err)
        self.assertFalse(config.token_path().exists())
        self.assertFalse(config.credentials_path().exists())
        self.assertNotIn(CLIENT_SECRET, err)

    def test_doctor_reports_revoked_access_and_how_to_fix_it(self):
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)
        config.write_private_json(
            config.token_path(),
            {"access_token": "at-0", "refresh_token": "rt-0", "expires_at": int(time.time()) + 3600},
        )
        self.use_whoop(ScriptedWhoop(token_error=(400, {"error": "invalid_grant"}),
                                     api_error=(401, {"message": "Authorization was not valid"})))
        status, err = self.run_cli("doctor")
        self.assertEqual(status, 1)
        self.assertIn("WHOOP API:     failed (", err)
        self.assertIn("invalid_grant", err)
        self.assertIn(cli.LOCAL_HINT, err)
        self.assertEqual(self.whoop.token_forms[-1]["refresh_token"], "rt-0")
        self.assertNotIn(CLIENT_SECRET, err)


class CallbackPathTests(unittest.TestCase):
    def test_other_paths_get_404_and_do_not_end_the_wait(self):
        # Browsers ask for /favicon.ico; that must not end or spoil the sign-in.
        port = free_port()
        statuses = []

        def browser():
            for path in ("/favicon.ico", "/callback?code=abc&state=expected-state"):
                try:
                    with urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5) as page:
                        statuses.append(page.status)
                except urllib.error.HTTPError as exc:
                    statuses.append(exc.code)
                    # The error holds the open 404 response; Python 3.14 warns if it isn't closed.
                    exc.close()

        code = wait_for_callback(f"http://localhost:{port}/callback", "expected-state",
                                 timeout=10, on_listening=browser)
        self.assertEqual((code, statuses), ("abc", [404, 200]))


# --- whoop-mcp logout where files can't be locked -----------------------------------------


class LogoutWithoutFileLocksTests(CliTestCase):
    def setUp(self):
        super().setUp()
        config.write_private_json(config.token_path(), {"refresh_token": "rt-0"})
        self.lock = Path(f"{config.token_path()}.lock")
        self.lock.touch()

    def test_windows_removes_a_leftover_lock_file(self):
        # Without fcntl (as on Windows), logout still removes the lock file once it is free.
        with patch.object(cli, "fcntl", None):
            status, err = self.run_cli("logout")
            self.assertEqual(status, 0)
            self.assertFalse(config.token_path().exists())
            self.assertFalse(self.lock.exists())
            self.assertIn(str(self.lock), err)
            self.assertEqual(self.run_cli("logout"), (0, "Nothing to remove.\n"))

    @unittest.skipUnless(os.name == "posix", "flock, and a filesystem that refuses it, is POSIX only")
    def test_a_filesystem_without_flock_does_not_block_logout(self):
        # On some network filesystems flock fails outright; no refresh can hold the lock there.
        flock = Mock(side_effect=OSError(errno.ENOLCK, "No locks available"))
        with patch.object(cli, "fcntl", SimpleNamespace(LOCK_EX=2, LOCK_NB=4, flock=flock)):
            status, err = self.run_cli("logout")
        self.assertEqual(status, 0)
        flock.assert_called_once()
        self.assertFalse(config.token_path().exists())
        self.assertFalse(self.lock.exists())
        self.assertNotIn("Waiting", err)


# --- whoop-mcp, whoop-mcp demo and whoop-mcp hosted as the CLI starts them ----------------


class ServeTests(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"WHOOP_MCP_HOME": str(self.home)}))
        for key in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET", "TOKEN_STORE_PATH"):
            os.environ.pop(key, None)
        self.runs = []
        self.enterContext(patch.object(
            FastMCP, "run", lambda server, transport: self.runs.append((server, transport))
        ))
        self.register = self.enterContext(
            patch("whoop_mcp.tools.register_tools", wraps=tools.register_tools)
        )

    def serve(self, *argv):
        status, out, err = run_cli(*argv)
        client = self.register.call_args.args[1]
        self.addCleanup(lambda: asyncio.run(client.aclose()))
        return status, out, err, client

    def test_without_credentials_it_starts_and_its_tools_say_how_to_sign_in(self):
        for argv in ([], ["serve"]):
            with self.subTest(argv=argv):
                status, out, err, _ = self.serve(*argv)
                server, transport = self.runs[-1]
                self.assertEqual((status, transport), (0, "stdio"))
                self.assertEqual(out, "")  # stdout carries only MCP messages
                self.assertIn(f"no WHOOP credentials found. {cli.LOCAL_HINT}", err)
                with self.assertRaisesRegex(ToolError, "whoop-mcp auth"):
                    asyncio.run(server.call_tool("get_profile", {}))

    def test_it_uses_the_saved_credentials_and_token_file(self):
        config.save_credentials("saved-id", "saved-secret")
        os.environ["TOKEN_STORE_PATH"] = str(self.home / "elsewhere" / "tokens.json")
        status, out, err, client = self.serve("serve")
        self.assertEqual((status, out), (0, ""))
        self.assertNotIn("no WHOOP credentials", err)
        self.assertEqual((client.client_id, client.client_secret), ("saved-id", "saved-secret"))
        self.assertEqual(client.store.path, self.home / "elsewhere" / "tokens.json")
        self.assertEqual(client.auth_hint, cli.LOCAL_HINT)


class DemoCommandTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ))
        os.environ.pop(DEMO_NOW_ENV, None)
        self.served = []

        def run(server, transport):
            # The clock the tools read while the server runs.
            self.served.append((server.name, transport, tools.datetime.now(timezone.utc)))

        self.enterContext(patch.object(FastMCP, "run", run))

    def test_serves_sample_data_over_stdio_on_the_real_clock(self):
        before = datetime.now(timezone.utc)
        status, out, err = run_cli("demo")
        [(name, transport, clock)] = self.served
        self.assertEqual((status, out, name, transport), (0, "", "whoop-demo", "stdio"))
        self.assertGreaterEqual(clock, before)
        self.assertIn("No WHOOP account, credentials or network are used.", err)
        self.assertNotIn("clock is fixed", err)

    def test_the_variable_fixes_the_clock_while_the_server_runs(self):
        os.environ[DEMO_NOW_ENV] = "2026-03-18T10:30:00-05:00"
        status, out, err = run_cli("demo")
        [(_, _, clock)] = self.served
        self.assertEqual((status, out, clock), (0, "", NOW))
        self.assertIn(f"the clock is fixed at 2026-03-18T15:30:00.000Z by {DEMO_NOW_ENV}", err)
        self.assertIs(tools.datetime, datetime)  # the real clock is back afterwards

    def test_a_bad_value_stops_the_demo_before_it_serves(self):
        os.environ[DEMO_NOW_ENV] = "next tuesday"
        with self.assertRaises(SystemExit) as stopped:
            run_cli("demo")
        self.assertIn(DEMO_NOW_ENV, str(stopped.exception.code))
        self.assertEqual(self.served, [])


class EntryPointTests(unittest.TestCase):
    def test_python_dash_m_whoop_mcp_exits_with_the_command_status(self):
        with (
            tempfile.TemporaryDirectory() as home,
            patch.dict(os.environ, {"WHOOP_MCP_HOME": home}),
            patch.object(sys, "argv", ["whoop-mcp", "doctor"]),
            redirect_stderr(io.StringIO()) as err,
            self.assertRaises(SystemExit) as exited,
        ):
            os.environ.pop("WHOOP_CLIENT_ID", None)
            os.environ.pop("WHOOP_CLIENT_SECRET", None)
            runpy.run_module("whoop_mcp", run_name="__main__")
        self.assertEqual(exited.exception.code, 1)
        self.assertIn("missing (run whoop-mcp auth)", err.getvalue())

    def test_hosted_starts_the_hosted_server(self):
        with patch("whoop_mcp.hosted.run_hosted") as run_hosted:
            self.assertEqual(cli.main(["hosted"]), 0)
        run_hosted.assert_called_once_with()


# --- Demo data edges ------------------------------------------------------------------------


def request(client, path, params=None):
    return asyncio.run(client.request(path, params))


class DemoDataEdgeTests(unittest.TestCase):
    def test_times_without_an_offset_are_utc(self):
        aware, naive = DemoWhoopClient(now=NOW), DemoWhoopClient(now=NOW.replace(tzinfo=None))
        expected = request(aware, SLEEP_PATH, {"start": "2026-03-01T00:00:00Z",
                                               "end": "2026-03-10T00:00:00Z", "limit": 25})
        self.assertTrue(expected["records"])
        got = request(naive, SLEEP_PATH, {"start": "2026-03-01T00:00:00",
                                          "end": "2026-03-10T00:00:00", "limit": 25})
        self.assertEqual(got, expected)
        self.assertEqual(build_demo_data(NOW.replace(tzinfo=None)), build_demo_data(NOW))

    def test_bad_query_values_get_the_400_whoop_would_send(self):
        client = DemoWhoopClient(now=NOW)
        cases = (
            ({"start": "last week"}, "start is not an ISO 8601 date-time"),
            ({"end": "soon"}, "end is not an ISO 8601 date-time"),
            ({"limit": "ten"}, "limit must be a number"),
            ({"nextToken": demo.encode_token(-5)}, "invalid nextToken"),
            ({"nextToken": base64.urlsafe_b64encode(b"5:42").decode()}, "invalid nextToken"),
        )
        for params, why in cases:
            with self.subTest(params=params), self.assertRaisesRegex(WhoopAuthError, f"400 .*{why}"):
                request(client, CYCLE_PATH, params)
        page = request(client, CYCLE_PATH, {"limit": 5})
        self.assertEqual(demo.decode_token(page["next_token"], CYCLE_PATH), 5)

    def test_a_recovery_appears_only_once_whoop_would_have_scored_it(self):
        # WHOOP saves the sleep a few minutes after you wake and scores the recovery after it.
        day = next(d for d in (date(2026, 3, 1) + timedelta(days=n) for n in range(28))
                   if demo._recovery(d).updated > demo._night(d).updated)
        before = DemoWhoopClient(now=demo._night(day).updated)
        newest_sleep = request(before, SLEEP_PATH, {"limit": 1})["records"][0]
        self.assertEqual(newest_sleep["cycle_id"], cycle_id(day))
        with self.assertRaisesRegex(WhoopAuthError, "404"):
            request(before, f"{CYCLE_PATH}/{cycle_id(day)}/recovery")
        newest_recovery = request(before, RECOVERY_PATH, {"limit": 1})["records"][0]
        self.assertEqual(newest_recovery["cycle_id"], cycle_id(day - timedelta(days=1)))

        after = DemoWhoopClient(now=demo._recovery(day).updated)
        recovery = request(after, f"{CYCLE_PATH}/{cycle_id(day)}/recovery")
        self.assertEqual(recovery["sleep_id"], newest_sleep["id"])

    def test_demo_mode_has_no_account_to_sign_in_to(self):
        client = DemoWhoopClient(now=NOW)
        with self.assertRaisesRegex(WhoopAuthError, "no WHOOP account to sign in to"):
            client.authorize_url("http://localhost:8765/callback", "state")
        with self.assertRaisesRegex(WhoopAuthError, "no WHOOP account to sign in to"):
            asyncio.run(client.exchange_code("code", "http://localhost:8765/callback"))
        # It holds no connections, so closing it is harmless and it still answers.
        self.assertIsNone(asyncio.run(client.aclose()))
        self.assertTrue(request(client, CYCLE_PATH)["records"])

    def test_the_sample_data_notice_ends_every_result_shape(self):
        text = TextContent(type="text", text="result")
        data = {"value": 1}

        def texts(content):
            return [block.text for block in content]

        content, structured = with_demo_notice(([text], data))  # FastMCP's (content, data)
        self.assertEqual((texts(content), structured), (["result", DEMO_NOTICE], data))
        result = with_demo_notice(CallToolResult(content=[text], structuredContent=data))
        self.assertEqual((texts(result.content), result.structuredContent),
                         (["result", DEMO_NOTICE], data))
        content, structured = with_demo_notice(data)  # a bare dict becomes JSON text
        self.assertEqual((json.loads(content[0].text), content[-1].text, structured),
                         (data, DEMO_NOTICE, data))
        self.assertEqual(texts(with_demo_notice([text])), ["result", DEMO_NOTICE])


# --- Strain versus next night: unusual records ------------------------------------------------


@contextlib.contextmanager
def local_time_zone(spec):
    """Run with the process's local time zone set to `spec` (POSIX TZ syntax) where possible."""
    if not hasattr(time, "tzset"):  # Windows: keep the machine's own zone
        yield
        return
    try:
        with patch.dict(os.environ, {"TZ": spec}):
            time.tzset()
            yield
    finally:
        time.tzset()


class StrainPairingInputTests(unittest.TestCase):
    def test_timestamps_without_an_offset_are_utc_whatever_the_local_zone(self):
        # Cycle 100 starts at 04:00 UTC. Read as UTC, the 06:00 sleep is the one that opened
        # the cycle, and the next night is the 04:00 sleep a day later. Read as local time
        # five hours behind UTC, the 06:00 sleep would count as the next night instead.
        opening = {**sleep_rec(0, 2, 40, offset_h=2), "start": "2026-01-01T06:00:00"}
        next_night = {**sleep_rec(1, 7, 85), "start": "2026-01-02T04:00:00"}
        with local_time_zone("EST+05"):
            pairs = pair_strain_with_next_night([cycle_rec(0, 15.0)], [opening, next_night], [])
        self.assertEqual([p["sleep_performance_percentage"] for p in pairs], [85])

    def test_records_without_a_start_or_a_strain_are_left_out(self):
        no_start = {**cycle_rec(0, 20.0), "id": 99, "start": None}
        cycles = [no_start, cycle_rec(0, None), cycle_rec(1, 8.0), cycle_rec(2, 6.0)]
        sleeps = [sleep_rec(1, 7, 85), sleep_rec(2, 6, 70), {**sleep_rec(3, 9, 99), "start": ""}]
        pairs = pair_strain_with_next_night(cycles, sleeps, [])
        # 99 has no start, 100 no strain, and 102's next night has no start.
        self.assertEqual([(p["cycle_id"], p["strain"]) for p in pairs], [(101, 8.0)])


if __name__ == "__main__":
    unittest.main()
