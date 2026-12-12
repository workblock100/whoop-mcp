"""What `whoop-mcp auth` says about the WHOOP app before it asks for the app's values.

Someone who runs `auth` before creating a WHOOP app learns there what the app needs: the
Redirect URL this run uses, the scopes whoop-mcp reads and where to create the app. `auth` runs
in process, with the prompts' answers typed in by the test. Synthetic values only, no network.
"""
import io
import os
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch

from test_cli_signin import (
    CLIENT_ID,
    CLIENT_SECRET,
    ENV_CREDENTIALS,
    Browser,
    CliTestCase,
    free_port,
)
from whoop_mcp import cli, config
from whoop_mcp.client import READ_SCOPES
from whoop_mcp.local_auth import DASHBOARD, app_card, redirect_line

DEFAULT_REDIRECT = "http://localhost:8765/callback"
CARD_MARK = "Tick these scopes:"  # a line only the card has


class AppCardTests(CliTestCase):
    def auth(self, *argv, typed_id=CLIENT_ID, typed_secret=CLIENT_SECRET):
        """Run `whoop-mcp auth argv...` with these answers typed at its prompts.

        Returns (status, stdout, stderr, what stderr held when each prompt asked). stdout is
        the MCP channel when whoop-mcp serves, so `auth` writes nothing of its own there.
        """
        out, err = io.StringIO(), io.StringIO()
        said_before = []

        def answer(value):
            def ask(*_args, **_kwargs):
                said_before.append(err.getvalue())
                return value

            return ask

        with (
            patch("builtins.input", answer(typed_id)),
            patch.object(cli.getpass, "getpass", answer(typed_secret)),
            patch.object(cli.webbrowser, "open", Browser()),
            redirect_stdout(out),
            redirect_stderr(err),
        ):
            status = cli.main(["auth", "--timeout", "5", *argv])
        return status, out.getvalue(), err.getvalue(), said_before

    def assert_card(self, err, redirect):
        self.assertIn(app_card(redirect, READ_SCOPES), err)
        self.assertIn(DASHBOARD, err)
        self.assertIn(redirect_line(redirect), err)
        for scope in READ_SCOPES:
            self.assertIn(scope, err)
        self.assertIn("offline", err)

    def test_the_card_comes_first_with_the_default_redirect_url(self):
        # An empty answer stops before the listener starts, so port 8765 needn't be free.
        status, out, err, said_before = self.auth(typed_id="")
        self.assertEqual(status, 2)
        self.assert_card(said_before[0], DEFAULT_REDIRECT)
        self.assertEqual(out, "")

    def test_the_card_names_the_redirect_url_from_the_environment(self):
        redirect = f"http://localhost:{free_port()}/callback"
        os.environ["WHOOP_REDIRECT_URI"] = redirect  # CliTestCase restores the environment
        status, out, err, said_before = self.auth(typed_id="")
        self.assertEqual(status, 2)
        self.assert_card(said_before[0], redirect)
        self.assertNotIn(DEFAULT_REDIRECT, err)
        self.assertEqual(out, "")

    def test_a_first_sign_in_names_the_redirect_url_once(self):
        redirect = f"http://localhost:{free_port()}/callback"
        status, out, err, said_before = self.auth("--redirect-uri", redirect)
        self.assertEqual(status, 0, err)
        self.assert_card(said_before[0], redirect)
        self.assertNotIn(DEFAULT_REDIRECT, err)
        self.assertEqual(err.count(redirect_line(redirect)), 1, err)
        self.assertEqual(self.whoop.token_forms[0]["redirect_uri"], redirect)
        self.assertEqual(config.saved_credentials(), (CLIENT_ID, CLIENT_SECRET))
        self.assertEqual(out, "")

    def test_reset_shows_the_card_again(self):
        config.save_credentials("old-id", "old-secret")
        redirect = f"http://localhost:{free_port()}/callback"
        status, out, err, said_before = self.auth("--reset", "--redirect-uri", redirect)
        self.assertEqual(status, 0, err)
        self.assert_card(said_before[0], redirect)
        self.assertEqual(err.count(redirect_line(redirect)), 1, err)
        self.assertEqual(out, "")

    def test_the_card_shows_when_only_one_value_is_in_the_environment(self):
        redirect = f"http://localhost:{free_port()}/callback"
        with patch.dict(os.environ, {"WHOOP_CLIENT_ID": CLIENT_ID}):
            status, out, err, said_before = self.auth("--redirect-uri", redirect)
        self.assertEqual(status, 0, err)
        self.assertEqual(len(said_before), 1)  # only the Secret was asked for
        self.assert_card(said_before[0], redirect)
        self.assertEqual(out, "")

    def test_no_card_when_nothing_is_asked(self):
        # Saved credentials, or both values in the environment (with --reset too): the app
        # exists and nothing is asked, so only the Redirect URL line is printed.
        cases = (
            ("saved credentials", {}, ()),
            ("environment", ENV_CREDENTIALS, ()),
            ("environment with --reset", ENV_CREDENTIALS, ("--reset",)),
        )
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)
        for name, env, extra in cases:
            with self.subTest(name), patch.dict(os.environ, env):
                redirect = f"http://localhost:{free_port()}/callback"
                status, out, err, said_before = self.auth("--redirect-uri", redirect, *extra)
                self.assertEqual(status, 0, err)
                self.assertEqual(said_before, [], "auth asked for a value it had")
                self.assertNotIn(CARD_MARK, err)
                self.assertEqual(err.count(redirect_line(redirect)), 1, err)
                self.assertEqual(out, "")
