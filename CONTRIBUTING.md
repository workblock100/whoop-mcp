# Contributing

Thanks for helping. Bug reports, fixes and new read-only tools are all welcome.

Everyone taking part is expected to follow the [code of conduct](CODE_OF_CONDUCT.md).

## Before you open an issue

- Run `whoop-mcp doctor` and include its output (it prints no secrets).
- Include your MCP client (Codex, Claude Desktop, Claude Code, Cursor...), OS and Python version.
- Never paste connector URLs, OAuth tokens, client secrets or your health records. Use made-up numbers.

## Making a change

1. Fork, then create a branch.
2. Set up: `python3.12 -m venv .venv && source .venv/bin/activate && pip install -r requirements.txt`
3. Make the change. New tools go in `whoop_mcp/tools.py` and must stay read-only.
4. Add or update tests in `tests/` with synthetic data and a mocked WHOOP API (see
   `tests/test_tools_and_stdio.py`). Tests must not call the real API.
5. Run `python -m unittest discover -s tests -v`.
6. Add a line to `CHANGELOG.md` under "Unreleased", then open a pull request.

## Project layout

| Path | What lives there |
|---|---|
| `whoop_mcp/tools.py` | The MCP tools, shared by local and hosted mode |
| `whoop_mcp/client.py` | WHOOP API client, token rotation, pagination |
| `whoop_mcp/summary.py` | `get_trends` math (standard library only) |
| `whoop_mcp/cli.py` | The `whoop-mcp` command |
| `whoop_mcp/local_auth.py` | One-time localhost sign-in |
| `whoop_mcp/hosted.py` | Hosted HTTP mode for claude.ai web and mobile |
| `server.py` | Hosted-mode entry point used by Docker and Fly.io |
