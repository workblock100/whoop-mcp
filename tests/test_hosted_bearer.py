"""Bearer-mode MCP requests with a fake WHOOP backend.

HostedTestCase checks all responses and logs for leaked test secrets after each test.
"""
from test_hosted_e2e import RECOVERY_RECORD, HostedTestCase, McpSession


class HostedBearerTests(HostedTestCase):
    def setUp(self):
        super().setUp()
        self.client = self.start(auth_mode="bearer")
        self.bearer = f"Bearer {self.mcp_secret}"

    def assert_challenge(self, reply):
        self.assertEqual(reply.status_code, 401)
        self.assertEqual(reply.headers["www-authenticate"].split()[0], "Bearer")
        self.assertNotIn("mcp-session-id", reply.headers)

    def test_mcp_session_requires_the_connector_secret_on_every_request(self):
        stored = self.sign_in(self.client)
        session = McpSession(self.client, "/mcp")
        session.headers["Authorization"] = self.bearer
        session.initialize()
        tools = session.result("tools/list")["tools"]
        self.assertIn("get_today", {tool["name"] for tool in tools})

        # The session ID alone can neither read data nor end the session.
        del session.headers["Authorization"]
        reply = session.post({
            "jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "get_today"},
        })
        self.assert_challenge(reply)
        self.assert_challenge(self.client.delete("/mcp", headers=session.headers))
        self.assertEqual(self.fake.api_requests, [])

        # WHOOP receives its own OAuth token, never the connector secret.
        session.headers["Authorization"] = self.bearer
        result = session.call_tool("get_today")
        self.assertEqual(result["structuredContent"]["latest_recovery"], RECOVERY_RECORD)
        self.assertEqual(set(self.fake.api_tokens()), {stored["access_token"]})
        self.assertEqual(self.client.delete("/mcp", headers=session.headers).status_code, 200)

    def test_missing_wrong_and_duplicate_headers_get_a_challenge(self):
        wrong = f"Bearer {self.client_secret}"
        for case, values in {
            "missing": [],
            "wrong": [wrong],
            "wrong scheme": [f"Basic {self.mcp_secret}"],
            "duplicate": [self.bearer, self.bearer],
            "conflicting": [self.bearer, wrong],
        }.items():
            for method in ("POST", "GET", "DELETE"):
                with self.subTest(case=case, method=method):
                    headers = [("Authorization", value) for value in values]
                    self.assert_challenge(self.client.request(method, "/mcp", headers=headers))
        self.assertEqual((self.fake.token_requests, self.fake.api_requests), ([], []))

    def test_legacy_path_is_disabled_and_origin_checks_still_apply(self):
        headers = {"Authorization": self.bearer}
        self.assertEqual(self.client.post(self.endpoint).status_code, 404)
        self.assertEqual(self.client.post(self.endpoint, headers=headers).status_code, 404)
        headers["Origin"] = "https://untrusted.example"
        self.assertEqual(self.client.post("/mcp", headers=headers).status_code, 403)
