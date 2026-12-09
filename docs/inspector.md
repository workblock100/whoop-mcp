# Testing by hand with the MCP Inspector

The [MCP Inspector](https://github.com/modelcontextprotocol/inspector) is the MCP project's own tool for trying a server by hand. It connects to the server, lists its tools and calls them with the arguments you type, with no model in between. Use it to check a change before you open a pull request, or to see exactly what the server returns to your client.

This page covers the Inspector's web UI and its command-line mode (`--cli`), against three targets: demo mode, your own account over stdio, and a hosted server. The Inspector commands and screen names here were checked against the Inspector's documentation and source at version 2.18.0 (December 2026).

whoop-mcp is an independent project, not affiliated with or endorsed by WHOOP, Inc.

## Before you start

- **Node.js** 22.23.4 or a later 22.x, 24.22.1 or a later 24.x, or 26.12.1 or later. The Inspector needs one of these. npm only warns about an older Node, and the Inspector then fails later, so check `node -v` first.
- **The server:** [uv](https://docs.astral.sh/uv/) for the `uvx` commands below, or a clone set up as in [`CONTRIBUTING.md`](../CONTRIBUTING.md) for `python -m whoop_mcp`.
- **A warm uv cache.** The first start downloads and builds the package, which can outlast the Inspector's connection timeout. Run this once beforehand:

  ```bash
  uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp --version
  ```

Every Inspector command on this page has the same shape: the Inspector's own options, then `--`, then the server command exactly as an MCP client runs it. Everything after `--` goes to the server unchanged, so a server flag such as `--from` is never read as one of the Inspector's.

`npx @modelcontextprotocol/inspector` runs the current release, version 2, and asks to install it the first time. Version 1 is deprecated, and its flags and screens differ from the ones here.

## Start it against demo mode

[Demo mode](demo.md) answers from built-in sample data for a fictional person. It needs no WHOOP account and makes no network connections.

```bash
npx @modelcontextprotocol/inspector -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp demo
```

From a clone, activate the virtual environment and run this in the repository's top folder. The Inspector starts the server in the folder you launch it from, which is where `python -m whoop_mcp` finds the package:

```bash
npx @modelcontextprotocol/inspector -- python -m whoop_mcp demo
```

The Inspector prints `MCP Inspector Web is up and running at:` and an address on port 6274 with a token for this run, and opens it in your browser. Then:

1. On the **Servers** tab, the server's card is named after its command: `uvx` or `python`. Turn on the switch on the card to connect.
2. Open the **Tools** tab and select a tool to see its description and arguments. Every tool is marked **read-only** and **open-world**.

To get the same numbers on every run, fix the demo's clock. `-e` sets an environment variable for the server:

```bash
npx @modelcontextprotocol/inspector -e WHOOP_MCP_DEMO_NOW=2026-11-29T21:00:00Z -- \
  uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp demo
```

The [sample session](sample-session.md) uses that clock, so `get_weekly_summary` with `weeks` set to 2 returns the result recorded there.

## Start it against your own account

Sign in first with `whoop-mcp auth`, and check that `whoop-mcp doctor` passes (see the [Quickstart](../README.md#quickstart-about-5-minutes)). Then:

```bash
npx @modelcontextprotocol/inspector -- uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

From a clone: `npx @modelcontextprotocol/inspector -- python -m whoop_mcp`.

The Inspector gives the server only a few of your environment variables: `HOME`, `LOGNAME`, `PATH`, `SHELL`, `TERM` and `USER`, or a Windows set that includes `APPDATA`. The default config folder works with those. If you set `WHOOP_MCP_HOME` or `XDG_CONFIG_HOME`, pass the folder that `doctor` prints as `Config folder:`, as in [Doctor works in a terminal, but the client says WHOOP isn't connected](troubleshooting.md#doctor-works-in-a-terminal-but-the-client-says-whoop-isnt-connected):

```bash
npx @modelcontextprotocol/inspector -e WHOOP_MCP_HOME=/Users/you/.config/whoop-mcp -- \
  uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

Leave the Client ID and Secret in the config folder, where `auth` saved them, rather than passing them with `-e`. The Inspector treats a stdio server's environment values as secrets and can keep them in its own store: the OS keychain, or `~/.mcp-inspector/secrets.json` on a machine without one.

With real data:

- Results are your own health data. Keep them out of issues and screenshots, and reproduce a problem in demo mode instead.
- The Inspector runs its own copy of whoop-mcp. On Windows, two copies that refresh the WHOOP token at the same moment can collide (see [Refresh failed](troubleshooting.md#refresh-failed)), so close other clients that use WHOOP while you test.
- Every call counts toward WHOOP's rate limit. One 90-day `get_trends` call makes about 15 requests (see [WHOOP API 429](troubleshooting.md#whoop-api-429)).

## Connect to a hosted server

A [hosted server](../README.md#hosted-mode-claudeai-web-and-mobile) speaks Streamable HTTP at `https://YOUR-HOST/<MCP_SECRET>/mcp`. Anyone holding that URL can read the account's data. Read it into a shell variable rather than typing it into the command, where it would stay in your shell history (bash and zsh):

```bash
read -rs WHOOP_MCP_URL    # paste the connector URL, then press Enter
npx @modelcontextprotocol/inspector --server-url "$WHOOP_MCP_URL" --transport http
```

Connect on the **Servers** tab as above. The card is named after the host.

- A server given on the command line is held in memory only. A server added on the **Servers** tab of an Inspector started without one is saved to the Inspector's catalog file, `~/.mcp-inspector/mcp.json`.
- The Inspector shows the full URL, secret included, on the server's card and in its **Network** tab. Don't share your screen while it's open.
- A wrong secret or a missing `/mcp` gets a 404, so the connection fails. `curl -s https://YOUR-HOST/health` checks that the server is up: it returns `{"ok":true}`.

## Call each tool

In the web UI, pick a tool on the **Tools** tab, fill in the form the Inspector builds from the tool's input schema, and press **Execute Tool**. A field left empty takes the tool's default.

With `--cli`, each call is one command. `--method tools/list` lists the tools with their schemas, and `--method tools/call` calls one:

```bash
npx @modelcontextprotocol/inspector --cli --method tools/list -- \
  uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp demo

npx @modelcontextprotocol/inspector --cli --method tools/call \
  --tool-name get_trends --tool-arg days=30 -- \
  uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp demo
```

`--tool-arg` follows the tool's input schema: `days=30` is sent as the number 30, and a string argument such as `workout_id` is sent as typed. For a hosted server, put `--server-url "$WHOOP_MCP_URL" --transport http` in place of `--` and the server command.

| Tool | Sample arguments | Notes |
|---|---|---|
| `get_today` | none | A part that fails comes back as `current_cycle_error`, `latest_recovery_error` or `last_sleep_error` instead |
| `get_trends` | `days`: 30 | 1 to 90 |
| `get_weekly_summary` | `weeks`: 8 | 1 to 26 |
| `get_strain_vs_next_night` | `days`: 60 | 1 to 90. Too short a window returns a `message` instead of numbers |
| `get_sleep_debt` | `nights`: 14 | 1 to 90 |
| `get_baseline_check` | `baseline_days`: 30 | 7 to 90 |
| `get_sleep_timing` | `nights`: 14 | 5 to 90 |
| `get_sleep_stages` | `nights`: 14 | 1 to 90 |
| `get_workout_breakdown` | `days`: 30 | 1 to 90 |
| `get_recent_recovery`, `get_recent_sleep`, `get_recent_cycles` | `days`: 7, `limit`: 5 | `limit` is 1 to 25. For the next page, call again with the result's `next_token` |
| `get_recent_workouts` | `days`: 14, `limit`: 5 | As above |
| `get_cycle`, `get_recovery_for_cycle` | `cycle_id`: an `id` from `get_recent_cycles` | A number |
| `get_sleep` | `sleep_id`: an `id` from `get_recent_sleep` | A UUID |
| `get_workout` | `workout_id`: an `id` from `get_recent_workouts` | A UUID |
| `get_profile`, `get_body_measurements` | none | |

An id the account doesn't have gives a tool error, `WHOOP API 404 on <path>`; in demo mode it ends "no such record in the demo sample data". Under `--cli`, a tool error makes the command exit with status 5.

## Read `structuredContent` and `outputSchema`

Every tool lists an `outputSchema`, and every result carries `structuredContent` beside its text:

- `get_today` and the summary tools (`get_trends`, `get_weekly_summary`, `get_strain_vs_next_night`, `get_sleep_debt`, `get_baseline_check`, `get_sleep_timing`, `get_sleep_stages`, `get_workout_breakdown`) list a typed schema from [`whoop_mcp/schemas.py`](../whoop_mcp/schemas.py). Their `structuredContent` is the same object as the JSON in the first text block.
- The tools that pass WHOOP's records through as they come (`get_recent_*`, the four single-record tools, `get_profile` and `get_body_measurements`) list a generic schema: an object with `"additionalProperties": true` and no properties. Their `structuredContent` is WHOOP's JSON.
- In demo mode every successful result ends with one more text block, the sample-data notice. `structuredContent` is unchanged.

Where to see them:

- **Web UI.** The **Results** panel shows each text block, then a **Structured Output** section holding `structuredContent`. The tool's form doesn't show its `outputSchema`: open the **Protocol** tab and expand the `tools/list` entry to read every tool's schema in its **Response**.
- **CLI.** `tools/list` prints each tool's `inputSchema`, `outputSchema` and `annotations`, and `tools/call` prints the whole result, `content` and `structuredContent` included. With `--format json` the output is one `{"result": ...}` object, which `jq` can filter:

  ```bash
  npx @modelcontextprotocol/inspector --cli --format json \
    --method tools/call --tool-name get_weekly_summary --tool-arg weeks=2 -- \
    uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp demo \
    | jq '.result.structuredContent'
  ```

The Inspector checks each result's `structuredContent` against the tool's `outputSchema`, as a strict MCP client does, and reports a mismatch as an error in place of the result. That makes it a quick check by hand after a change to [`whoop_mcp/summary.py`](../whoop_mcp/summary.py) or [`whoop_mcp/schemas.py`](../whoop_mcp/schemas.py). The check that counts is [`tests/test_structured_output.py`](../tests/test_structured_output.py), which CI runs. Adding `--strict` to `--method tools/list` also prints, on stderr, the Inspector's report of schema constructs that some MCP clients refuse or handle unevenly, and exits with status 6 if any would be refused.

## Where the server's logs go

whoop-mcp keeps stdout for MCP messages, as the stdio transport requires, and writes everything else to stderr ([`whoop_mcp/cli.py`](../whoop_mcp/cli.py)). That includes the demo's startup line, "whoop-mcp: no WHOOP credentials found" when it finds no sign-in, and one line per request from the MCP SDK, such as `Processing request of type CallToolRequest`.

- **Web UI, stdio server:** the **Console** tab shows the server's stderr, including uv's own output from a first launch.
- **Web UI, hosted server:** there is no **Console** tab. The **Network** tab shows the HTTP requests and responses, and the server's own log stays on its host: `docker logs whoop-mcp` for the [Docker setup](hosted-docker.md), `fly logs` on Fly.io. Hosted mode turns off uvicorn's per-request access log, so request paths, which hold the secret, aren't logged.
- **The Logs tab** shows log messages that a server sends over MCP itself. whoop-mcp sends none, so there is nothing to see there.
- **CLI:** the server's stderr goes straight to your terminal, mixed with the Inspector's own messages. `--quiet` (`-q`) discards it. `2> server.log` saves it to a file, along with the Inspector's own messages.

When you change the code, write diagnostics to stderr, as `cli.py` does. Anything printed to stdout corrupts the MCP stream.

## If something goes wrong

- **"Transport type not specified and could not be determined from URL"**: the Inspector picks the transport from a URL ending in exactly `/mcp`. Pass `--transport http`, and check the URL has no trailing slash.
- **The connection times out on a first start:** warm uv's cache as in [Before you start](#before-you-start). By default the Inspector's CLI waits 15 seconds for a server given on the command line (`--connect-timeout` changes it), and the web UI 30 seconds.
- **Tools fail with "No refresh token":** the server didn't find your sign-in. The **Console** tab shows "whoop-mcp: no WHOOP credentials found" if it found no Client ID and Secret either. Pass the config folder with `-e`, as in [Start it against your own account](#start-it-against-your-own-account).

Every whoop-mcp message, with its cause and fix, is in [Troubleshooting](troubleshooting.md).

Sources: the Inspector's [README](https://github.com/modelcontextprotocol/inspector), [MCP server configuration](https://github.com/modelcontextprotocol/inspector/blob/main/docs/mcp-server-configuration.md), [v1 to v2 migration guide](https://github.com/modelcontextprotocol/inspector/blob/main/docs/v1-to-v2-migration.md) and [CLI README](https://github.com/modelcontextprotocol/inspector/blob/main/clients/cli/README.md), version 2.18.0 (checked Dec 2026).
