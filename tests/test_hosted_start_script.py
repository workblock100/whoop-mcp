"""start.sh, the laptop script that runs hosted mode behind a cloudflared quick tunnel.

Each test runs a copy of the script in a temporary folder, with its /tmp log paths moved into
that folder and stand-ins on PATH for cloudflared, curl, pkill, ps and sleep, so no real tunnel
or server is started or stopped. The script's `.venv/bin/python` is a stand-in server too.
"""
import os
import re
import shutil
import signal
import subprocess
import tempfile
import unittest
from pathlib import Path

START_SH = Path(__file__).resolve().parent.parent / "start.sh"
TUNNEL_URL = "https://synthetic-test-tunnel.trycloudflare.com"

# Answers like curl: the local health URL fails LOCAL_FAILURES times (connection refused, as
# while the server starts), then works; the tunnel URL works only if TUNNEL_UP is yes.
CURL = """
for arg in "$@"; do url=$arg; done
case "$url" in
  http://127.0.0.1:8080/health)
    tries=$(( $(cat "$STUB_STATE/local-tries" 2>/dev/null || echo 0) + 1 ))
    echo "$tries" > "$STUB_STATE/local-tries"
    [ "$tries" -gt "$LOCAL_FAILURES" ] || exit 7 ;;
  *)
    [ "$TUNNEL_UP" = yes ] || exit 6 ;;
esac
printf '{"ok":true}'
"""


@unittest.skipUnless(os.name == "posix" and shutil.which("bash"), "start.sh is a bash script")
class StartScriptTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.logs = self.root / "logs"
        self.logs.mkdir()
        script = START_SH.read_text(encoding="utf-8")
        self.assertIn("/tmp/whoop-mcp.log", script)
        (self.root / "start.sh").write_text(script.replace("/tmp/", f"{self.logs}/"), encoding="utf-8")
        (self.root / ".env").write_text(
            "PUBLIC_URL=https://old-synthetic-tunnel.trycloudflare.com\n", encoding="utf-8"
        )
        self.real_sleep = shutil.which("sleep")
        self.bin = self.root / "bin"
        self.stub(self.bin / "sleep", f'exec "{self.real_sleep}" 0.05')
        self.stub(self.bin / "pkill", "exit 1")
        self.stub(self.bin / "ps", "exit 0")
        self.stub(self.bin / "cloudflared", f'echo "$@" > "$STUB_STATE/cloudflared-args"\necho "INF |  {TUNNEL_URL}  |"')
        self.stub(self.bin / "curl", CURL)

    def stub(self, path, body):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"#!/bin/sh\n{body}\n", encoding="utf-8")
        path.chmod(0o755)

    def run_script(self, server, local_failures, tunnel_up):
        self.stub(self.root / ".venv" / "bin" / "python", server)
        env = dict(
            os.environ,
            PATH=f"{self.bin}{os.pathsep}{os.environ['PATH']}",
            STUB_STATE=str(self.root),
            LOCAL_FAILURES=str(local_failures),
            TUNNEL_UP=tunnel_up,
        )
        return subprocess.run(
            ["bash", str(self.root / "start.sh")],
            env=env,
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=120,
        )

    def test_waits_for_a_slow_server_and_reports_a_tunnel_that_isnt_up_yet(self):
        # The server answers on the third try and the new tunnel URL doesn't answer yet. The
        # script used to check once after a fixed 3 seconds and stop there, under set -e,
        # without printing the connector details.
        done = self.run_script(f'exec "{self.real_sleep}" 60', local_failures=2, tunnel_up="no")
        started = re.search(r"server PID: (\d+)", done.stdout)
        if started:
            self.addCleanup(stop, int(started.group(1)))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn('{"ok":true}', done.stdout)
        self.assertIn(f"Try {TUNNEL_URL}/health again", done.stdout)
        self.assertIn("== ready ==", done.stdout)
        self.assertIn(f"Connector URL format: {TUNNEL_URL}/<MCP_SECRET>/mcp", done.stdout)
        self.assertIn(f"MCP_AUTH_MODE=bearer: {TUNNEL_URL}/mcp", done.stdout)
        self.assertIn(f"PUBLIC_URL={TUNNEL_URL}\n", (self.root / ".env").read_text(encoding="utf-8"))

    def test_server_listens_on_loopback_and_counts_attempts_per_tunnel_visitor(self):
        # Only cloudflared, on the same machine, needs to reach the server, so it isn't opened
        # to the local network. Every request arrives from cloudflared's own address, so the
        # limit on attempts at the connector secret reads the visitor's address that the tunnel
        # adds, CF-Connecting-IP, rather than counting all visitors as one.
        server = f'echo "HOST=$HOST CLIENT_IP_HEADER=$CLIENT_IP_HEADER" > "$STUB_STATE/server-env"\nexec "{self.real_sleep}" 60'
        done = self.run_script(server, local_failures=0, tunnel_up="yes")
        started = re.search(r"server PID: (\d+)", done.stdout)
        if started:
            self.addCleanup(stop, int(started.group(1)))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertEqual(
            (self.root / "server-env").read_text(encoding="utf-8"),
            "HOST=127.0.0.1 CLIENT_IP_HEADER=CF-Connecting-IP\n",
        )
        self.assertIn(
            "--url http://127.0.0.1:8080", (self.root / "cloudflared-args").read_text(encoding="utf-8")
        )

    def test_a_server_that_exits_at_start_is_reported_with_its_error(self):
        # A bad .env makes the server exit at once with a message in its log. The script used
        # to stop silently at the health check instead of saying so.
        message = "MCP_SECRET must be set to a long random string (synthetic test message)"
        done = self.run_script(f'echo "{message}" >&2\nexit 1', local_failures=1000, tunnel_up="no")
        self.assertEqual(done.returncode, 1, done.stdout + done.stderr)
        self.assertIn("FAILED: the server stopped", done.stdout)
        self.assertIn(message, done.stdout)
        self.assertNotIn("== ready ==", done.stdout)


def stop(pid):
    try:
        os.kill(pid, signal.SIGTERM)
    except ProcessLookupError:
        pass


if __name__ == "__main__":
    unittest.main()
