# whoop-mcp (unofficial)

A read-only [Model Context Protocol](https://modelcontextprotocol.io/) (MCP) server for your own WHOOP data. Connect it to Codex, Claude, Cursor, VS Code or another MCP client, then ask about your recovery, HRV, sleep, strain and workouts. Answers come from your account through WHOOP's official [developer API](https://developer.whoop.com/api/).

**Unofficial.** This is an independent open-source project. It is not affiliated with, endorsed by or sponsored by WHOOP, Inc. WHOOP is a trademark of WHOOP, Inc.

## Who it's for

People who wear a WHOOP and want to ask an AI assistant about their own numbers, for example "How has my HRV moved over the last 30 days?" or "Do I sleep less after my hardest days?". Setup takes about five minutes: you create your own WHOOP developer app, sign in once from a terminal, and add the server to your MCP client. There is no shared service and no account to make with this project.

## How it runs

- **On your computer (default).** Your MCP client starts `whoop-mcp` over stdio when it needs it. This works with Codex, Claude Code, Claude Desktop, Cursor and VS Code.
- **Hosted, for claude.ai on the web and phone.** Deploy one Streamable HTTP server per WHOOP account. Clients can supply the connector key in a header or use a private URL, depending on the server setting.

It installs from PyPI as `mcp-whoop`, with [uv](https://docs.astral.sh/uv/):

```bash
uvx mcp-whoop
```

The PyPI project named `whoop-mcp` is a different project; install `mcp-whoop` for this server.

[Install](install.md) has the three setup steps and a guide for each client.

You can try [demo mode](demo.md) before connecting your own WHOOP data. It uses built-in sample data for a fictional person. It needs no WHOOP account and no WHOOP sign-in.

## Privacy

Your WHOOP records go from WHOOP's API to the `whoop-mcp` process you run, then to the MCP client you connected. The server's own code has no telemetry. Requests to WHOOP may pass through a proxy configured on the system running the server; see [Privacy](privacy.md). The server asks WHOOP only for read scopes (plus `offline`, to renew its sign-in), has no tool that changes anything, and stores no health data. On disk it keeps your OAuth tokens and may also save your developer app's Client ID and Secret, with owner-only permissions: mode 0600 on macOS and Linux, and on Windows an access list that lets only your account and SYSTEM open them. Once the data reaches your MCP client, that client's own data policy applies; the client may itself be a provider's service or send tool results to a model provider depending on the client, model and settings. The server returns your data; it does not diagnose anything or give medical advice.

## On this site

| Page | What's there |
|---|---|
| [Demo mode](demo.md) | Try the server on built-in sample data, with no WHOOP account |
| [Install](install.md) | Create a WHOOP developer app, sign in once, add the server to your client |
| [Client guides](clients/README.md) | Step-by-step setup for Codex, Claude Code, Claude Desktop, Cursor, VS Code and claude.ai |
| [Hosted mode with Docker](hosted-docker.md) | Run the published image behind HTTPS for claude.ai |
| [Hosted mode on Render](hosted-render.md) | Build from source with persistent storage and an API key |
| [Example questions](example-questions.md) | Questions to ask, grouped by theme, with the tool that usually answers each |
| [Prompt cookbook](cookbook.md) | 20 questions with their tool calls and returned fields, and what the WHOOP API can't answer |
| [Example output](example-output.md) | What `get_weekly_summary`, `get_trends` and `get_strain_vs_next_night` return, on made-up data |
| [Why the summary tools matter](why-summaries.md) | How much less a client reads with a summary tool than with the raw list tools, measured on invented data |
| [Troubleshooting](troubleshooting.md) | Each message whoop-mcp shows, with its cause and fix |
| [FAQ](faq.md) | Short answers to common questions |
| [How it compares](compare.md) | This project next to other WHOOP MCP servers on GitHub |
| [Architecture](architecture.md) | How the code fits together, for contributors |
| [Security](security.md) | How to report a vulnerability, and design notes |
| [Changelog](changelog.md) | What changed in each version |

The source code is on [GitHub](https://github.com/workblock100/whoop-mcp) under the [MIT License](https://github.com/workblock100/whoop-mcp/blob/main/LICENSE).
