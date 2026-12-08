"""Regression tests for the local sign-in listener and the private token file writer.

Standard library only, like the code under test.
"""
import os
import socket
import stat
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from pathlib import Path
from unittest.mock import patch

from whoop_mcp import config, local_auth
from whoop_mcp.local_auth import CallbackError, wait_for_callback

STATE = "expected-state"


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def get(url):
    """(status, body) for a GET, retrying while the listener starts."""
    for _ in range(50):
        try:
            with urllib.request.urlopen(url, timeout=2) as reply:
                return reply.status, reply.read().decode()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read().decode()
        except OSError:
            threading.Event().wait(0.1)
    raise AssertionError(f"listener never answered {url}")


class Listener:
    """Runs wait_for_callback in a thread and keeps its outcome."""

    def __init__(self, timeout=10):
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}/callback"
        self.outcome = {}
        self.thread = threading.Thread(target=self._wait, args=(timeout,))
        self.thread.start()

    def _wait(self, timeout):
        try:
            self.outcome["code"] = wait_for_callback(
                f"http://localhost:{self.port}/callback", STATE, timeout=timeout
            )
        except CallbackError as exc:
            self.outcome["error"] = str(exc)

    def finish(self):
        self.thread.join(10)
        return self.outcome


class CallbackListenerTests(unittest.TestCase):
    def test_stray_and_forged_requests_do_not_end_the_sign_in(self):
        listener = Listener()
        status, body = get(f"{listener.base}?code=attacker&state=%3Cscript%3Ex%3C%2Fscript%3E")
        self.assertEqual(status, 400)
        self.assertNotIn("<script>", body)
        self.assertEqual(get(f"{listener.base}?code=attacker")[0], 400)
        self.assertEqual(get(f"{listener.base}?error=access_denied")[0], 400)
        self.assertTrue(listener.thread.is_alive(), "a request without this state ended the wait")
        self.assertEqual(get(f"{listener.base}?code=real&state={STATE}")[0], 200)
        self.assertEqual(listener.finish(), {"code": "real"})

    def test_requests_after_the_reply_cannot_change_its_result(self):
        release = threading.Event()

        class SlowStopServer(local_auth._CallbackServer):
            def shutdown(self):
                release.wait(10)  # keep serving until the test has sent its late request
                super().shutdown()

        with patch.object(local_auth, "_CallbackServer", SlowStopServer):
            listener = Listener()
            self.assertEqual(get(f"{listener.base}?code=real&state={STATE}")[0], 200)
            late = get(f"{listener.base}?error=access_denied&state={STATE}")
            release.set()
            outcome = listener.finish()
        self.assertEqual(late[0], 409)
        self.assertEqual(outcome, {"code": "real"})

    def test_error_code_from_the_redirect_is_cleaned_before_display(self):
        listener = Listener()
        status, body = get(f"{listener.base}?error=%1B%5B2Jdenied%3Cb%3E&state={STATE}")
        self.assertEqual(status, 400)
        self.assertNotIn("<b>", body)
        error = listener.finish()["error"]
        self.assertNotIn("\x1b", error)
        self.assertIn("denied", error)


@unittest.skipUnless(os.name == "posix", "POSIX permission bits")
class PrivateJsonTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"WHOOP_MCP_HOME": str(self.root / "home")}))

    def mode(self, path):
        return stat.S_IMODE(path.stat().st_mode)

    def test_existing_folder_keeps_its_permissions(self):
        # TOKEN_STORE_PATH=./tokens.json (hosted local dev) must not chmod the working folder.
        shared = self.root / "project"
        shared.mkdir()
        os.chmod(shared, 0o755)
        config.write_private_json(shared / "tokens.json", {"refresh_token": "synthetic"})
        self.assertEqual(self.mode(shared), 0o755)
        self.assertEqual(self.mode(shared / "tokens.json"), 0o600)

    def test_new_folders_and_the_config_folder_are_private(self):
        created = self.root / "new" / "deeper"
        config.write_private_json(created / "tokens.json", {})
        self.assertEqual(self.mode(created), 0o700)
        home = config.config_dir()
        home.mkdir(parents=True)
        os.chmod(home, 0o755)
        config.write_private_json(config.token_path(), {})
        self.assertEqual(self.mode(home), 0o700)
        self.assertEqual(self.mode(config.token_path()), 0o600)

    def test_data_is_flushed_before_the_rename(self):
        with patch("whoop_mcp.config.os.fsync") as fsync:
            config.write_private_json(self.root / "tokens.json", {"refresh_token": "synthetic"})
        fsync.assert_called_once()

    def test_symlinked_target_is_replaced_not_written_through(self):
        outside = self.root / "outside.json"
        outside.write_text("untouched")
        link = self.root / "tokens.json"
        link.symlink_to(outside)
        config.write_private_json(link, {"refresh_token": "synthetic"})
        self.assertEqual(outside.read_text(), "untouched")
        self.assertFalse(link.is_symlink())
        self.assertEqual(self.mode(link), 0o600)
        self.assertEqual([p.name for p in self.root.iterdir() if p.name.startswith(".")], [])


if __name__ == "__main__":
    unittest.main()
