"""`whoop-mcp auth` and `whoop-mcp logout` end to end, in process.

A stand-in for the browser follows the consent link straight to the local listener, as a
browser does when WHOOP redirects at once, and httpx.MockTransport stands in for WHOOP.
Synthetic values only.
"""
import asyncio
import io
import json
import os
import socket
import tempfile
import threading
import time
import unittest
import urllib.error
import urllib.request
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, parse_qsl, urlencode, urlsplit

import httpx

from private_files import assert_owner_only
from whoop_mcp import cli, config

CLIENT_ID = "synthetic-client-id"
CLIENT_SECRET = "synthetic-client-secret"
ENV_CREDENTIALS = {"WHOOP_CLIENT_ID": CLIENT_ID, "WHOOP_CLIENT_SECRET": CLIENT_SECRET}
RECOVERY = "/developer/v2/recovery"

try:
    import fcntl
except ImportError:  # Windows: token refreshes take no file lock there
    fcntl = None


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class FakeWhoop:
    """WHOOP's token endpoint and API: hands out numbered tokens, records each token request."""

    def __init__(self):
        self.token_forms = []

    def __call__(self, request):
        if request.url.path == "/oauth/oauth2/token":
            self.token_forms.append(dict(parse_qsl(request.content.decode())))
            n = len(self.token_forms)
            return httpx.Response(
                200,
                json={"access_token": f"at-{n}", "refresh_token": f"rt-{n}", "expires_in": 3600},
            )
        return httpx.Response(200, json={"records": []})


def client_factory(whoop):
    """cli._client, but talking to `whoop` instead of the network."""
    real = cli._client

    def make(client_id, client_secret):
        client = real(client_id, client_secret)
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(whoop))
        return client

    return make


class Browser:
    """Stands in for webbrowser.open: follows WHOOP's redirect back to the listener at once."""

    def __init__(self, approve=True):
        self.approve = approve
        self.opened = []
        self.status = None  # the listener's reply, or None if nothing listened yet

    def __call__(self, url, *_args, **_kwargs):
        self.opened.append(url)
        query = parse_qs(urlsplit(url).query)
        redirect = urlsplit(query["redirect_uri"][0])
        state = query["state"][0]
        reply = {"code": "auth-code-1"} if self.approve else {"error": "access_denied"}
        target = f"http://127.0.0.1:{redirect.port}{redirect.path}?{urlencode({**reply, 'state': state})}"
        try:
            with urllib.request.urlopen(target, timeout=5) as page:
                self.status = page.status
        except urllib.error.HTTPError as exc:
            self.status = exc.code
        except OSError:
            self.status = None
        return True


class CliTestCase(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"WHOOP_MCP_HOME": str(self.home)}))
        for key in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET", "TOKEN_STORE_PATH", "WHOOP_REDIRECT_URI"):
            os.environ.pop(key, None)
        self.whoop = FakeWhoop()
        self.enterContext(patch.object(cli, "_client", client_factory(self.whoop)))

    def run_cli(self, *argv):
        err = io.StringIO()
        with redirect_stderr(err):
            status = cli.main(list(argv))
        return status, err.getvalue()

    def auth(self, browser, port=None):
        port = port or free_port()
        with patch.object(cli.webbrowser, "open", browser):
            return self.run_cli(
                "auth", "--redirect-uri", f"http://localhost:{port}/callback", "--timeout", "5"
            )

    def saved_tokens(self):
        return json.loads(config.token_path().read_text(encoding="utf-8"))

    def refresh_with_saved_credentials(self):
        """What a later `whoop-mcp` does with no WHOOP_CLIENT_* variables: refresh from the files."""
        tokens = self.saved_tokens()
        tokens["expires_at"] = 0
        config.write_private_json(config.token_path(), tokens)
        creds = config.load_credentials()
        self.assertIsNotNone(creds, "nothing saved for a client that has no credential variables")

        async def run():
            client = cli._client(*creds)
            try:
                await client.request(RECOVERY)
            finally:
                await client.aclose()

        asyncio.run(run())


