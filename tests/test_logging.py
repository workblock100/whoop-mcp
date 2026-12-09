"""Opt-in debug logs (whoop_mcp/log.py): quiet by default, stderr only, and never a secret.

The tests turn logs on through WHOOP_MCP_LOG, as a user would, and run the real code paths:
tool calls, WHOOP requests and paging, token refreshes, a failed refresh, hosted sign-in and a
stdio launch. Client secrets, tokens and codes are random strings shaped like real ones, and
everything written is searched for each of them.
"""
import asyncio
import contextlib
import io
import logging
import os
import secrets
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from test_hosted_e2e import (
    CLIENT_ID,
    PROFILE_PATH,
    RECOVERY_RECORD,
    REDIRECT_URI,
    FakeWhoop,
    HostedTestCase,
    _LaterClock,
)
from whoop_mcp import hosted, log
from whoop_mcp.client import TokenStore, WhoopAuthError, WhoopClient
from whoop_mcp.tools import RECOVERY, register_tools

ROOT = Path(__file__).resolve().parents[1]
# The start of a log line: timestamp, program and level, then the message.
LOG_LINE = r"(?m)^\d{4}-\d\d-\d\d \d\d:\d\d:\d\d,\d{3} whoop-mcp (DEBUG|INFO) "
TOOL_LINE = LOG_LINE.replace("(DEBUG|INFO)", "INFO") + r"tool get_trends\(days=7\) ok in \d+ ms$"


def logs_on(test, level):
    """Set WHOOP_MCP_LOG=level for the rest of `test` and capture stdout and stderr.

    Returns the captured stderr. The code under test applies the setting itself (register_tools
    does), or the test calls log.configure(). Afterwards the setting is put back and applied.
    """
    test.addCleanup(log.configure)  # runs after the environment is restored, so logs go off
    test.enterContext(patch.dict(os.environ, {log.ENV_VAR: level}))
    test.stdout = test.enterContext(contextlib.redirect_stdout(io.StringIO()))
    return test.enterContext(contextlib.redirect_stderr(io.StringIO()))


class RealLookingWhoop(FakeWhoop):
    """The hosted tests' fake WHOOP, issuing codes and tokens that look like real ones.

    It also serves recovery in two pages, and with echo_secrets set it answers the profile with
    an error page that repeats the bearer token and the client secret, as a broken proxy might.
    """

    echo_secrets = False

    def _new(self, kind):
        value = secrets.token_urlsafe(32)
        self.labels[value] = kind
        return value

    def _api(self, request):
        reply = super()._api(request)  # checks the bearer token and records the request
        if reply.status_code != 200:
            return reply
        if request.url.path == PROFILE_PATH and self.echo_secrets:
            return httpx.Response(500, text=(
                f"proxy error. Authorization: {request.headers['Authorization']} "
                f"client secret {self.client_secret}"
            ))
        if request.url.path == RECOVERY:
            if request.url.params.get("nextToken") is None:
                return httpx.Response(200, json={"records": [RECOVERY_RECORD], "next_token": "page-2"})
            older = dict(RECOVERY_RECORD, cycle_id=93844)
            return httpx.Response(200, json={"records": [older], "next_token": None})
        return reply


class RootHandler(logging.Handler):
    """Collects the records that reach the root logger."""

    def __init__(self):
        super().__init__()
        self.records = []

    def emit(self, record):
        self.records.append(record)


def whoop_client(test, fake):
    """A WhoopClient with an empty token file, whose requests all go to `fake`."""
    store = TokenStore(Path(test.enterContext(tempfile.TemporaryDirectory())) / "tokens.json")
    client = WhoopClient(CLIENT_ID, fake.client_secret, store)
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return client


