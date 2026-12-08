import socket
import threading
import time
import unittest
import urllib.error
import urllib.request
from http.server import BaseHTTPRequestHandler
from unittest.mock import patch

from whoop_mcp.local_auth import CallbackError, _CallbackServer, wait_for_callback


def free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class CallbackTests(unittest.TestCase):
    def run_flow(self, query, timeout=10):
        port = free_port()
        redirect = f"http://localhost:{port}/callback"
        outcome = {}

        def wait():
            try:
                outcome["code"] = wait_for_callback(redirect, "expected-state", timeout=timeout)
            except CallbackError as exc:
                outcome["error"] = str(exc)

        thread = threading.Thread(target=wait)
        thread.start()
        url = f"http://127.0.0.1:{port}/callback?{query}"
        for _ in range(50):
            try:
                urllib.request.urlopen(url, timeout=2).read()
                break
            except urllib.error.HTTPError:
                break
            except OSError:
                threading.Event().wait(0.1)
        thread.join(10)
        return outcome

    def test_returns_code_when_state_matches(self):
        self.assertEqual(self.run_flow("code=abc&state=expected-state"), {"code": "abc"})

    def test_wrong_state_is_refused_and_does_not_end_the_wait(self):
        outcome = self.run_flow("code=abc&state=other", timeout=1)
        self.assertIn("Timed out", outcome["error"])
        self.assertIn("did not match", outcome["error"])

    def test_reports_denied_access(self):
        self.assertIn("access_denied", self.run_flow("error=access_denied&state=expected-state")["error"])

    def test_refuses_non_local_redirect(self):
        with self.assertRaises(CallbackError):
            wait_for_callback("https://example.com/callback", "s", timeout=1)

    def test_busy_port_fails_at_once(self):
        # Another program already listens on the redirect port: say so at once, in words the
        # CLI can print (Windows' raw error even reads as a permissions problem).
        with socket.socket() as other:
            other.bind(("127.0.0.1", 0))
            other.listen()
            port = other.getsockname()[1]
            started = time.monotonic()
            with self.assertRaises(CallbackError) as caught:
                wait_for_callback(f"http://localhost:{port}/callback", "s", timeout=5)
        self.assertLess(time.monotonic() - started, 4)
        self.assertIn(f"Could not listen on port {port}", str(caught.exception))

    def test_no_other_program_can_bind_over_the_listener(self):
        # Windows lets a second SO_REUSEADDR socket share a port whose listener set it too,
        # and then either one may get the redirect.
        with _CallbackServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
            with socket.socket() as other:
                other.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                with self.assertRaises(OSError):
                    other.bind(server.server_address)

    def test_listener_skips_the_reverse_name_lookup(self):
        # socket.getfqdn("127.0.0.1") took 35 s on a macOS runner, delaying the listener.
        with patch("socket.getfqdn", side_effect=AssertionError("reverse name lookup")):
            with _CallbackServer(("127.0.0.1", 0), BaseHTTPRequestHandler) as server:
                self.assertEqual(server.server_port, server.server_address[1])

    def test_times_out(self):
        with self.assertRaises(CallbackError):
            wait_for_callback(f"http://localhost:{free_port()}/callback", "s", timeout=0.2)


if __name__ == "__main__":
    unittest.main()
