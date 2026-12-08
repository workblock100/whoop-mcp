# whoop-mcp (unofficial)

A read-only [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) server for your own WHOOP data. Connect it to Codex, Claude, Cursor, VS Code or another MCP client, then ask about your recovery, HRV, sleep, strain and workouts. Answers come from your account through WHOOP's official [developer API](https://developer.whoop.com/api/).

**Unofficial.** This is an independent open-source project. It is not affiliated with, endorsed by or sponsored by WHOOP, Inc. WHOOP is a trademark of WHOOP, Inc.

## Who it's for

People who wear a WHOOP and want to ask an AI assistant about their own numbers, for example "How has my HRV moved over the last 30 days?" or "Do I sleep less after my hardest days?". Setup takes about five minutes: you create your own WHOOP developer app, sign in once from a terminal, and add the server to your MCP client. There is no shared service and no account to make with this project.

## How it runs

- **On your computer (default).** Your MCP client starts `whoop-mcp` over stdio when it needs it. This works with Codex, Claude Code, Claude Desktop, Cursor and VS Code.
- **Hosted, for claude.ai on the web and phone.** Those apps can't start local programs, so you deploy one Streamable HTTP server for one WHOOP account behind a secret URL.

Today it installs from GitHub with [uv](https://docs.astral.sh/uv/):

```bash
uvx --from git+https://github.com/workblock100/whoop-mcp whoop-mcp
```

[Install](install.md) has the three setup steps and a guide for each client.

## Privacy

Your WHOOP records go from WHOOP's API to the `whoop-mcp` process you run, then to the MCP client you connected, and to no one else: there is no telemetry and no third-party call besides WHOOP. The server asks WHOOP only for read scopes (plus `offline`, to renew its sign-in), has no tool that changes anything, and stores no health data. On disk it keeps only your OAuth tokens and, if you let it, your developer app's Client ID and Secret, with owner-only permissions on macOS and Linux. Once the data reaches your MCP client, that client's own data policy applies. The server returns your data; it does not diagnose anything or give medical advice.

## On this site

| Page | What's there |
|---|---|
| [Install](install.md) | Create a WHOOP developer app, sign in once, add the server to your client |
| [Client guides](clients/README.md) | Step-by-step setup for Codex, Claude Code, Claude Desktop, Cursor, VS Code and claude.ai |
| [Example questions](example-questions.md) | Questions to ask, grouped by theme, with the tool that usually answers each |
| [Example output](example-output.md) | What `get_weekly_summary`, `get_trends` and `get_strain_vs_next_night` return, on made-up data |
| [How it compares](compare.md) | This project next to other WHOOP MCP servers on GitHub |
| [Security](security.md) | How to report a vulnerability, and design notes |
| [Changelog](changelog.md) | What changed in each version |

The source code is on [GitHub](https://github.com/workblock100/whoop-mcp) under the [MIT License](https://github.com/workblock100/whoop-mcp/blob/main/LICENSE).