class AuthTests(CliTestCase):
    def test_browser_opens_only_once_the_listener_is_up(self):
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)
        browser = Browser()
        status, err = self.auth(browser)
        self.assertEqual(browser.status, 200, f"WHOOP's redirect found no listener:\n{err}")
        self.assertEqual(status, 0, err)
        self.assertEqual(self.whoop.token_forms[0]["code"], "auth-code-1")
        self.assertEqual(self.saved_tokens()["refresh_token"], "rt-1")

    def test_busy_port_fails_before_the_browser_opens(self):
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)
        browser = Browser()
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            status, err = self.auth(browser, port=other.getsockname()[1])
        self.assertEqual(status, 1)
        self.assertIn("Could not listen on port", err)
        self.assertEqual(browser.opened, [])
        self.assertNotIn("oauth2/auth", err, "the consent link was printed for a listener that never started")

    def test_credentials_from_the_environment_are_saved_for_later_refreshes(self):
        with patch.dict(os.environ, ENV_CREDENTIALS):
            status, err = self.auth(Browser())
        self.assertEqual(status, 0, err)
        self.assertEqual(config.saved_credentials(), (CLIENT_ID, CLIENT_SECRET))
        assert_owner_only(self, config.credentials_path())
        self.assertIn(f"Saved WHOOP_CLIENT_ID and WHOOP_CLIENT_SECRET to {config.credentials_path()}", err)

        # A client that starts whoop-mcp without the variables can still refresh.
        self.refresh_with_saved_credentials()
        refresh = self.whoop.token_forms[-1]
        self.assertEqual(refresh["grant_type"], "refresh_token")
        self.assertEqual((refresh["client_id"], refresh["client_secret"]), (CLIENT_ID, CLIENT_SECRET))
        self.assertEqual(self.saved_tokens()["refresh_token"], "rt-2")

    def test_credentials_from_the_environment_replace_other_saved_ones(self):
        # The new tokens belong to the app in the environment; the old app's credentials can't
        # refresh them.
        config.save_credentials("older-app-id", "older-app-secret")
        with patch.dict(os.environ, ENV_CREDENTIALS):
            status, err = self.auth(Browser())
        self.assertEqual(status, 0, err)
        self.assertEqual(config.saved_credentials(), (CLIENT_ID, CLIENT_SECRET))

    def test_failed_sign_in_saves_no_credentials_from_the_environment(self):
        config.save_credentials("older-app-id", "older-app-secret")
        with patch.dict(os.environ, ENV_CREDENTIALS):
            status, err = self.auth(Browser(approve=False))
        self.assertEqual(status, 1)
        self.assertIn("access_denied", err)
        self.assertEqual(config.saved_credentials(), ("older-app-id", "older-app-secret"))
        self.assertNotIn("Saved WHOOP_CLIENT_ID", err)

    def test_saved_credentials_are_not_written_again(self):
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)
        before = config.credentials_path().stat()
        status, err = self.auth(Browser())
        self.assertEqual(status, 0, err)
        self.assertNotIn("Saved WHOOP_CLIENT_ID", err)
        after = config.credentials_path().stat()
        self.assertEqual((after.st_ino, after.st_mtime_ns), (before.st_ino, before.st_mtime_ns))


class LogoutAndDoctorTests(CliTestCase):
    def setUp(self):
        super().setUp()
        config.save_credentials(CLIENT_ID, CLIENT_SECRET)
        config.write_private_json(
            config.token_path(),
            {"access_token": "at-0", "refresh_token": "rt-0", "expires_at": int(time.time()) + 3600},
        )
        self.lock = Path(f"{config.token_path()}.lock")

    def hold_lock(self):
        """Take the lock as a refresh in another process does; returns the descriptor."""
        fd = os.open(self.lock, os.O_RDWR | os.O_CREAT, 0o600)
        self.addCleanup(os.close, fd)
        fcntl.flock(fd, fcntl.LOCK_EX)
        return fd

    def test_logout_removes_a_leftover_lock_file(self):
        self.lock.touch()
        status, err = self.run_cli("logout")
        self.assertEqual(status, 0)
        self.assertFalse(config.token_path().exists())
        self.assertFalse(self.lock.exists())
        self.assertIn(str(self.lock), err)

    @unittest.skipUnless(fcntl, "token refreshes lock a file only on POSIX")
    def test_logout_after_a_refresh_leaves_no_token_files(self):
        self.refresh_with_saved_credentials()
        self.assertTrue(self.lock.exists(), "the refresh took no lock; is the file name still right?")
        self.run_cli("logout")
        self.assertEqual(sorted(p.name for p in self.home.iterdir()), ["credentials.json"])
        self.run_cli("logout", "--all")
        self.assertEqual(list(self.home.iterdir()), [])

    @unittest.skipUnless(fcntl, "token refreshes lock a file only on POSIX")
    def test_logout_waits_for_a_refresh_that_holds_the_lock(self):
        fd = self.hold_lock()
        err = io.StringIO()
        with redirect_stderr(err):
            logout = threading.Thread(target=cli.main, args=(["logout"],))
            logout.start()
            time.sleep(0.5)
            # Deleting the tokens now would let the running refresh write new ones afterwards.
            self.assertTrue(logout.is_alive())
            self.assertTrue(config.token_path().exists())
            fcntl.flock(fd, fcntl.LOCK_UN)  # the refresh finishes
            logout.join(10)
        self.assertFalse(logout.is_alive())
        self.assertIn("Waiting for another whoop-mcp process", err.getvalue())
        self.assertFalse(config.token_path().exists())
        self.assertFalse(self.lock.exists())

    @unittest.skipUnless(fcntl, "token refreshes lock a file only on POSIX")
    def test_logout_leaves_a_lock_that_is_still_held(self):
        self.hold_lock()
        with patch("whoop_mcp.client.REFRESH_LOCK_TIMEOUT", 0.2):
            status, err = self.run_cli("logout")
        self.assertEqual(status, 0)
        self.assertFalse(config.token_path().exists())
        self.assertTrue(self.lock.exists())
        self.assertIn(f"Left {self.lock} in place", err)

    def test_doctor_does_not_count_the_lock_file_as_a_problem(self):
        self.lock.touch()
        status, err = self.run_cli("doctor")
        self.assertEqual(status, 0, err)
        self.assertIn("WHOOP API:     OK", err)
        self.assertNotIn(".lock", err)

    def test_doctor_json_reports_a_working_api(self):
        out = io.StringIO()
        with redirect_stdout(out):
            status, err = self.run_cli("doctor", "--json")
        self.assertEqual(status, 0, err)
        data = json.loads(out.getvalue())
        self.assertEqual((data["credentials"], data["tokens"], data["api"]), ("found", "found", "ok"))
        self.assertIsNone(data["api_error"])
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main()
