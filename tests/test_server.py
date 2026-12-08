import json
import os
import tempfile
import unittest
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from unittest.mock import patch

import httpx
from starlette.testclient import TestClient

from private_files import assert_owner_only

RECOVERY_RECORD = {"cycle_id": 123, "score": {"recovery_score": 81, "hrv_rmssd_milli": 52}}


class ServerSmokeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = cls.enterClassContext(tempfile.TemporaryDirectory())
        cls.secret = "test-only-placeholder-secret"
        cls.token_path = Path(directory) / "tokens.json"
        settings = {
            "WHOOP_CLIENT_ID": "test-client",
            "WHOOP_CLIENT_SECRET": "test-client-secret",
            "WHOOP_REFRESH_TOKEN": "synthetic-refresh-token",
            "PUBLIC_URL": "https://whoop.example",
            "MCP_SECRET": cls.secret,
            "TOKEN_STORE_PATH": str(cls.token_path),
        }
        def whoop_response(request):
            if request.url.path == "/oauth/oauth2/token":
                return httpx.Response(200, json={
                    "access_token": "synthetic-access",
                    "refresh_token": "synthetic-rotated-refresh",
                    "expires_in": 3600,
                })
            if request.url.path == "/developer/v2/recovery":
                return httpx.Response(200, json={"records": [RECOVERY_RECORD]})
            raise AssertionError(f"Unexpected WHOOP API path: {request.url.path}")

        mock_client = httpx.AsyncClient(transport=httpx.MockTransport(whoop_response))
        with patch.dict(os.environ, settings), patch.object(httpx, "AsyncClient", return_value=mock_client):
            import server

        cls.client = cls.enterClassContext(
            TestClient(server.app, base_url=settings["PUBLIC_URL"], follow_redirects=False)
        )

    def test_public_pages(self):
        for path in ("/", "/auth", "/health"):
            with self.subTest(path=path):
                reply = self.client.get(path)
                self.assertEqual(reply.status_code, 200)
                self.assertNotIn(self.secret, reply.text)
        self.assertEqual(self.client.get("/health").json(), {"ok": True})

    def test_owner_can_authorize_once(self):
        self.assertEqual(self.client.post("/auth", data={"secret": "wrong"}).status_code, 403)
        reply = self.client.post("/auth", data={"secret": self.secret})
        self.assertEqual(reply.status_code, 303)
        destination = urlsplit(reply.headers["location"])
        self.assertEqual(destination.netloc, "api.prod.whoop.com")
        params = parse_qs(destination.query)
        self.assertEqual(params["redirect_uri"], ["https://whoop.example/auth/callback"])
        self.assertIn("offline", params["scope"][0].split())
        callback = {"code": "synthetic-code", "state": params["state"][0]}
        self.assertEqual(self.client.get("/auth/callback", params=callback).status_code, 200)
        self.assertEqual(self.client.get("/auth/callback", params=callback).status_code, 400)
        assert_owner_only(self, self.token_path)

    def test_connector_lists_tools_and_queries_mocked_recovery(self):
        self.assertEqual(self.client.get("/mcp").status_code, 404)
        endpoint = f"/{self.secret}/mcp"
        headers = {"Accept": "application/json, text/event-stream"}

        def send(method, request_id=None, params=None):
            message = {"jsonrpc": "2.0", "method": method}
            if request_id is not None:
                message["id"] = request_id
            if params is not None:
                message["params"] = params
            return self.client.post(endpoint, headers=headers, json=message)

        def result(reply):
            self.assertEqual(reply.status_code, 200, reply.text)
            if reply.headers["content-type"].startswith("application/json"):
                return reply.json()["result"]
            data = next(line[6:] for line in reply.text.splitlines() if line.startswith("data: "))
            return json.loads(data)["result"]

        reply = send("initialize", 1, {
            "protocolVersion": "2025-03-26",
            "capabilities": {},
            "clientInfo": {"name": "smoke-test", "version": "1"},
        })
        headers["Mcp-Protocol-Version"] = result(reply)["protocolVersion"]
        headers["Mcp-Session-Id"] = reply.headers["Mcp-Session-Id"]
        self.assertEqual(send("notifications/initialized").status_code, 202)

        names = {tool["name"] for tool in result(send("tools/list", 2))["tools"]}
        self.assertIn("get_recent_recovery", names)
        recovery = result(send("tools/call", 3, {
            "name": "get_recent_recovery",
            "arguments": {"days": 7, "limit": 3},
        }))
        self.assertFalse(recovery.get("isError", False), recovery)
        self.assertEqual(recovery["structuredContent"]["records"], [RECOVERY_RECORD])
