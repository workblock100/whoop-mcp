# FAQ

Short answers to common questions. For error messages and setup problems, see [Troubleshooting](troubleshooting.md).

## What is WHOOP MCP?

A read-only [Model Context Protocol](https://modelcontextprotocol.io/) server for your own WHOOP data. It lets an MCP client such as Codex, Claude or Cursor answer questions about your recovery, HRV, sleep, strain and workouts, including trends over up to 90 days. It reads your data through WHOOP's official [v2 developer API](https://developer.whoop.com/api/).

It runs on your own computer. Your MCP client starts it when needed, so there's no server to keep running. The [README](../README.md#tools) lists the tools, and [example questions](example-questions.md) shows what you can ask.

## Who is it for?

WHOOP members who use an MCP client and want to ask it about their own data. Setup takes about five minutes in a terminal: install uv, create a WHOOP developer app, run one sign-in command, then add one entry to your client. See the [Quickstart](../README.md#quickstart-about-5-minutes).

Each setup connects one WHOOP account: yours.

## Does it cost anything?

The project is free and open source under the [MIT license](../LICENSE).

You need your own WHOOP membership for there to be any data. That membership, and any plan your MCP client needs, are between you and those companies. Your use of the WHOOP API through your own developer app is subject to [WHOOP's API terms](https://developer.whoop.com/api-terms-of-use/).

Local mode runs on your computer at no extra cost. Hosted mode, which only claude.ai web and mobile need, runs on a server you provide, and your host may charge for it. The README's Fly.io example links to [Fly.io pricing](https://fly.io/pricing/).

## Do I need Python?

Not with uv, the install the [Quickstart](../README.md#install-uv-first) uses: uv downloads a Python when your computer has none it can use. With pipx instead, you need Python 3.11 or newer.

## Do I need my own WHOOP developer app?

Yes. Every user registers their own app in the [WHOOP Developer Dashboard](https://developer-dashboard.whoop.com), signing in with their WHOOP account, so no WHOOP credentials live in this project. New apps start on WHOOP's Sandbox tier, which allows up to 10 WHOOP members and needs no approval request ([WHOOP's App Approval page](https://developer.whoop.com/docs/developing/app-approval/)). A personal app only has you.

The steps are in the [Quickstart](../README.md#1-create-your-whoop-developer-app), with extra detail in [Troubleshooting](troubleshooting.md#setting-up-the-whoop-developer-app).

## Why does it need my app's Client Secret?

WHOOP's sign-in (OAuth 2.0) needs the Client ID and Secret to issue and refresh tokens. They stay on your computer, in your config folder, and are only ever sent to WHOOP.

## Which clients work?

These have setup guides:

| Client | Runs the server | Guide |
|---|---|---|
| Codex CLI and IDE extension | On your computer | [codex.md](clients/codex.md) |
| Claude Code | On your computer | [claude-code.md](clients/claude-code.md) |
| Claude Desktop | On your computer | [claude-desktop.md](clients/claude-desktop.md) |
| Cursor | On your computer | [cursor.md](clients/cursor.md) |
| VS Code (Copilot chat) | On your computer | [vscode.md](clients/vscode.md) |
| claude.ai web and mobile | Hosted mode only | [claude-ai.md](clients/claude-ai.md) |

Other MCP clients that can start a local server over stdio should work with the same command, but they aren't documented here.

## Does it work with ChatGPT's app?

ChatGPT isn't one of the clients the README covers, so it isn't documented or tested here. The OpenAI client this project supports is Codex (CLI and IDE extension): see the [Codex guide](clients/codex.md).

## Can it write to WHOOP?

No. It asks WHOOP only for read scopes, plus `offline` so it can refresh its own sign-in, and it has no tool that creates, changes or deletes anything in your WHOOP account. Every tool is marked read-only for clients that show tool annotations.

## Where does my data go, and what is stored?

In local mode, your data goes from WHOOP's API to whoop-mcp on your computer, then to the MCP client you connected. The client may itself be a provider's service or send results to a model provider, depending on the client, model and settings. Check your client's and model provider's policies, including how chats may be stored or used for model training.

whoop-mcp stores two small files in your config folder, and no health data:

| File | What's in it |
|---|---|
| `tokens.json` | Your WHOOP OAuth tokens: the access token, the refresh token, when the access token expires, and the scopes WHOOP granted |
| `credentials.json` | Your developer app's Client ID and Client Secret, if `whoop-mcp auth` saved them |

The config folder is `~/.config/whoop-mcp` on macOS and Linux (or `$XDG_CONFIG_HOME/whoop-mcp`), `%APPDATA%\whoop-mcp` on Windows, or whatever `WHOOP_MCP_HOME` points to. `uvx mcp-whoop doctor` prints it (`whoop-mcp doctor` if you installed with pipx). The files are written readable only by you: mode 0600 on macOS and Linux, and on Windows an access list that lets only your account and SYSTEM open them.

WHOOP records are fetched for each request and returned to your client. They aren't cached or written to disk. The server's own code has no telemetry. WHOOP requests may pass through a proxy configured by the system running the server. See [Privacy](privacy.md) for details.

In hosted mode, the tokens live in the file at `TOKEN_STORE_PATH` on your server, the Client ID and Secret come from that server's environment, and `MCP_SECRET` is the password. The [connector guide](clients/claude-ai.md) explains the two ways to send it.

More in the README's [Privacy and security](../README.md#privacy-and-security) section.

## Is it affiliated with WHOOP?

No. This is an independent project, not affiliated with or endorsed by WHOOP, Inc. WHOOP is a trademark of WHOOP, Inc.

## Is it medical advice?

No. It returns your data. It doesn't diagnose or advise.

## How do I remove it?

1. **Delete what it stored:** `whoop-mcp logout --all` deletes your tokens and saved credentials. `whoop-mcp logout` alone deletes only the tokens. With uvx, run `uvx mcp-whoop logout --all`. You can then delete the empty config folder.
2. **Remove it from your client:** delete the `whoop` entry from the client's config, or follow the removal steps in its [guide](clients/README.md). For example, `claude mcp remove whoop` in Claude Code. The Claude Desktop extension is listed under **Settings > Extensions**.
3. **Delete the WHOOP app:** in the [WHOOP Developer Dashboard](https://developer-dashboard.whoop.com), open your app and click the red trash can. WHOOP warns that this can't be undone, so skip it if you might use the app again.
4. **Optional cleanup:** if you installed with pipx, run `pipx uninstall mcp-whoop`. uvx keeps a cache, which `uv cache clean` empties (it clears uv's whole cache, which uv refills as needed).
5. **Hosted mode:** delete the deployment and its volume, which holds the tokens (on Fly.io, `fly apps destroy <your-app-name>`), and remove the connector in claude.ai.

## How do I report a security issue?

Privately, through GitHub's private vulnerability reporting, as described in [SECURITY.md](../SECURITY.md). Please don't open a public issue. Leave out real WHOOP tokens, connector URLs and health records.

## Where can I get help?

Check [Troubleshooting](troubleshooting.md) first. If you're still stuck, open a [setup question](https://github.com/workblock100/whoop-mcp/issues/new/choose) and include the output of `uvx mcp-whoop doctor` (`whoop-mcp doctor` with pipx), which prints no secrets.
