import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from private_files import assert_owner_only
from whoop_mcp import cli, config


class ConfigTests(unittest.TestCase):
    def setUp(self):
        self.home = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"WHOOP_MCP_HOME": self.home}, clear=False))
        for key in ("WHOOP_CLIENT_ID", "WHOOP_CLIENT_SECRET", "TOKEN_STORE_PATH"):
            self.enterContext(patch.dict(os.environ, {key: ""}))
            os.environ.pop(key)

    def test_paths_follow_home_override(self):
        self.assertEqual(config.token_path(), Path(self.home) / "tokens.json")
        self.assertEqual(config.credentials_path(), Path(self.home) / "credentials.json")

    def test_saved_credentials_are_private_and_load_back(self):
        self.assertIsNone(config.load_credentials())
        path = config.save_credentials("id-1", "secret-1")
        self.assertEqual(config.load_credentials(), ("id-1", "secret-1"))
        assert_owner_only(self, path)
        # Saving again replaces the file; the copy that takes its place must be private too.
        config.save_credentials("id-2", "secret-2")
        self.assertEqual(config.load_credentials(), ("id-2", "secret-2"))
        assert_owner_only(self, path)

    def test_environment_wins_over_saved_file(self):
        config.save_credentials("file-id", "file-secret")
        with patch.dict(os.environ, {"WHOOP_CLIENT_ID": "env-id", "WHOOP_CLIENT_SECRET": "env-secret"}):
            self.assertEqual(config.load_credentials(), ("env-id", "env-secret"))

    def test_unfilled_placeholders_fall_back_to_saved_file(self):
        config.save_credentials("file-id", "file-secret")
        unfilled = {
            "WHOOP_CLIENT_ID": "${user_config.whoop_client_id}",
            "WHOOP_CLIENT_SECRET": "${user_config.whoop_client_secret}",
        }
        with patch.dict(os.environ, unfilled):
            self.assertEqual(config.load_credentials(), ("file-id", "file-secret"))
        with patch.dict(os.environ, {"WHOOP_CLIENT_ID": "", "WHOOP_CLIENT_SECRET": " "}):
            self.assertEqual(config.load_credentials(), ("file-id", "file-secret"))

    def test_logout_removes_tokens_then_credentials(self):
        config.write_private_json(config.token_path(), {"refresh_token": "x"})
        config.save_credentials("a", "b")
        with redirect_stderr(io.StringIO()):
            cli.main(["logout"])
        self.assertFalse(config.token_path().exists())
        self.assertTrue(config.credentials_path().exists())
        with redirect_stderr(io.StringIO()):
            cli.main(["logout", "--all"])
        self.assertFalse(config.credentials_path().exists())

    def test_doctor_reports_missing_setup_without_network(self):
        err = io.StringIO()
        with redirect_stderr(err):
            self.assertEqual(cli.main(["doctor"]), 1)
        self.assertIn("missing", err.getvalue())

    def test_doctor_json_reports_missing_setup(self):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(cli.main(["doctor", "--json"]), 1)
        data = json.loads(out.getvalue())
        self.assertEqual(data["credentials"], "missing")
        self.assertEqual(data["tokens"], "missing")
        self.assertEqual(data["api"], "skipped")
        self.assertIsNone(data["api_error"])
        for key in ("version", "python", "platform", "config_dir"):
            self.assertTrue(data[key], key)
        self.assertEqual(err.getvalue(), "")

    def test_doctor_json_never_contains_the_saved_secrets(self):
        config.save_credentials("synthetic-client-id-4821", "synthetic-client-secret-9137")
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            self.assertEqual(cli.main(["doctor", "--json"]), 1)  # no tokens saved, so no API call
        data = json.loads(out.getvalue())
        self.assertEqual(data["credentials"], "found")
        self.assertEqual(data["api"], "skipped")
        for text in (out.getvalue(), err.getvalue()):
            self.assertNotIn("synthetic-client-id-4821", text)
            self.assertNotIn("synthetic-client-secret-9137", text)

    def test_doctor_without_the_flag_prints_nothing_on_stdout(self):
        out = io.StringIO()
        with redirect_stdout(out), redirect_stderr(io.StringIO()):
            cli.main(["doctor"])
        self.assertEqual(out.getvalue(), "")

    def test_config_prints_client_snippets(self):
        out = io.StringIO()
        with redirect_stdout(out):
            self.assertEqual(cli.main(["config"]), 0)
        text = out.getvalue()
        for needle in ("codex mcp add whoop", "[mcp_servers.whoop]", "claude mcp add whoop", "mcpServers"):
            self.assertIn(needle, text)
        self.assertIn("uvx mcp-whoop", text)
        self.assertNotIn("git+", text)

    def test_version(self):
        out = io.StringIO()
        with redirect_stdout(out), self.assertRaises(SystemExit):
            cli.main(["--version"])
        self.assertIn("whoop-mcp", out.getvalue())


if __name__ == "__main__":
    unittest.main()