class ClientLogTests(unittest.TestCase):
    """Tool calls, WHOOP requests, paging and token refreshes, run in this process."""

    def run_scenario(self, level):
        """Run tools and sign-ins through a fake WHOOP with logs at `level`; return the log.

        Covers a 401 answered by a refresh and a retry, a two-page collection, an error reply
        that repeats the bearer token and the client secret, a refresh WHOOP refuses, and a
        code exchange that works and one that doesn't.
        """
        err = logs_on(self, level)
        root = RootHandler()
        logging.getLogger().addHandler(root)
        self.addCleanup(logging.getLogger().removeHandler, root)

        self.fake = RealLookingWhoop(CLIENT_ID, secrets.token_hex(32))
        self.stale_access = secrets.token_urlsafe(32)  # WHOOP no longer accepts it
        self.refused_code = secrets.token_urlsafe(32)  # WHOOP never issued it
        client = whoop_client(self, self.fake)
        mcp = FastMCP("whoop-log-test")
        register_tools(mcp, client)

        async def scenario():
            await client.store.update(
                access_token=self.stale_access,
                refresh_token=self.fake.add_refresh_token(),
                expires_at=int(time.time()) + 3600,
            )
            await mcp.call_tool("get_trends", {"days": 7})
            self.fake.echo_secrets = True
            with self.assertRaises(ToolError):
                await mcp.call_tool("get_profile", {})
            self.fake.valid_access.clear()
            self.fake.valid_refresh.clear()
            with self.assertRaises(ToolError):
                await mcp.call_tool("get_recent_sleep", {"days": 3})
            await client.exchange_code(self.fake.issue_code(), REDIRECT_URI)
            with self.assertRaises(WhoopAuthError):
                await client.exchange_code(self.refused_code, REDIRECT_URI)
            await client.aclose()

        asyncio.run(scenario())
        self.assertEqual(self.stdout.getvalue(), "", "a log line reached stdout")
        self.assertEqual([r for r in root.records if r.name.startswith("whoop_mcp")], [])
        return err.getvalue()

    def assert_no_secrets(self, text):
        sensitive = {
            self.fake.client_secret: "the client secret",
            self.stale_access: "the stale access token",
            self.refused_code: "the refused code",
            **self.fake.labels,
        }
        for value, label in sensitive.items():
            self.assertNotIn(value, text, f"{label} is in the log")
        self.assertNotRegex(text, r"(?i)bearer (?!\[redacted\])")

    def test_debug_logs_tools_requests_paging_and_refreshes_without_secrets(self):
        text = self.run_scenario("debug")
        self.assert_no_secrets(text)
        self.assertRegex(text, TOOL_LINE)
        for expected in (
            "DEBUG tool get_trends(days=7) started",
            f"DEBUG GET {RECOVERY} params={{'start': ",
            "'limit': 25} -> 401 in ",
            "INFO token refresh: started",
            "INFO token refresh: WHOOP answered 200 in ",
            "INFO token refresh: finished, new tokens saved",
            "'limit': 25, 'nextToken': 'page-2'} -> 200 in ",
            f"DEBUG paging {RECOVERY}: 1 records so far, more pages",
            f"DEBUG paging {RECOVERY}: 2 records so far, last page",
            # The client hid the bearer token in the error reply; the log filter hides the
            # client secret the reply repeats.
            "INFO tool get_profile() failed after ",
            "WhoopAuthError: WHOOP API 500 on /developer/v2/user/profile/basic: proxy error. "
            "Authorization: Bearer [redacted] client secret [redacted]",
            "INFO token refresh: WHOOP answered 400 in ",
            "INFO tool get_recent_sleep(days=3, limit=25, next_token=None) failed after ",
            "WhoopAuthError: Refresh failed: 400 invalid_grant",
            "INFO sign-in: WHOOP answered the code exchange with 200 in ",
            "INFO sign-in: WHOOP answered the code exchange with 400 in ",
        ):
            self.assertIn(expected, text)

    def test_info_leaves_out_requests_and_paging(self):
        text = self.run_scenario("info")
        self.assert_no_secrets(text)
        self.assertRegex(text, TOOL_LINE)
        self.assertIn("INFO token refresh: finished, new tokens saved", text)
        self.assertNotIn("DEBUG", text)
        self.assertNotIn(" GET ", text)
        self.assertNotIn("paging", text)

    def test_collect_says_when_it_stops_at_its_cap(self):
        err = logs_on(self, "debug")
        log.configure()
        fake = RealLookingWhoop(CLIENT_ID, secrets.token_hex(32))
        client = whoop_client(self, fake)

        async def collect():
            await client.store.update(refresh_token=fake.add_refresh_token())
            try:
                return await client.collect(RECOVERY, "2026-01-01T00:00:00.000Z", "2026-01-08T00:00:00.000Z", 1)
            finally:
                await client.aclose()

        self.assertEqual(len(asyncio.run(collect())), 1)
        self.assertIn(f"DEBUG paging {RECOVERY}: stopped at the 1-record cap", err.getvalue())


