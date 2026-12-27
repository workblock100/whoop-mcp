---
description: Try the unofficial WHOOP MCP demo with built-in fictional sample data. No WHOOP account or sign-in required. Not affiliated with WHOOP, Inc.
---

# Demo mode

Try WHOOP MCP without a WHOOP account or a WHOOP developer app. `whoop-mcp demo` runs a stdio server. Its demo data client generates fictional samples in memory instead of requesting them from WHOOP; no WHOOP sign-in is needed. If you use `uvx`, it may download the package before the server starts. Your MCP client receives sample results; depending on the client, model and settings, those results may also reach a model provider. See [Privacy](privacy.md) for details.

This is an independent project, not affiliated with or endorsed by WHOOP, Inc.

## What you get

- About 120 days of made-up data that always ends today: daily cycles with day strain, morning recoveries (recovery score, HRV, resting heart rate, SpO2, skin temperature), nights of sleep with sleep stages and sleep need, a few naps, and workouts (running, cycling, weightlifting, yoga and walking), plus a profile and body measurements.
- Sample records modeled on WHOOP API v2 fields, including paginated collections.
- The same numbers for the same date, every time. The window moves with the calendar, so "the last 7 days" always has data.
- The demo server appends a separate sample-data text block to returned tool results, leaving structured content unchanged. A client or model using only structured content may not receive the notice. The profile name is "Demo User (sample data)".

The numbers are invented. They describe no real person and say nothing about anyone's health.

## Add it to your client

Each snippet runs `uvx`, which comes with [uv](https://docs.astral.sh/uv/). If you don't have it yet, [install uv](../README.md#install-uv-first) and open a new terminal. Run this once before your client starts the server. It may download the package and make the client's first start quicker:

```bash
uvx mcp-whoop --version
```

You should see `whoop-mcp 0.2.0`, or a newer version, on the last line.

Each snippet adds a server named `whoop-demo`, so it can sit next to a real `whoop` entry. For each client's menus, logs and troubleshooting, see the [client guides](clients/README.md). You can skip their "Before you start" steps: demo mode needs no WHOOP app and no `whoop-mcp auth`.

### Codex

One command:

```bash
codex mcp add whoop-demo -- uvx mcp-whoop demo
```

Or add this table to `~/.codex/config.toml`:

```toml
[mcp_servers.whoop-demo]
command = "uvx"
args = ["mcp-whoop", "demo"]
```

If Codex gives up while the first launch is still installing, add `startup_timeout_sec = 60` under `[mcp_servers.whoop-demo]`.

### Claude Code

```bash
claude mcp add --transport stdio whoop-demo -- uvx mcp-whoop demo
```

This adds it for the folder you run the command in, Claude Code's default `local` scope: add `--scope user` before `whoop-demo` to have it in every folder. Remove it later with `claude mcp remove whoop-demo`.

### Claude Desktop

Add this to `claude_desktop_config.json` (Settings > Developer > Edit Config). If the file already has an `mcpServers` object, add only the `whoop-demo` entry inside it. Then quit and reopen Claude Desktop.

```json
{
  "mcpServers": {
    "whoop-demo": {
      "command": "uvx",
      "args": ["mcp-whoop", "demo"]
    }
  }
}
```

### Cursor

Add this to `~/.cursor/mcp.json` (every project) or `.cursor/mcp.json` (one project). If the file already has an `mcpServers` object, add only the `whoop-demo` entry inside it.

```json
{
  "mcpServers": {
    "whoop-demo": {
      "type": "stdio",
      "command": "uvx",
      "args": ["mcp-whoop", "demo"]
    }
  }
}
```

## Things to ask

- "Give me a week-by-week table of my recovery, sleep and strain for the last two months."
- "How has my HRV moved over the last 30 days?"
- "On nights after my hardest days, do I sleep less and wake up with lower recovery?"
- "Did I take any naps this month?"

The answers describe Demo User, not you. More in the [example questions](example-questions.md).

## For contributors

From a clone, start the demo server with:

```bash
python -m whoop_mcp demo
```

Like `whoop-mcp`, it waits for an MCP client on stdin, so a terminal shows nothing but one line on stderr. Point an MCP client at that command to try a change against realistic data.

In tests, give the tools the demo client instead of a mocked HTTP transport:

```python
from datetime import datetime, timezone

from mcp.server.fastmcp import FastMCP

from whoop_mcp.demo import DemoWhoopClient
from whoop_mcp.tools import register_tools

mcp = FastMCP("whoop-test")
register_tools(mcp, DemoWhoopClient(now=datetime(2026, 3, 18, 15, 30, tzinfo=timezone.utc)))
```

`DemoWhoopClient` answers the same API paths and query parameters as WHOOP (`start`, `end`, `limit` up to 25, `nextToken`), so any tool that uses the client works with it. Passing `now` fixes the sample data's clock; without it, the data follows the real clock. The tools still count their "last N days" back from the real clock, so to get the same results on every run, also call them inside `with pinned_tool_clock(now):` from `whoop_mcp.demo`. [tests/test_demo.py](../tests/test_demo.py) and [tests/test_demo_clock.py](../tests/test_demo_clock.py) have examples. The `whoop-mcp demo` command fixes both clocks when `WHOOP_MCP_DEMO_NOW` is set to an ISO 8601 date-time, such as `2026-11-29T21:00:00Z`.

## Switch to your own data

Remove the `whoop-demo` entry from your client, then follow the [Quickstart](../README.md#quickstart-about-5-minutes) to create your WHOOP developer app, run `whoop-mcp auth` and add the real `whoop` server.
