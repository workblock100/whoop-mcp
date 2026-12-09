"""The cross-process refresh lock on `tokens.json.lock`, on Windows and POSIX alike.

WHOOP spends a refresh token when it answers, so two processes refreshing with the same one
lock the user out of one of them. Refreshes lock the file with msvcrt.locking on Windows and
flock on POSIX, and `whoop-mcp logout` waits on the same lock. These tests hold both to one
contract; they are what runs the Windows lock in CI (the Windows and macOS workflow).
Synthetic tokens only.
"""
import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from contextlib import redirect_stderr
from io import StringIO
from pathlib import Path
from unittest.mock import patch

import httpx

from whoop_mcp import cli, config
from whoop_mcp.client import TokenStore, WhoopAuthError, WhoopClient

try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
if sys.platform == "win32":
    import msvcrt

ROOT = Path(__file__).resolve().parents[1]
RECOVERY = "/developer/v2/recovery"

# One whoop-mcp process: it waits for the go file, then makes one API call that needs a refresh.
# Its fake WHOOP holds each refresh open for HOLD seconds, and with it the refresh lock.
CHILD = """
import asyncio, json, os, sys, time
import httpx
from whoop_mcp.client import TokenStore, WhoopClient

tokens, ready, go, hold = sys.argv[1], sys.argv[2], sys.argv[3], float(sys.argv[4])
refreshes = []

async def whoop(request):
    if request.url.path == "/oauth/oauth2/token":
        refreshes.append(request)
        await asyncio.sleep(hold)
        token = f"{os.getpid()}"
        return httpx.Response(200, json={
            "access_token": f"at-{token}", "refresh_token": f"rt-{token}", "expires_in": 3600,
        })
    return httpx.Response(200, json={"records": []})

async def main():
    client = WhoopClient("client-id", "client-secret", TokenStore(tokens))
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(whoop))
    open(ready, "w").close()
    while not os.path.exists(go):
        await asyncio.sleep(0.01)
    started = time.monotonic()
    await client.request("/developer/v2/recovery")
    print(json.dumps({
        "pid": os.getpid(), "refreshes": len(refreshes), "seconds": time.monotonic() - started,
    }))

asyncio.run(main())
"""


def try_lock(fd):
    """Take the lock on `fd` as another whoop-mcp process would; False if something holds it."""
    if fcntl is not None:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return False
        return True
    try:
        msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)  # the first byte; a new descriptor is at 0
    except PermissionError:  # EACCES: a locking violation
        return False
    return True


def unlock_and_close(fd):
    if fcntl is None:
        msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
    os.close(fd)


class LockFileMixin:
    lock: Path

    def hold_lock(self):
        """Take the lock as a refresh in another process does; returns what releases it."""
        fd = os.open(self.lock, os.O_RDWR | os.O_CREAT, 0o600)
        if not try_lock(fd):
            os.close(fd)
            self.fail("the lock was already held")
        held = [fd]

        def release():
            if held:
                unlock_and_close(held.pop())

        self.addCleanup(release)
        return release

    def lock_is_free(self):
        fd = os.open(self.lock, os.O_RDWR | os.O_CREAT, 0o600)
        if try_lock(fd):
            unlock_and_close(fd)
            return True
        os.close(fd)
        return False