class QuietByDefaultTests(unittest.TestCase):
    def serve(self, setting):
        """Register the tools with WHOOP_MCP_LOG at `setting` (None: unset) and call one.

        Returns the tools FastMCP lists, whether tracing replaced `mcp.tool`, and stderr.
        """
        environ = {k: v for k, v in os.environ.items() if k != log.ENV_VAR}
        if setting is not None:
            environ[log.ENV_VAR] = setting
        err, out = io.StringIO(), io.StringIO()
        self.addCleanup(log.configure)
        with patch.dict(os.environ, environ, clear=True), contextlib.redirect_stderr(err), \
                contextlib.redirect_stdout(out):
            mcp = FastMCP("whoop-log-test")
            client = whoop_client(self, FakeWhoop(CLIENT_ID, secrets.token_hex(32)))
            register_tools(mcp, client)
            tools = [tool.model_dump() for tool in asyncio.run(mcp.list_tools())]
            with self.assertRaises(ToolError):  # no tokens, so it fails before any request
                asyncio.run(mcp.call_tool("get_profile", {}))
            log.logger.info("a line logged directly")
            asyncio.run(client.aclose())
        self.assertEqual(out.getvalue(), "")
        return tools, "tool" in vars(mcp), err.getvalue()

    def test_unset_or_off_logs_nothing_and_leaves_the_tools_alone(self):
        for setting in (None, "", "off", " OFF "):
            with self.subTest(setting=setting):
                _, traced, err = self.serve(setting)
                self.assertFalse(traced)
                self.assertNotRegex(err, LOG_LINE)

    def test_an_unknown_value_says_so_and_logs_nothing(self):
        _, traced, err = self.serve("verbose")
        self.assertFalse(traced)
        self.assertIn(
            "whoop-mcp: WHOOP_MCP_LOG='verbose' is not debug, info or off, so logs are off.\n", err
        )
        self.assertNotRegex(err, LOG_LINE)

    def test_tracing_keeps_every_tool_name_description_and_schema(self):
        quiet, _, _ = self.serve(None)
        for setting in ("info", "DEBUG"):
            with self.subTest(setting=setting):
                tools, traced, err = self.serve(setting)
                self.assertTrue(traced)
                self.assertEqual(tools, quiet)
                self.assertIn("whoop-mcp INFO tool get_profile() failed after ", err)
                self.assertIn("whoop-mcp INFO a line logged directly", err)


