"""Each way a first sign-in can fail is explained in plain words, with the fix.

`whoop-mcp auth` and `doctor` run in process; httpx.MockTransport stands in for WHOOP and a
stand-in browser follows the consent link to the local listener. Synthetic values only, no
network. The last tests check that docs/troubleshooting.md quotes the messages exactly.
"""
import _thread
import io
import json
import os
import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from test_cli_signin import CLIENT_ID, CLIENT_SECRET, ENV_CREDENTIALS, CliTestCase, free_port
from whoop_mcp import cli, config, local_auth
from whoop_mcp.client import READ_SCOPES, TokenStore, WhoopClient, missing_scopes
from whoop_mcp.local_auth import CallbackError, wait_for_callback

DOCS = Path(__file__).resolve().parent.parent / "docs" / "troubleshooting.md"
DEFAULT_REDIRECT = "http://localhost:8765/callback"
TOKEN_PATH = "/oauth/oauth2/token"
CODE = "synthetic-auth-code"
ALL_SCOPES = "offline " + " ".join(READ_SCOPES)


class Whoop:
    """WHOOP's token endpoint and API, answering with what each test sets."""

    def __init__(self, token=None, api=(200, {"height_meter": 1.8}), unreachable=False):
        self.token = token or (200, {"access_token": "at-1", "refresh_token": "rt-1",
                                     "expires_in": 3600, "scope": ALL_SCOPES})
        self.api = api
        self.unreachable = unreachable

    def __call__(self, request):
        if self.unreachable:
            raise httpx.ConnectError("synthetic: no route to host", request=request)
        status, body = self.token if request.url.path == TOKEN_PATH else self.api
        return httpx.Response(status, json=body)


def use_whoop(test, whoop):
    """Send the CLI's WHOOP traffic in `test` to `whoop` instead of CliTestCase's FakeWhoop."""

    def make(client_id, client_secret):
        client = WhoopClient(client_id, client_secret, TokenStore(config.token_path()),
                             auth_hint=cli.LOCAL_HINT)
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(whoop))
        return client

    test.enterContext(patch.object(cli, "_client", make))


class Redirect:
    """Stands in for the browser: WHOOP sends it straight back with `reply` and the state."""

    def __init__(self, reply=None, opened=True):
        self.reply = {"code": CODE} if reply is None else reply
        self.opened = opened
        self.page = None  # (status, body) of the listener's page

    def __call__(self, url, *_args, **_kwargs):
        query = parse_qs(urlsplit(url).query)
        redirect = urlsplit(query["redirect_uri"][0])
        params = urlencode({**self.reply, "state": query["state"][0]})
        target = f"http://127.0.0.1:{redirect.port}{redirect.path}?{params}"
        try:
            with urllib.request.urlopen(target, timeout=5) as page:
                self.page = (page.status, page.read().decode())
        except urllib.error.HTTPError as exc:
            with exc:
                self.page = (exc.code, exc.read().decode())
        return self.opened


