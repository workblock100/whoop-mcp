# Examples

Copy-ready files for connecting WHOOP MCP to an MCP client, and a short Python script that talks to the server with the official MCP SDK. WHOOP MCP is an independent project, not affiliated with or endorsed by WHOOP, Inc.

Before you use any of them, do steps 1 and 2 of the [Quickstart](../README.md#quickstart-about-5-minutes): create your WHOOP developer app, then run `whoop-mcp auth` once. You also need [uv](https://docs.astral.sh/uv/), because every config starts the server with `uvx`.

## What each file is

| File | For | Where it goes |
|---|---|---|
| [`codex/config.toml`](codex/config.toml) | Codex CLI, IDE extension and ChatGPT desktop app | `~/.codex/config.toml`, or `.codex/config.toml` in a trusted project |
| [`claude-code/README.md`](claude-code/README.md) | Claude Code | A `claude mcp add` command to run in a terminal |
| [`claude-desktop/claude_desktop_config.json`](claude-desktop/claude_desktop_config.json) | Claude Desktop | macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`<br>Windows: `%APPDATA%\Claude\claude_desktop_config.json`<br>Linux: `~/.config/Claude/claude_desktop_config.json` |
| [`cursor/mcp.json`](cursor/mcp.json) | Cursor | `~/.cursor/mcp.json` for every project, or `.cursor/mcp.json` for one |
| [`vscode/mcp-config.json`](vscode/mcp-config.json) | VS Code with the Copilot harness (current format) | `~/.copilot/mcp-config.json`, or `$COPILOT_HOME/mcp-config.json` |
| [`vscode/mcp.json`](vscode/mcp.json) | VS Code's editor-managed config, for the older Local harness | `.vscode/mcp.json`, or your profile `mcp.json` |
| [`python_client.py`](python_client.py) | Your own Python code | Run it, or copy the parts you need |

Every config starts the same command:

```bash
uvx mcp-whoop
```

## Using a config file

1. If the target file does not exist yet, copy the example as it is.
2. If it already lists other servers, copy only the `whoop` entry into the existing `mcpServers` object (`servers` in `vscode/mcp.json`). For Codex, add the `[mcp_servers.whoop]` table anywhere in the file.
3. Restart the client. Quit Claude Desktop completely; closing the window is not enough.

Notes per client:

<<<<<<< HEAD
- **Codex.** The first start downloads the package, and Codex waits 10 seconds by default. If it times out, uncomment `startup_timeout_sec = 30` in the example.
=======
- **Codex.** The first start downloads the package, and Codex waits 30 seconds by default. If it times out, uncomment `startup_timeout_sec = 60` in the example.
>>>>>>> origin/main
- **Claude Desktop.** **Settings > Developer > Edit Config** opens the file, and creates it if needed. There is also a [one-click extension](../docs/clients/claude-desktop.md#one-click-install).
- **Cursor and VS Code.** Their docs ask for `"type": "stdio"`, which is why those files have it and the Claude Desktop one does not.
- **VS Code.** It has two formats. `mcp-config.json` uses `mcpServers` and is the one VS Code's docs recommend for new setups. `"tools": ["*"]` turns on all of the server's tools, all of which are read-only. `mcp.json` uses `servers` and belongs to the Local harness, which the docs call deprecated. Use it only if you already keep servers there.
- **If `uvx` is not found**, replace `"uvx"` with its full path from `which uvx` (macOS, Linux) or `where uvx` (Windows).

Step-by-step guides, with the official doc each one follows: [docs/clients/](../docs/clients/).

## Python client

[`python_client.py`](python_client.py) starts the server over stdio the way an MCP client does, lists its tools, calls `get_weekly_summary` and prints a table. It uses `ClientSession` and `stdio_client` from the official [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk) (the `mcp` package).

```bash
uv run examples/python_client.py             # the last 4 weeks of your data
uv run examples/python_client.py --weeks 8   # 1 to 26 weeks
uv run examples/python_client.py --demo      # synthetic data, no WHOOP account needed
```

`uv run` reads the dependency block at the top of the script and installs `mcp` for that run. Without uv, run `pip install "mcp>=1.30,<2"`, then `python examples/python_client.py`.

`--demo` starts `whoop-mcp demo`, which serves synthetic data. It needs a version of whoop-mcp that has demo mode; an older one exits with a usage error.

To start a different server command, put it after `--`. For example, from a clone of this repo with the requirements installed:

```bash
python examples/python_client.py -- python -m whoop_mcp
```

Output looks like this (synthetic numbers):

```text
14 tools: get_body_measurements, get_cycle, get_profile, ...

Week of     Days  Recovery %  HRV ms  RHR bpm  Asleep h  Sleep perf %  Avg strain  Workouts
----------  ----  ----------  ------  -------  --------  ------------  ----------  --------
2026-11-16     7        61.4    58.2     52.1       7.1          84.0        11.3         4
2026-11-23     7        66.0    61.5     51.4       7.4          88.0        10.8         3
2026-11-30     7        58.9    55.7     52.8       6.9          81.0        12.1         5
2026-12-07     1           -       -        -       6.5          77.0         4.2         0
```

A dash means no scored data that week. The newest row can be a week in progress. If the tool fails, for example because `whoop-mcp auth` has not been run, the script prints the server's message and exits with status 1. It prints your data to the terminal and sends it nowhere else.

## Checks

The [Examples workflow](../.github/workflows/examples.yml) runs on every pull request and push to main. It checks that every JSON and TOML file here parses, that every config starts the server with the same command, and that the Python client compiles and runs against a server with no WHOOP sign-in. It makes no calls to WHOOP.
