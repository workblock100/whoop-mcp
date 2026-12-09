"""Ids in the request path: the by-id tools and WhoopClient refuse anything that could change it.

WHOOP's v2 API takes sleep and workout ids as UUIDs and cycle ids as int64 numbers
(developer.whoop.com/api). get_sleep, get_workout, get_cycle and get_recovery_for_cycle refuse
anything else with an error that names the argument, before any request. WhoopClient.request is
the second line: it sends only paths made of plain /-separated segments. httpx.MockTransport
stands in for WHOOP; tokens are synthetic.
"""
import asyncio
import tempfile
import time
import unittest
from pathlib import Path

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError

from whoop_mcp.client import TokenStore, WhoopClient
from whoop_mcp.demo import build_demo_server
from whoop_mcp.tools import _check_cycle_id, _check_uuid, register_tools

SLEEP_PATH = "/developer/v2/activity/sleep"
WORKOUT_PATH = "/developer/v2/activity/workout"
CYCLE_PATH = "/developer/v2/cycle"
SAMPLE_UUID = "ecfc6a15-4661-442f-a9a4-f160dd7afae8"  # the example id in WHOOP's API reference

UUID_TOOLS = (("get_sleep", "sleep_id"), ("get_workout", "workout_id"))
CYCLE_TOOLS = ("get_cycle", "get_recovery_for_cycle")

# Strings that would change the URL if they went into the path, and others that aren't UUIDs.
BAD_UUIDS = (
    "../x",
    "../../user/profile/basic",
    f"{SAMPLE_UUID}/../../../user/profile/basic",
    "..%2f..%2fuser%2fprofile%2fbasic",
    "abc?y=1",
    f"{SAMPLE_UUID}?limit=25",
    f"{SAMPLE_UUID}#x",
    f"{SAMPLE_UUID}/",
    f"{SAMPLE_UUID}\n",
    f" {SAMPLE_UUID}",
    "",
    "12345",
    SAMPLE_UUID[:-1],
    SAMPLE_UUID + "0",
    SAMPLE_UUID.replace("-", ""),
    "{" + SAMPLE_UUID + "}",
    f"urn:uuid:{SAMPLE_UUID}",
    SAMPLE_UUID.replace("e", "g"),
)


class FakeWhoop:
    """Answers every GET with the path it got, and keeps each request."""

    def __init__(self):
        self.requests = []

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        return httpx.Response(200, json={"path": request.url.path})


def whoop_client(tmp, fake):
    store = TokenStore(Path(tmp) / "tokens.json")
    expires = int(time.time()) + 3600
    asyncio.run(store.update(access_token="synthetic", refresh_token="r", expires_at=expires))
    client = WhoopClient("id", "secret", store)
    client._http = httpx.AsyncClient(transport=httpx.MockTransport(fake))
    return client