class SignInErrorTests(CliTestCase):
    def setUp(self):
        super().setUp()
        for name in ("SSH_CONNECTION", "SSH_CLIENT", "SSH_TTY"):
            os.environ.pop(name, None)  # CliTestCase restores the environment afterwards
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)

    def use_whoop(self, whoop):
        use_whoop(self, whoop)

    def sign_in(self, browser, *extra, timeout="5"):
        redirect = f"http://localhost:{free_port()}/callback"
        with patch.object(cli.webbrowser, "open", browser):
            status, err = self.run_cli("auth", "--redirect-uri", redirect, "--timeout", timeout,
                                       *extra)
        return status, err, redirect

    def assert_no_secrets(self, text):
        self.assertNotIn(CLIENT_SECRET, text)
        self.assertNotIn(CODE, text)

    # --- WHOOP sends an error back instead of a code -------------------------------------

    def test_declined_consent(self):
        browser = Redirect({"error": "access_denied"})
        status, err, _ = self.sign_in(browser)
        self.assertEqual(status, 1)
        self.assertIn("Not connected: You didn't approve access on WHOOP's page (access_denied). "
                      "Run `whoop-mcp auth` again and approve.", err)
        # The browser tab says the same, with the command shown as code.
        self.assertEqual(browser.page[0], 400)
        self.assertIn("<code>whoop-mcp auth</code>", browser.page[1])

    def test_a_scope_the_app_does_not_allow(self):
        status, err, _ = self.sign_in(Redirect({"error": "invalid_scope"}))
        self.assertEqual(status, 1)
        self.assertIn("(invalid_scope)", err)
        self.assertIn("tick all six read scopes (profile, body measurement, cycles, recovery, "
                      "sleep, workout)", err)
        self.assertFalse(config.token_path().exists())

    def test_trouble_on_whoops_side(self):
        for code in ("server_error", "temporarily_unavailable"):
            with self.subTest(code=code):
                status, err, _ = self.sign_in(Redirect({"error": code}))
                self.assertEqual(status, 1)
                self.assertIn(f"WHOOP had a problem on its side ({code}). Wait a few minutes", err)

    def test_an_unknown_code_shows_whoops_description_cleaned(self):
        reply = {"error": "unauthorized_client", "error_description": "Client \x1b[2Jnot allowed"}
        status, err, _ = self.sign_in(Redirect(reply))
        self.assertEqual(status, 1)
        self.assertIn("WHOOP did not grant access (unauthorized_client: Client [2Jnot allowed). "
                      "Check the Client ID and the Redirect URL", err)
        self.assertNotIn("\x1b", err)

    def test_a_reply_without_a_code(self):
        status, err, _ = self.sign_in(Redirect({}))
        self.assertEqual(status, 1)
        self.assertIn("WHOOP sent your browser back without a sign-in code.", err)

    # --- WHOOP refuses to swap the code for tokens ---------------------------------------

    def test_wrong_client_secret(self):
        refusal = {"error": "invalid_client", "error_description": "Client authentication failed"}
        self.use_whoop(Whoop(token=(401, refusal)))
        status, err, _ = self.sign_in(Redirect())
        self.assertEqual(status, 1)
        self.assertIn("Not connected: WHOOP didn't accept your Client ID and Client Secret "
                      "(invalid_client). Copy both again from your app at "
                      "https://developer-dashboard.whoop.com, then run "
                      "`whoop-mcp auth --reset` and paste both again.", err)
        self.assert_no_secrets(err)
        self.assertFalse(config.token_path().exists())

    def test_wrong_credentials_from_the_environment_are_fixed_there(self):
        # --reset would read the same wrong values again, so the fix names the variables.
        self.use_whoop(Whoop(token=(401, {})))
        with patch.dict(os.environ, ENV_CREDENTIALS):
            status, err, _ = self.sign_in(Redirect())
        self.assertEqual(status, 1)
        self.assertIn("WHOOP didn't accept your Client ID and Client Secret (401).", err)
        self.assertIn("correct WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET where you set them", err)
        self.assert_no_secrets(err)

    def test_an_expired_or_used_code(self):
        self.use_whoop(Whoop(token=(400, {"error": "invalid_grant"})))
        status, err, _ = self.sign_in(Redirect())
        self.assertEqual(status, 1)
        self.assertIn("Not connected: WHOOP didn't accept the sign-in code (invalid_grant): it "
                      "expired or was already used. Run `whoop-mcp auth` again.", err)

    def test_whoop_busy_or_down(self):
        for status_code in (429, 503):
            with self.subTest(status=status_code):
                self.use_whoop(Whoop(token=(status_code, {"message": "try later"})))
                status, err, _ = self.sign_in(Redirect())
                self.assertEqual(status, 1)
                self.assertIn(f"WHOOP is busy or had a problem on its side ({status_code}). "
                              "Wait a few minutes", err)

    def test_whoop_unreachable(self):
        self.use_whoop(Whoop(unreachable=True))
        status, err, _ = self.sign_in(Redirect())
        self.assertEqual(status, 1)
        self.assertIn("Not connected: Token exchange failed: could not reach WHOOP (ConnectError). "
                      "Check that this computer is online", err)
        self.assert_no_secrets(err)

    def test_any_other_refusal_keeps_whoops_reply(self):
        self.use_whoop(Whoop(token=(400, {"error": "invalid_request", "error_description": "odd"})))
        status, err, _ = self.sign_in(Redirect())
        self.assertEqual(status, 1)
        self.assertIn("Not connected: Token exchange failed: 400 invalid_request: odd. Run "
                      "`whoop-mcp auth` again; if it fails the same way, run `whoop-mcp auth "
                      "--reset` and paste both again.", err)

    # --- Connected, but WHOOP granted less than asked ------------------------------------

    def test_connected_with_every_scope_has_no_warning(self):
        self.use_whoop(Whoop())
        status, err, _ = self.sign_in(Redirect())
        self.assertEqual(status, 0, err)
        self.assertNotIn("Warning", err)

    def test_missing_scopes_are_named(self):
        granted = "offline " + " ".join(s for s in READ_SCOPES if s != "read:workout")
        self.use_whoop(Whoop(token=(200, {"access_token": "at-1", "refresh_token": "rt-1",
                                          "expires_in": 3600, "scope": granted})))
        status, err, _ = self.sign_in(Redirect())
        self.assertEqual(status, 0, err)  # signed in: the other tools work
        self.assertIn("Warning: WHOOP didn't grant read:workout, so tools that read that data "
                      "fail.", err)

    def test_no_refresh_token_is_explained(self):
        self.use_whoop(Whoop(token=(200, {"access_token": "at-1", "expires_in": 3600,
                                          "scope": " ".join(READ_SCOPES)})))
        status, err, _ = self.sign_in(Redirect())
        self.assertEqual(status, 0, err)
        self.assertIn(f"Warning: {local_auth.NO_REFRESH_TOKEN}", err)

    # --- WHOOP never sends the browser back ----------------------------------------------

    def test_no_browser_says_where_to_open_the_link(self):
        # Nobody follows the link, so the wait also runs out, with the fix for an error page.
        status, err, redirect = self.sign_in(lambda *_a, **_k: False, timeout="0.3")
        self.assertEqual(status, 1)
        self.assertIn("No browser opened here: copy the link above into a browser", err)
        self.assertIn("press Ctrl+C to see what to fix", err)
        self.assertIn(f"Not connected: Timed out before WHOOP sent your browser back to "
                      f"{redirect}. If WHOOP showed an error page instead of asking you to "
                      f"approve, set a Redirect URL of exactly {redirect}", err)

    def test_over_ssh_the_port_must_be_forwarded(self):
        os.environ["SSH_CONNECTION"] = "192.0.2.1 50000 192.0.2.2 22"
        port = free_port()
        with patch.object(cli.webbrowser, "open") as opener:
            status, err = self.run_cli("auth", "--no-browser", "--timeout", "0.3",
                                       "--redirect-uri", f"http://localhost:{port}/callback")
        opener.assert_not_called()
        self.assertEqual(status, 1)
        self.assertIn(f"`ssh -L {port}:localhost:{port} <this host>`", err)