class RedactionTests(unittest.TestCase):
    def test_patterns_hide_credentials_by_their_shape(self):
        cases = {
            "Authorization: Bearer abc.def-ghi": "Authorization: [redacted]",
            "{'authorization': 'Basic dXNlcjpwYXNz'}": "{'authorization': '[redacted]'}",
            '{"access_token": "AAA111", "refresh_token": "BBB222", "expires_in": 3600}':
                '{"access_token": "[redacted]", "refresh_token": "[redacted]", "expires_in": 3600}',
            "/auth/callback?code=C0DE&state=ST4TE&scope=read":
                "/auth/callback?code=[redacted]&state=[redacted]&scope=read",
            "client_secret=s3cr3t, password: hunter2": "client_secret=[redacted], password: [redacted]",
            "sent bearer xyz to WHOOP": "sent bearer [redacted] to WHOOP",
            # Already hidden stays as it is, and names inside longer words are left alone.
            "Authorization: Bearer [redacted]": "Authorization: Bearer [redacted]",
            "token refresh: started; next_token=abc nextToken=def":
                "token refresh: started; next_token=abc nextToken=def",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertEqual(log.redact(text), expected)

    def test_registered_values_are_hidden_plain_and_url_encoded(self):
        secret = secrets.token_urlsafe(24) + "/+="
        log.register_secret(secret)
        encoded = secret.replace("/", "%2F").replace("+", "%2B").replace("=", "%3D")
        self.assertEqual(log.redact(f"x {secret} y {encoded}"), "x [redacted] y [redacted]")
        log.register_secret("short", None)  # ignored: too short to be a real secret
        self.assertEqual(log.redact("a short word"), "a short word")

    def test_old_rotating_tokens_are_dropped_but_lasting_secrets_stay(self):
        lasting = secrets.token_urlsafe(32)
        log.register_secret(lasting)
        first = secrets.token_urlsafe(32)
        log.register_tokens({"access_token": first})
        self.assertEqual(log.redact(first), "[redacted]")
        for _ in range(log.MAX_ROTATING):
            log.register_secret(secrets.token_urlsafe(32), rotating=True)
        self.assertEqual(log.redact(first), first)
        self.assertEqual(log.redact(lasting), "[redacted]")

    def test_message_traceback_stack_and_child_records_are_scrubbed(self):
        err = logs_on(self, "debug")
        log.configure()
        # Random text registered as a secret, then logged on purpose in every way a record
        # can carry it, to show that the filter catches each one.
        planted = os.urandom(24).hex()
        log.register_secret(planted)
        log.logger.info("a value %s", planted)
        log.logger.info({"access_token": "plain-value-123"})
        try:
            raise RuntimeError(f"failed with {planted}")
        except RuntimeError:
            log.logger.exception("caught")
        log.logger.handle(log.logger.makeRecord(
            "whoop_mcp", logging.INFO, __file__, 1, "with a stack", None, None,
            sinfo=f"Stack (most recent call last):\n  {planted}",
        ))
        logging.getLogger("whoop_mcp.child").info("child %s", planted)
        log.logger.info("%s and %s", "one argument short")  # logged anyway, nothing raised
        with self.assertLogs("whoop_mcp", "INFO") as other:  # a handler someone else attached
            log.logger.info("token=%s", planted)

        text = err.getvalue()
        self.assertNotIn(planted, text)
        self.assertNotIn("plain-value-123", text)
        for expected in (
            "INFO a value [redacted]",
            "{'access_token': '[redacted]'}",
            "RuntimeError: failed with [redacted]",
            "Stack (most recent call last):\n  [redacted]",
            "INFO child [redacted]",
            "INFO %s and %s ('one argument short',)",
        ):
            self.assertIn(expected, text)
        self.assertEqual(other.output, ["INFO:whoop_mcp:token=[redacted]"])


class HostedLogTests(HostedTestCase):
    def setUp(self):
        super().setUp()
        self.client_secret = secrets.token_hex(32)
        self.fake = RealLookingWhoop(CLIENT_ID, self.client_secret)
        self.err = logs_on(self, "debug")

    def test_sign_in_steps_and_tool_calls_are_logged_without_secrets(self):
        self.fake.expires_in = 30  # each request refreshes, so rotating tokens pass through
        client = self.start()
        self.assertEqual(client.post("/auth", data={"secret": "not-the-secret"}).status_code, 403)
        state = self.begin_sign_in(client)
        client.get("/auth/callback", params={"error": "access_denied", "state": state})
        state = self.begin_sign_in(client)
        client.cookies.clear()  # the callback arrives in another browser
        client.get("/auth/callback", params={"code": self.fake.issue_code(), "state": state})
        state = self.begin_sign_in(client)
        with patch.object(hosted, "datetime", _LaterClock):
            client.get("/auth/callback", params={"code": self.fake.issue_code(), "state": state})
        refused_code = secrets.token_urlsafe(32)
        state = self.begin_sign_in(client)
        client.get("/auth/callback", params={"code": refused_code, "state": state})
        self.sign_in(client)
        session = self.mcp_session(client)
        self.assertFalse(session.call_tool("get_today").get("isError"))
        self.assertFalse(session.call_tool("get_trends", {"days": 7}).get("isError"))

        text = self.err.getvalue()
        sensitive = {
            self.client_secret: "the client secret",
            self.mcp_secret: "the connector secret",
            refused_code: "the refused code",
            **self.fake.labels,
        }
        for value, label in sensitive.items():
            self.assertNotIn(value, text, f"{label} is in the log")
        self.assertEqual(self.stdout.getvalue(), "")
        self.assertRegex(text, TOOL_LINE)
        for expected in (
            f"INFO hosted: the redirect URL to register with WHOOP is {REDIRECT_URI}",
            "INFO sign-in: wrong connector secret entered at /auth",
            "INFO sign-in: connector secret accepted, sending the browser to WHOOP",
            "INFO sign-in: callback refused: WHOOP sent no code (OAuth error 'access_denied')",
            "INFO sign-in: callback refused: state cookie missing or different",
            "INFO sign-in: callback refused: state unknown or expired",
            "INFO sign-in: WHOOP answered the code exchange with 400 in ",
            "INFO sign-in: code exchange failed: Token exchange failed: 400 invalid_grant",
            "INFO sign-in: WHOOP answered the code exchange with 200 in ",
            "INFO sign-in: connected, WHOOP tokens saved",
            "INFO tool get_today() ok in ",
            "INFO token refresh: started",
            "INFO token refresh: finished, new tokens saved",
            f"DEBUG paging {RECOVERY}: 2 records so far, last page",
        ):
            self.assertIn(expected, text)


class StdioLogTests(unittest.TestCase):
    def test_logs_go_to_stderr_and_stdout_carries_only_mcp_messages(self):
        client_secret = secrets.token_hex(32)

        async def run(errlog):
            with tempfile.TemporaryDirectory() as home:
                env = dict(
                    os.environ,
                    WHOOP_MCP_HOME=home,
                    PYTHONPATH=str(ROOT),
                    WHOOP_MCP_LOG="debug",
                    WHOOP_CLIENT_ID=CLIENT_ID,
                    WHOOP_CLIENT_SECRET=client_secret,
                )
                params = StdioServerParameters(command=sys.executable, args=["-m", "whoop_mcp"], env=env)
                async with stdio_client(params, errlog=errlog) as (read, write):
                    async with ClientSession(read, write) as session:
                        await session.initialize()
                        # No tokens yet, so the tool fails before any request leaves.
                        return await session.call_tool("get_recent_sleep", {"days": 3})

        with tempfile.TemporaryFile("w+", encoding="utf-8") as errlog:
            # The MCP client logs this error for any stdout line that isn't an MCP message.
            with self.assertNoLogs("mcp.client.stdio", logging.ERROR):
                result = asyncio.run(asyncio.wait_for(run(errlog), 60))
            errlog.seek(0)
            err = errlog.read()
        self.assertTrue(result.isError)
        self.assertIn("No refresh token", result.content[0].text)
        self.assertIn(
            "whoop-mcp INFO tool get_recent_sleep(days=3, limit=25, next_token=None) failed after ",
            err,
        )
        self.assertNotIn(client_secret, err)


if __name__ == "__main__":
    unittest.main()