class ToolTests(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.fake = FakeWhoop()
        self.mcp = FastMCP("whoop-test")
        register_tools(self.mcp, whoop_client(tmp, self.fake))

    def refused(self, name, args):
        """The tool's error message; fails the test if the call worked."""
        with self.assertRaises(ToolError) as caught:
            asyncio.run(self.mcp.call_tool(name, args))
        return str(caught.exception)

    def test_uuid_tools_refuse_anything_but_a_uuid_before_any_request(self):
        for name, argument in UUID_TOOLS:
            kind = argument.removesuffix("_id")
            for bad in BAD_UUIDS:
                with self.subTest(tool=name, id=bad):
                    message = self.refused(name, {argument: bad})
                    self.assertIn(f"{argument} must be a WHOOP {kind} UUID", message)
                    self.assertIn(f"got {repr(bad)[:40]}", message)
        self.assertEqual(self.fake.requests, [])

    def test_uuid_tools_refuse_other_types(self):
        for name, argument in UUID_TOOLS:
            for bad in (12345, None, [SAMPLE_UUID], {"id": SAMPLE_UUID}):
                with self.subTest(tool=name, id=bad):
                    self.refused(name, {argument: bad})
        self.assertEqual(self.fake.requests, [])

    def test_cycle_tools_refuse_ids_below_one_or_past_int64(self):
        for name in CYCLE_TOOLS:
            for bad in (0, -1, -93845, 2**63, "0", "-5"):
                with self.subTest(tool=name, id=bad):
                    message = self.refused(name, {"cycle_id": bad})
                    self.assertIn("cycle_id must be a WHOOP cycle id, a whole number from 1", message)
        self.assertEqual(self.fake.requests, [])

    def test_cycle_tools_refuse_text_and_other_types(self):
        bad_ids = ("../x", "1/../2", "93845?x=1", "93845#x", "93845/", "", "abc", 1.5, None, [1])
        for name in CYCLE_TOOLS:
            for bad in bad_ids:
                with self.subTest(tool=name, id=bad):
                    self.refused(name, {"cycle_id": bad})
        self.assertEqual(self.fake.requests, [])

    def test_a_long_id_is_cut_in_the_error(self):
        long_id = "../" * 10_000
        message = self.refused("get_sleep", {"sleep_id": long_id})
        self.assertIn(f"got {repr(long_id)[:40]}...", message)
        self.assertLess(len(message), 300)

    def test_valid_ids_reach_exactly_their_path(self):
        cases = (
            ("get_sleep", {"sleep_id": SAMPLE_UUID}, f"{SLEEP_PATH}/{SAMPLE_UUID}"),
            ("get_sleep", {"sleep_id": SAMPLE_UUID.upper()}, f"{SLEEP_PATH}/{SAMPLE_UUID}"),
            ("get_workout", {"workout_id": SAMPLE_UUID}, f"{WORKOUT_PATH}/{SAMPLE_UUID}"),
            ("get_cycle", {"cycle_id": 93845}, f"{CYCLE_PATH}/93845"),
            ("get_cycle", {"cycle_id": "93845"}, f"{CYCLE_PATH}/93845"),
            ("get_cycle", {"cycle_id": 2**63 - 1}, f"{CYCLE_PATH}/{2**63 - 1}"),
            ("get_recovery_for_cycle", {"cycle_id": 1}, f"{CYCLE_PATH}/1/recovery"),
        )
        for name, args, path in cases:
            with self.subTest(tool=name, args=args):
                asyncio.run(self.mcp.call_tool(name, args))
                sent = self.fake.requests[-1].url
                self.assertEqual((sent.host, sent.path, sent.query), ("api.prod.whoop.com", path, b""))
        self.assertEqual(len(self.fake.requests), len(cases))

    def test_the_checks_refuse_wrong_types_when_called_directly(self):
        # Over MCP, FastMCP's argument validation stops these first.
        for bad in (12345, None, SAMPLE_UUID.encode()):
            with self.subTest(id=bad), self.assertRaisesRegex(ValueError, "^sleep_id must be"):
                _check_uuid(bad, "sleep", "get_recent_sleep or get_today")
        for bad in (True, False, 93845.0, "93845", None):
            with self.subTest(id=bad), self.assertRaisesRegex(ValueError, "^cycle_id must be"):
                _check_cycle_id(bad)
        with self.assertRaisesRegex(ValueError, "got a number too long to show$"):
            _check_cycle_id(10**5000)  # past the 4300 digits Python turns into text


class ClientPathTests(unittest.TestCase):
    """WhoopClient.request, the second line: only plain /-separated segments go out."""

    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.fake = FakeWhoop()
        self.client = whoop_client(tmp, self.fake)

    def test_refuses_paths_that_could_change_the_url(self):
        paths = (
            f"{SLEEP_PATH}/../../user/profile/basic",
            f"{SLEEP_PATH}/./{SAMPLE_UUID}",
            f"{CYCLE_PATH}/1/..",
            f"{CYCLE_PATH}/1?limit=25",
            f"{CYCLE_PATH}/1#x",
            f"{CYCLE_PATH}/%2e%2e/%2e%2e/user/profile/basic",
            f"{CYCLE_PATH}//1",
            f"{CYCLE_PATH}/",
            f"{CYCLE_PATH}/1 2",
            f"{CYCLE_PATH}/1\n",
            f"{CYCLE_PATH}\\..\\..",
            f"{CYCLE_PATH}/é",
            "/",
            "",
            "developer/v2/cycle",
            "//attacker.example/collect",
            "@attacker.example/collect",
        )
        for path in paths:
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "WHOOP API paths"):
                asyncio.run(self.client.request(path))
        self.assertEqual(self.fake.requests, [])

    def test_sends_whoop_paths_unchanged(self):
        paths = (
            "/developer/v2/user/profile/basic",
            "/developer/v2/user/measurement/body",
            "/developer/v2/recovery",
            f"{CYCLE_PATH}/93845/recovery",
            f"{SLEEP_PATH}/{SAMPLE_UUID}",
        )
        for path in paths:
            with self.subTest(path=path):
                self.assertEqual(asyncio.run(self.client.request(path)), {"path": path})
                self.assertEqual(self.fake.requests[-1].url.host, "api.prod.whoop.com")


class DemoModeTests(unittest.TestCase):
    """Demo mode's ids pass the same checks, and bad ids get the same errors."""

    def setUp(self):
        self.server = build_demo_server()

    def structured(self, name, args):
        return asyncio.run(self.server.call_tool(name, args))[1]

    def test_demo_ids_work_and_bad_ids_are_refused(self):
        sleep_id = self.structured("get_recent_sleep", {})["records"][0]["id"]
        workout_id = self.structured("get_recent_workouts", {})["records"][0]["id"]
        cycle_id = self.structured("get_recent_cycles", {})["records"][1]["id"]

        self.assertEqual(self.structured("get_sleep", {"sleep_id": sleep_id.upper()})["id"], sleep_id)
        self.assertEqual(self.structured("get_workout", {"workout_id": workout_id})["id"], workout_id)
        self.assertEqual(self.structured("get_cycle", {"cycle_id": cycle_id})["id"], cycle_id)
        recovery = self.structured("get_recovery_for_cycle", {"cycle_id": cycle_id})
        self.assertEqual(recovery["cycle_id"], cycle_id)

        for name, args in (
            ("get_sleep", {"sleep_id": f"{sleep_id}/../../{sleep_id}"}),
            ("get_workout", {"workout_id": f"{workout_id}?x=1"}),
            ("get_cycle", {"cycle_id": 0}),
            ("get_recovery_for_cycle", {"cycle_id": -cycle_id}),
        ):
            argument = next(iter(args))
            with self.subTest(tool=name), self.assertRaisesRegex(ToolError, f"{argument} must be"):
                asyncio.run(self.server.call_tool(name, args))


if __name__ == "__main__":
    unittest.main()