class WaitTests(unittest.TestCase):
    def test_ctrl_c_ends_the_wait_with_what_to_check(self):
        redirect = f"http://localhost:{free_port()}/callback"
        press = threading.Timer(0.3, _thread.interrupt_main)
        self.addCleanup(press.cancel)
        with self.assertRaises(CallbackError) as caught:
            wait_for_callback(redirect, "expected-state", timeout=10, on_listening=press.start)
        self.assertTrue(str(caught.exception).startswith(
            f"Stopped before WHOOP sent your browser back to {redirect}."
        ))

    def test_replies_from_another_sign_in_are_named_on_timeout(self):
        port = free_port()

        def stale_tab():
            url = f"http://127.0.0.1:{port}/callback?code=old&state=other"
            try:
                urllib.request.urlopen(url, timeout=5).close()
            except urllib.error.HTTPError as exc:
                exc.close()

        with self.assertRaises(CallbackError) as caught:
            wait_for_callback(f"http://localhost:{port}/callback", "expected-state",
                              timeout=0.5, on_listening=stale_tab)
        self.assertIn("1 request(s) reached", str(caught.exception))
        self.assertIn("probably from an old WHOOP tab", str(caught.exception))

    def test_missing_scopes_reads_whoops_space_separated_list(self):
        self.assertEqual(missing_scopes(ALL_SCOPES), [])
        self.assertEqual(missing_scopes("offline read:recovery"),
                         [s for s in READ_SCOPES if s != "read:recovery"])
        # A value that names no read scope says nothing about them.
        for unknown in (None, "", "offline"):
            self.assertEqual(missing_scopes(unknown), [], unknown)


