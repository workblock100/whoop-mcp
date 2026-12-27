# Privacy

What whoop-mcp reads, where that data goes in each mode, and what it keeps on disk. For how the server is protected, see [Security](security.md).

whoop-mcp is an independent project, not affiliated with or endorsed by WHOOP, Inc. It returns your data; it doesn't diagnose or give medical advice.

## In short

- It reads your WHOOP data through WHOOP's official API, only when a tool runs or you run `whoop-mcp doctor`.
- It hands the result to your MCP client. That client **may itself be a provider's service or send tool results to a model provider**, depending on the client, model and settings. Check your client's and model provider's policies.
- It writes no health data to disk, only sign-in files.
- The server's own code has no telemetry or analytics. If the system running the server configures a proxy, requests to WHOOP may pass through it.
- `whoop-mcp logout --all` deletes what it stored.

## What it reads

Your profile (name, email, user ID), body measurements (height, weight, max heart rate), cycles (day strain), sleep, recovery and workouts, through GET requests to `https://api.prod.whoop.com` ([`whoop_mcp/tools.py`](../whoop_mcp/tools.py)). Outside demo mode, signing in, a tool call or `whoop-mcp doctor` can contact WHOOP. A tool call or `doctor` can trigger retries or an access-token refresh. The `doctor` API check requests body measurements to test the connection and reports whether the call worked, not the returned values ([`whoop_mcp/cli.py`](../whoop_mcp/cli.py)).

## Where your data goes

| Mode | Data comes from | Then goes to |
|---|---|---|
| Local | WHOOP's API, read by whoop-mcp on your computer | Your MCP client; it may send results to a model provider |
| [Demo](demo.md) | Made-up data built in memory; no WHOOP account, file or network request is needed to obtain the sample data ([`whoop_mcp/demo.py`](../whoop_mcp/demo.py)) | Your MCP client; it may send sample results to a model provider (see below) |
| Hosted | WHOOP's API, read by your own server | The MCP client calling your server (for claude.ai custom connectors, Anthropic's service); see below |

Server HTTP client: whoop-mcp's WHOOP API client builds every URL from WHOOP's API address ([`whoop_mcp/client.py`](../whoop_mcp/client.py)). HTTPX uses environment variables by default, so a configured proxy may carry these requests. See the [HTTPX environment variable documentation](https://www.python-httpx.org/environment_variables/).

**Your client and model.** Codex, Claude, Cursor and other clients may send tool results to the model they use to answer. For claude.ai custom connectors, the connected client is Anthropic's service, so results returned to it reach Anthropic. Depending on the client, model and settings, a model may run locally or at a provider that handles the results under its own terms and your account settings. Check your client's and model provider's policies. `get_profile` returns your name and email; if you'd rather not share them, turn that tool off where your client allows it.

## What is stored on disk

| File | Holds | Where |
|---|---|---|
| `credentials.json` | Your WHOOP app's Client ID and Client Secret, saved by `whoop-mcp auth` (also when given as `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET`). Local mode only | Config folder |
| `tokens.json` | Access token and its expiry time, refresh token, granted scopes | Config folder, or `TOKEN_STORE_PATH` if set. Hosted: `TOKEN_STORE_PATH`, default `./tokens.json` ([`whoop_mcp/hosted.py`](../whoop_mcp/hosted.py)) |
| `tokens.json.lock` | Nothing. Refreshes lock it so two server copies don't refresh at once | Beside the token file |

The config folder is `~/.config/whoop-mcp` (or `$XDG_CONFIG_HOME/whoop-mcp`) on macOS and Linux, `%APPDATA%\whoop-mcp` on Windows, or `WHOOP_MCP_HOME` if set; `whoop-mcp doctor` prints it ([`whoop_mcp/config.py`](../whoop_mcp/config.py)). A relative value in any of these variables is ignored and named on stderr, so your tokens don't end up in whatever folder your MCP client starts whoop-mcp in.

**Permissions.** On macOS and Linux the files are mode 0600 (only your account can read them) and the config folder 0700; an existing folder named by `TOKEN_STORE_PATH` keeps its own permissions ([`whoop_mcp/config.py`](../whoop_mcp/config.py) `write_private_json`; [`whoop_mcp/client.py`](../whoop_mcp/client.py) for the lock file). On Windows each file gets an access list for your account and SYSTEM where the file system supports one. The tests check that list on Windows runners in CI, reading it with .NET rather than the code under test ([`tests/test_config_safety.py`](../tests/test_config_safety.py), [`tests/private_files.py`](../tests/private_files.py)).

**Files that arrive open to others.** A `tokens.json` or `credentials.json` that you copied in, restored from a backup or unzipped can be readable by other users. On macOS and Linux, local mode sets such a file back to 0600 when it loads it and says so on stderr, or prints a warning if the file isn't yours. On Windows it doesn't check the access list of a file it didn't write. `whoop-mcp doctor` reports both files ([Security](security.md#sign-in-files-and-the-config-folder)).

**Hosted mode** reads the Client ID, Client Secret and `MCP_SECRET` from the environment (or your `.env` file) and never writes them to disk. The OAuth sign-in state lives in memory and in a 10-minute cookie in your browser. Whoever runs the server or its volume can read the token file.

<a id="never-stored-or-sent"></a>

## Storage, logs and telemetry

- **No WHOOP records.** Results go straight to your client; there is no cache ([`whoop_mcp/client.py`](../whoop_mcp/client.py) `TokenStore` saves token fields only).
- **The server's own code has no telemetry, analytics, crash reports or update checks.**
- **No logs of your data.** whoop-mcp writes short status and error messages to stderr, never tool results. Its diagnostic logs are off unless you set `WHOOP_MCP_LOG`, and even then hold tool arguments and request paths, not results ([Security](security.md#what-the-debug-logs-never-contain)). The sign-in listener logs nothing, and hosted mode turns off the per-request log, whose paths contain your connector secret ([`whoop_mcp/local_auth.py`](../whoop_mcp/local_auth.py), [`whoop_mcp/hosted.py`](../whoop_mcp/hosted.py)).

Your MCP client may keep its own logs and chat history, including tool results, under its own settings.

## Delete everything

```bash
uvx mcp-whoop logout --all
```

This deletes `tokens.json`, `credentials.json` and the lock file; without `--all` it keeps `credentials.json` ([`whoop_mcp/cli.py`](../whoop_mcp/cli.py) `cmd_logout`). It doesn't revoke access at WHOOP or remove the empty config folder. The [FAQ's removal steps](faq.md#how-do-i-remove-it) cover the WHOOP side, your client and hosted deployments. Tool results already sent to a model provider are under that provider's control.

## What the scopes allow

whoop-mcp requests only these scopes ([`whoop_mcp/client.py`](../whoop_mcp/client.py) `DEFAULT_SCOPES`):

- `read:profile`, `read:body_measurement`, `read:cycles`, `read:sleep`, `read:recovery`, `read:workout`: reading the data under [What it reads](#what-it-reads).
- `offline`: a refresh token, so access renews without signing in again.

No write scope, and no tool that creates, changes or deletes anything in your WHOOP account; every tool is marked read-only ([`whoop_mcp/tools.py`](../whoop_mcp/tools.py) `READ_ONLY`). In hosted mode, anyone with the connector key can read the linked account's data. The default mode includes that key in the URL. [Bearer mode](clients/claude-ai.md) sends it in a private header.