class RefreshLockTests(LockFileMixin, unittest.TestCase):
    def setUp(self):
        self.dir = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path = self.dir / "tokens.json"
        self.lock = self.dir / "tokens.json.lock"

    def seed_expired(self):
        config.write_private_json(self.path, {
            "access_token": "at-1", "refresh_token": "rt-1", "expires_at": int(time.time()) - 10,
        })

    def test_two_processes_refreshing_at_once_send_one_refresh_request(self):
        self.seed_expired()
        hold = 1.5
        go = self.dir / "go"
        env = dict(os.environ, PYTHONPATH=str(ROOT))
        children = []
        for n in range(2):
            ready = self.dir / f"ready-{n}"
            child = subprocess.Popen(
                [sys.executable, "-c", CHILD, str(self.path), str(ready), str(go), str(hold)],
                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True,
            )
            self.addCleanup(child.wait)
            self.addCleanup(child.kill)
            children.append((child, ready))
        deadline = time.monotonic() + 60
        while not all(ready.exists() for _, ready in children):
            for child, _ in children:
                if child.poll() is not None:
                    self.fail(f"a process stopped before it was ready: {child.stderr.read()}")
            self.assertLess(time.monotonic(), deadline, "the processes never got ready")
            time.sleep(0.02)
        go.touch()  # both refresh now, with the same expired token

        results = []
        for child, _ in children:
            out, err = child.communicate(timeout=60)
            self.assertEqual(child.returncode, 0, err)
            results.append(json.loads(out))

        self.assertEqual(sorted(r["refreshes"] for r in results), [0, 1], results)
        refresher = next(r for r in results if r["refreshes"])
        waiter = next(r for r in results if not r["refreshes"])
        # The other process waited on the lock, then used the tokens the refresh saved.
        self.assertGreater(waiter["seconds"], hold / 3, results)
        saved = json.loads(self.path.read_text(encoding="utf-8"))
        self.assertEqual(saved["refresh_token"], f"rt-{refresher['pid']}")

    def test_a_refresh_holds_the_lock_and_releases_it_when_whoop_refuses(self):
        self.seed_expired()
        held_during_refresh = []

        def whoop(request):
            held_during_refresh.append(not self.lock_is_free())
            return httpx.Response(400, json={"error": "invalid_grant"})

        client = WhoopClient("client-id", "client-secret", TokenStore(self.path))
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(whoop))
        with self.assertRaises(WhoopAuthError):
            asyncio.run(client.request(RECOVERY))
        self.assertEqual(held_during_refresh, [True])
        self.assertTrue(self.lock_is_free())

    def test_an_error_inside_the_lock_releases_it(self):
        store = TokenStore(self.path)

        async def fail_inside():
            async with store.refresh_lock():
                self.assertFalse(self.lock_is_free())
                raise RuntimeError("the refresh broke")

        with self.assertRaises(RuntimeError):
            asyncio.run(fail_inside())
        self.assertTrue(self.lock_is_free())

    def test_a_refresh_waits_without_blocking_and_goes_ahead_when_released(self):
        release = self.hold_lock()
        store = TokenStore(self.path)

        async def run():
            entered = asyncio.Event()

            async def refresh():
                async with store.refresh_lock():
                    entered.set()

            task = asyncio.create_task(refresh())
            await asyncio.sleep(0.3)  # the event loop runs while the refresh waits
            self.assertFalse(entered.is_set())
            release()  # the other process's refresh finishes
            await asyncio.wait_for(task, 5)

        asyncio.run(run())
        self.assertTrue(self.lock_is_free())

    def test_a_refresh_goes_ahead_after_the_timeout_if_the_lock_stays_held(self):
        self.hold_lock()
        store = TokenStore(self.path)

        async def enter():
            started = time.monotonic()
            async with store.refresh_lock():
                return time.monotonic() - started

        with patch("whoop_mcp.client.REFRESH_LOCK_TIMEOUT", 0.3):
            waited = asyncio.run(enter())
        self.assertGreaterEqual(waited, 0.3)
        self.assertLess(waited, 5)

    def test_a_cancelled_wait_leaves_the_lock_free(self):
        release = self.hold_lock()
        store = TokenStore(self.path)

        async def run():
            async def refresh():
                async with store.refresh_lock():
                    pass

            task = asyncio.create_task(refresh())
            await asyncio.sleep(0.2)
            task.cancel()  # e.g. the MCP client stops the tool call
            with self.assertRaises(asyncio.CancelledError):
                await task

        asyncio.run(run())
        release()
        self.assertTrue(self.lock_is_free())


class LogoutLockTests(LockFileMixin, unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"WHOOP_MCP_HOME": str(self.home)}))
        for key in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET", "TOKEN_STORE_PATH", "WHOOP_REDIRECT_URI"):
            os.environ.pop(key, None)
        config.write_private_json(config.token_path(), {
            "access_token": "at-1", "refresh_token": "rt-1", "expires_at": int(time.time()) - 10,
        })
        self.lock = Path(f"{config.token_path()}.lock")

    def logout(self):
        err = StringIO()
        with redirect_stderr(err):
            status = cli.main(["logout"])
        return status, err.getvalue()

    def test_logout_after_a_refresh_leaves_no_token_files(self):
        def whoop(request):
            if request.url.path == "/oauth/oauth2/token":
                return httpx.Response(200, json={
                    "access_token": "at-2", "refresh_token": "rt-2", "expires_in": 3600,
                })
            return httpx.Response(200, json={"records": []})

        client = WhoopClient("client-id", "client-secret", TokenStore(config.token_path()))
        client._http = httpx.AsyncClient(transport=httpx.MockTransport(whoop))
        asyncio.run(client.request(RECOVERY))
        self.assertTrue(self.lock.exists(), "the refresh took no lock; is the file name still right?")

        status, err = self.logout()
        self.assertEqual(status, 0)
        self.assertEqual(list(self.home.iterdir()), [])
        self.assertIn(str(self.lock), err)

    def test_logout_waits_for_a_refresh_that_holds_the_lock(self):
        release = self.hold_lock()
        err = StringIO()
        with redirect_stderr(err):
            logout = threading.Thread(target=cli.main, args=(["logout"],))
            logout.start()
            time.sleep(0.5)
            # Deleting the tokens now would let the running refresh write new ones afterwards.
            self.assertTrue(logout.is_alive())
            self.assertTrue(config.token_path().exists())
            release()  # the refresh finishes and closes the lock file
            logout.join(10)
        self.assertFalse(logout.is_alive())
        self.assertIn("Waiting for another whoop-mcp process", err.getvalue())
        self.assertFalse(config.token_path().exists())
        self.assertFalse(self.lock.exists())

    def test_logout_leaves_a_lock_that_is_still_held(self):
        self.hold_lock()
        with patch("whoop_mcp.client.REFRESH_LOCK_TIMEOUT", 0.2):
            status, err = self.logout()
        self.assertEqual(status, 0)
        self.assertFalse(config.token_path().exists())
        self.assertTrue(self.lock.exists())
        self.assertIn(f"Left {self.lock} in place", err)


if __name__ == "__main__":
    unittest.main()