class DoctorTests(CliTestCase):
    def setUp(self):
        super().setUp()
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)

    def save_tokens(self, **fields):
        tokens = {"access_token": "at-0", "refresh_token": "rt-0",
                  "expires_at": int(time.time()) + 3600, "scope": ALL_SCOPES}
        tokens.update(fields)
        config.write_private_json(config.token_path(), {k: v for k, v in tokens.items()
                                                         if v is not None})

    def doctor_json(self):
        out = io.StringIO()
        with redirect_stdout(out):
            status, err = self.run_cli("doctor", "--json")
        return status, json.loads(out.getvalue()), err

    def use_whoop(self, whoop):
        use_whoop(self, whoop)

    def test_a_busy_sign_in_port_is_reported_before_auth(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            os.environ["WHOOP_REDIRECT_URI"] = f"http://localhost:{port}/callback"
            status, err = self.run_cli("doctor")
            _, data, json_err = self.doctor_json()
        self.assertEqual(status, 1)
        self.assertIn(f"Sign-in:       Could not listen on port {port}:", err)
        self.assertIn(f"Could not listen on port {port}:", data["signin_listener"])
        self.assertEqual(json_err, "")

    def test_a_free_sign_in_port_is_reported_ok(self):
        os.environ["WHOOP_REDIRECT_URI"] = f"http://localhost:{free_port()}/callback"
        status, err = self.run_cli("doctor")
        self.assertEqual(status, 1)  # no tokens yet
        self.assertNotIn("Sign-in:", err)
        self.assertEqual(self.doctor_json()[1]["signin_listener"], "ok")

    def test_missing_scopes_in_the_saved_sign_in(self):
        self.save_tokens(scope="offline read:recovery read:cycles")
        self.use_whoop(Whoop())
        status, err = self.run_cli("doctor")
        self.assertEqual(status, 1)
        self.assertIn("WHOOP API:     OK", err)
        self.assertIn("Scopes:        WHOOP didn't grant read:profile, read:body_measurement, "
                      "read:sleep, read:workout, so tools that read that data fail.", err)
        status, data, _ = self.doctor_json()
        self.assertEqual(status, 1)
        self.assertEqual(data["missing_scopes"],
                         ["read:profile", "read:body_measurement", "read:sleep", "read:workout"])
        self.assertIsNone(data["signin_listener"])  # there are tokens: not checked

    def test_a_saved_sign_in_without_a_refresh_token(self):
        self.save_tokens(refresh_token=None)
        self.use_whoop(Whoop())
        status, err = self.run_cli("doctor")
        self.assertEqual(status, 1)
        self.assertIn(f"Refresh token: {local_auth.NO_REFRESH_TOKEN}", err)
        self.assertEqual(self.doctor_json()[1]["refresh_token"], "missing")

    def test_a_complete_sign_in_passes(self):
        self.save_tokens()
        self.use_whoop(Whoop())
        status, data, err = self.doctor_json()
        self.assertEqual(status, 0, err)
        self.assertEqual((data["api"], data["missing_scopes"], data["refresh_token"]),
                         ("ok", [], "found"))

    def test_whoop_unreachable_is_said_without_a_traceback(self):
        self.save_tokens()
        self.use_whoop(Whoop(unreachable=True))
        status, err = self.run_cli("doctor")
        self.assertEqual(status, 1)
        self.assertIn("WHOOP API:     failed (could not reach WHOOP (ConnectError). Check that "
                      "this computer is online", err)
        self.assertNotIn("no route to host", err)  # the exception's own text, which can hold URLs


class TroubleshootingDocTests(unittest.TestCase):
    """docs/troubleshooting.md quotes each fixed message as whoop-mcp prints it."""

    def setUp(self):
        self.doc = DOCS.read_text(encoding="utf-8")
        self.enterContext(patch.dict(os.environ))
        for name in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET", "SSH_CONNECTION", "SSH_CLIENT",
                     "SSH_TTY"):
            os.environ.pop(name, None)

    def assert_quoted(self, message):
        self.assertIn(message, self.doc)

    def test_sign_in_messages_are_quoted_exactly(self):
        for message in (
            local_auth._no_reply("Timed out", DEFAULT_REDIRECT, 0),
            local_auth._no_reply("Timed out", DEFAULT_REDIRECT, 1),
            local_auth.callback_error("access_denied"),
            local_auth.callback_error("invalid_scope"),
            local_auth.callback_error("server_error"),
            local_auth.callback_error(""),
            local_auth.exchange_error(401, "invalid_client", ""),
            local_auth.exchange_error(400, "invalid_grant", ""),
            local_auth.missing_scopes_warning(["read:workout"]),
            local_auth.NO_REFRESH_TOKEN,
            local_auth.browser_hint(DEFAULT_REDIRECT),
            local_auth.app_card(DEFAULT_REDIRECT, READ_SCOPES),
        ):
            with self.subTest(message=message[:60]):
                self.assert_quoted(message)
        os.environ["SSH_CONNECTION"] = "192.0.2.1 50000 192.0.2.2 22"
        self.assert_quoted(local_auth.browser_hint(DEFAULT_REDIRECT))
        os.environ["WHOOP_CLIENT_ID"] = "synthetic"
        self.assert_quoted(local_auth.credentials_step())

    def test_the_busy_port_message_is_quoted_exactly(self):
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            problem = local_auth.listener_problem(f"http://localhost:{port}/callback")
        if os.name != "posix" or "Address already in use" not in problem:
            self.skipTest("the docs quote Linux's wording for a port in use")
        self.assert_quoted(problem.replace(str(port), "8765"))


if __name__ == "__main__":
    unittest.main()
