import socket
import threading
import unittest
import urllib.error
import urllib.request

from whoop_mcp.local_auth import CallbackError, wait_for_callback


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

    def test_times_out(self):
        with self.assertRaises(CallbackError):
            wait_for_callback(f"http://localhost:{free_port()}/callback", "s", timeout=0.2)


if __name__ == "__main__":
    unittest.main()
