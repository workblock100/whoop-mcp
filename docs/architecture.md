# Architecture

How whoop-mcp is put together, for contributors. Read it before you change code or add a tool. Every file, function and setting named here exists on `main`. If this page and the code disagree, the code is right and this page needs a fix.

whoop-mcp is an independent project, not affiliated with or endorsed by WHOOP, Inc. It returns the user's own data and gives no medical advice.

## The short version

One set of read-only MCP tools, registered by `register_tools` in [`whoop_mcp/tools.py`](../whoop_mcp/tools.py), runs in two modes:

- **Local mode.** An MCP client (Codex, Claude Code, Claude Desktop, Cursor, VS Code) launches `whoop-mcp` and speaks MCP over stdio. The user signs in once with `whoop-mcp auth`.
- **Hosted mode.** [`whoop_mcp/hosted.py`](../whoop_mcp/hosted.py) serves the same tools over Streamable HTTP with a connector key, for clients that cannot launch programs (claude.ai web and mobile). The owner signs in once at `/auth`.

Both modes call WHOOP's v2 API through the same `WhoopClient`, with the user's own WHOOP developer app. Apart from the transport, they differ only in how the user signs in and where the tokens are kept.

## Modules

| File | Owns | Key names |
|---|---|---|
| [`whoop_mcp/tools.py`](../whoop_mcp/tools.py) | The MCP tools, shared by both modes. Turns tool arguments into WHOOP calls. | `register_tools`, `READ_ONLY`, `INSTRUCTIONS`, `window`, path constants `RECOVERY`, `SLEEP`, `WORKOUT`, `CYCLE` |
| [`whoop_mcp/client.py`](../whoop_mcp/client.py) | Everything that talks to WHOOP: authorize URL, code exchange, token refresh, authenticated GET, paging. Also the token file. | `WhoopClient` (`authorize_url`, `exchange_code`, `request`, `page`, `collect`, `collect_all`), `TokenStore`, `WhoopAuthError`, `MAX_PAGE_SIZE`, `MAX_CONCURRENT_REQUESTS`, `DEFAULT_SCOPES` |
| [`whoop_mcp/summary.py`](../whoop_mcp/summary.py) | Pure functions that turn raw records into the summary tools' output. No I/O. | `build_trends`, `build_strain_vs_next_night`, `build_weekly_summary` and the other `build_*` functions, `week_starts`, `stats` |
| [`whoop_mcp/schemas.py`](../whoop_mcp/schemas.py) | The pydantic models the summary tools and `get_today` return, from which FastMCP builds their `outputSchema`. | `TrendsOutput` and the other `*Output` models |
| [`whoop_mcp/config.py`](../whoop_mcp/config.py) | Local-mode file locations and credential lookup, plus the private-file writer both modes use. | `config_dir`, `token_path`, `credentials_path`, `redirect_uri`, `load_credentials`, `save_credentials`, `write_private_json` |
| [`whoop_mcp/local_auth.py`](../whoop_mcp/local_auth.py) | The short-lived localhost listener that catches WHOOP's redirect during `whoop-mcp auth`. | `wait_for_callback`, `CallbackError` |
| [`whoop_mcp/cli.py`](../whoop_mcp/cli.py) | The `whoop-mcp` command (also installed as `mcp-whoop`): `serve` (the default), `demo`, `auth`, `doctor`, `config`, `logout`, `hosted`. | `main`, `COMMANDS`, `cmd_serve`, `cmd_demo`, `cmd_auth`, `cmd_doctor`, `cmd_config`, `cmd_logout`, `cmd_hosted` |
| [`whoop_mcp/hosted.py`](../whoop_mcp/hosted.py) | Hosted mode: a Starlette app with the setup page, OAuth routes, `/health` and the MCP endpoint. | `build_app`, `app_from_env`, `run_hosted` |
| [`whoop_mcp/demo.py`](../whoop_mcp/demo.py) | Demo mode: the same tools on built-in sample data generated in memory by `DemoWhoopClient`. | `DemoWhoopClient`, `build_demo_server`, `run_demo` |
| [`whoop_mcp/prompts.py`](../whoop_mcp/prompts.py) | A weekly comparison that clients can request without reading account data. | `register_prompts`, `WEEKLY_CHECK_IN` |
| [`whoop_mcp/resources.py`](../whoop_mcp/resources.py) | The `whoop://glossary` resource, registered wherever the tools are. | `register_resources`, `GLOSSARY` |
| [`whoop_mcp/log.py`](../whoop_mcp/log.py) | Opt-in diagnostic logs on stderr (`WHOOP_MCP_LOG`), with secrets scrubbed. | `configure`, `trace_tool_calls`, `RedactSecrets`, `register_secret` |
| [`whoop_mcp/_sdk.py`](../whoop_mcp/_sdk.py) | The only module that imports the MCP SDK's server side: `FastMCP` on mcp 1.x, `MCPServer` on 2.x. Its `Server` keeps 1.x's tool error texts and compact `outputSchema`s on both majors. | `Server`, `server_kwargs`, `http_app`, `ToolError`, `MCP_MAJOR` |
| `whoop_mcp/__init__.py`, `whoop_mcp/__main__.py` | `__version__`. `python -m whoop_mcp` runs `cli.main`. | |
| [`server.py`](../server.py) | Hosted entry point that Docker and Fly.io run: `app = app_from_env()`. | |
| [`whoop_client.py`](../whoop_client.py) | Re-exports `whoop_mcp.client` for older hosted installs. | |
| [`mcpb/server.py`](../mcpb/server.py) | Claude Desktop extension entry point: runs `main(["serve"])` from the bundled source. | |
| [`manifest.json`](../manifest.json), [`server.json`](../server.json), [`.mcp.json`](../.mcp.json) | Claude Desktop extension manifest (with the tools list), MCP Registry entry, and the stdio config the install links use. | |

Imports point one way. `summary.py`, `config.py`, `local_auth.py` and `log.py` use the standard library only. `client.py` adds httpx and imports `log.py` and `write_private_json` from `config.py`. `schemas.py` adds pydantic. `_sdk.py` adds the `mcp` SDK's server side and imports `client.py`. `tools.py` adds httpx and `mcp.types` and imports `_sdk.py`, `client.py`, `log.py`, `schemas.py` and `summary.py`. `resources.py` and `prompts.py` import only `_sdk.py`. `hosted.py` adds Starlette and imports `_sdk.py`, `client.py`, `config.py`, `log.py`, `prompts.py`, `resources.py` and `tools.py`. It imports uvicorn and python-dotenv inside `run_hosted` and `app_from_env`. `demo.py` imports `_sdk.py`, `client.py`, `prompts.py`, `resources.py` and `tools.py`. `cli.py` imports `config.py` at the top and everything else inside the command that needs it.

## The request path

From an MCP client asking for 60 days of trends, through WHOOP and back:

```mermaid
sequenceDiagram
    participant C as MCP client
    participant F as FastMCP (mcp SDK)
    participant T as tools.py get_trends
    participant W as client.py WhoopClient
    participant S as TokenStore (tokens.json)
    participant A as WHOOP API
    participant Y as summary.py
    C->>F: tools/call get_trends with days=60
    F->>T: get_trends(days=60)
    Note over T: refuse days outside 1..90, window(days), cap = days*3+10
    T->>W: collect_all((recovery, sleep, cycle, workout), start, end, cap)
    par recovery, sleep, cycle and workout side by side, one collect each
        loop until next_token is empty or cap is reached
            W->>S: get() the cached access token
            opt token missing or expired (one refresh, shared by every collect waiting for it)
                W->>A: POST /oauth/oauth2/token (grant_type refresh_token)
                A-->>W: new access token and new refresh token
                W->>S: update() writes tokens.json at once
            end
            Note over W,A: at most MAX_CONCURRENT_REQUESTS (4) GETs in flight
            W->>A: GET path with start, end, limit=25, nextToken
            A-->>W: records and next_token
        end
    end
    W-->>T: four lists of records, in the order asked for
    T->>Y: build_trends(days, recovery, sleep, cycles, workouts)
    Y-->>T: summary dict
    T-->>F: TrendsOutput (schemas.py), validated from the dict
    F-->>C: tool result (structuredContent)
```

1. **Startup.** In local mode, `cmd_serve` gets the app credentials from `load_credentials()`, builds `Server("whoop", **server_kwargs(INSTRUCTIONS))` from `_sdk.py`, calls `register_tools(mcp, whoop)`, `register_prompts(mcp)` and `register_resources(mcp)`, and runs `mcp.run(transport="stdio")`. The client can list tools and fetch the weekly prompt and glossary without credentials. Calling a WHOOP tool without credentials gives a hint to run `whoop-mcp auth` (`StdioLaunchTests` checks this). In hosted mode, `build_app` does the same with `http_app(mcp, transport_security)` behind the configured authentication method. Demo mode calls `register_prompts(mcp, demo=True)` so the title and instructions identify the sample data.
2. **Dispatch.** FastMCP builds each tool's input schema from the function signature and uses the docstring as its description, then awaits the function. Every tool closes over the one `WhoopClient`.
3. **Three shapes of tool.**
   - *Single record:* `get_profile`, `get_body_measurements`, `get_recovery_for_cycle`, `get_workout`, `get_sleep` and `get_cycle` call `whoop.request(path)` and return WHOOP's JSON unchanged.
   - *One page:* `get_recent_recovery`, `get_recent_sleep`, `get_recent_workouts` and `get_recent_cycles` refuse a `days` below 1, turn `days` into a UTC window with `window(days)` and call `whoop.page(path, start, end, limit, next_token)`. `page` clamps `limit` to 1..25 (`MAX_PAGE_SIZE`; [WHOOP's API reference](https://developer.whoop.com/api/) caps `limit` at 25 on these collections) and sends the token as `nextToken`. The tool returns WHOOP's page as is, `records` plus `next_token`, and the model passes `next_token` back for older records. The server keeps no paging state. `get_today` is a variant: one page of 5 from cycle, recovery and sleep over the last 2 days, read at once so an expired token is refreshed once for all three, keeping the newest record of each. If one request raises `WhoopAuthError` or `httpx.HTTPError`, its `<key>_error` appears beside the successful results. Network failures expose only the exception type. Unexpected errors fail the call in the order above. Cancelling the call cancels all three reads.
   - *Summary:* `get_trends`, `get_strain_vs_next_night` and `get_weekly_summary` refuse an argument outside their range, read their three or four collections at once with `whoop.collect_all`, and pass the lists to a `build_*` function in `summary.py`. `get_sleep_debt`, `get_baseline_check`, `get_sleep_timing`, `get_workout_breakdown` and `get_sleep_stages` read one collection each with `whoop.collect`. `collect_all` runs one `collect` task per path and returns the lists in path order. It fails as reading them one after another would, with the error of the first path in that order whose `collect` fails; the paths after a failed one are cancelled at once, and no task is left running when it returns or raises. A cancelled tool call cancels every `collect`.
4. **HTTP and tokens.** `WhoopClient.request` sends a GET with `Authorization: Bearer` and a token from `_access_token`: the cached one while `expires_at` is in the future, otherwise a new one from `_refresh`. Each GET holds one of `MAX_CONCURRENT_REQUESTS` (4) slots, shared by every tool call on the client, so a burst stays small; a token refresh holds none. Reading collections side by side sends the same requests as one after another, only sooner, so it counts the same against WHOOP's limits of 100 requests a minute and 10,000 a day ([WHOOP's rate limiting docs](https://developer.whoop.com/docs/developing/rate-limiting/)). The first 401 invalidates the rejected token and retries once. A 429 releases the request slot and retries the same page after a numeric `Retry-After` delay capped at 30 seconds, or after 1, 2 and 4 seconds with up to 250 ms of jitter. A single GET or all pages of one `collect` share a limit of three rate-limit retries and 30 seconds of waiting. Parallel collections have independent limits. Exhaustion raises `WhoopAuthError` with a rate-limit message. Other HTTP errors, including a second 401, raise `WhoopAuthError` without another retry. Token POSTs never use this retry loop. `_refresh` runs one shared `_refresh_once` task that callers await through `asyncio.shield`, so calls that arrive together refresh once and a cancelled tool call can't lose the new token. `_refresh_once` holds `TokenStore.refresh_lock` (a lock on `tokens.json.lock`: `flock` on POSIX, `msvcrt.locking` on the file's first byte on Windows) and re-reads the store, so it uses another process's fresh token if there is one, and `_persist_tokens` saves the result with `expires_at` set 60 seconds early. WHOOP issues a new refresh token on each refresh and the next refresh must use it ([WHOOP's OAuth docs](https://developer.whoop.com/docs/developing/oauth/)), so every refresh is written to disk straight away.
5. **Paging.** `collect` calls `page` with `limit=25`, follows `next_token` until WHOOP returns an empty one ([WHOOP's pagination docs](https://developer.whoop.com/docs/developing/pagination/)), and stops once it holds `max_records`, returning at most that many.
6. **Back.** The `summary.py` functions return plain dicts, and each summary tool returns its dict validated into its model from `schemas.py` (`TrendsOutput` for `get_trends`). FastMCP sends the result back as JSON text and as `structuredContent`, which the tests read. An exception, usually `WhoopAuthError`, comes back as an error result whose text includes the exception message.

## Why the summary tools exist

A list tool returns at most 25 raw WHOOP records per call, each with its nested `score` object. To answer "how has my HRV moved over 60 days?" with list tools alone, a model would page through recovery 25 records at a time, keep every record in its context window, and do the arithmetic itself. The summary tools move both jobs into the server:

- **Paging happens server-side**, in `WhoopClient.collect`, capped at `days * 3 + 10` records per collection (`get_weekly_summary` applies the same formula to the days since its first Monday). One call covers up to 90 days, or 26 weeks.
- **The math is Python, with tests**, in `summary.py`, not the model's own arithmetic.
- **The output stays small**, however many records were read: fixed fields for `get_trends` (plus one count per sport) and `get_strain_vs_next_night`, and at most 26 weekly rows for `get_weekly_summary`. Each result carries a `how_to_read` string so the model can explain the fields.
- `INSTRUCTIONS` tells clients to prefer `get_trends` for patterns over weeks.

Keep that property when you add a summary tool: page on the server and return aggregates, not records.

## Sign-in, local mode

`whoop-mcp auth` runs `cmd_auth` in [`cli.py`](../whoop_mcp/cli.py):

```mermaid
sequenceDiagram
    actor U as User
    participant CLI as cli.py cmd_auth
    participant CFG as config.py
    participant B as Browser
    participant WO as WHOOP OAuth
    participant L as local_auth.py listener
    participant W as client.py WhoopClient
    U->>CLI: whoop-mcp auth
    CLI->>CFG: load_credentials()
    opt nothing saved, or --reset
        CLI->>U: ask for Client ID and Client Secret (secret hidden)
        CLI->>CFG: save_credentials() writes credentials.json
    end
    CLI->>CLI: state = secrets.token_urlsafe(16)
    CLI->>W: authorize_url(redirect, state)
    CLI->>B: webbrowser.open(url), link also printed to stderr
    CLI->>L: wait_for_callback(redirect, state, timeout 300 s)
    Note over L: listens on loopback (127.0.0.1, and ::1 for localhost) at the redirect port
    B->>WO: consent page, user approves
    WO-->>B: redirect to the localhost callback with code and state
    B->>L: GET /callback with code and state
    L->>L: check path and state
    L-->>B: Connected page
    L-->>CLI: code, then the listener shuts down
    CLI->>W: exchange_code(code, redirect)
    W->>WO: POST /oauth/oauth2/token (grant_type authorization_code)
    WO-->>W: access_token, refresh_token, expires_in
    W->>CFG: TokenStore.update() writes tokens.json via write_private_json
    CLI->>U: Connected, tokens saved
```

- **Credentials.** `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET`, when set, skip the prompts. `--reset` asks again even if a file is saved.
- **Redirect URL.** `--redirect-uri`, else `WHOOP_REDIRECT_URI`, else `http://localhost:8765/callback` (`DEFAULT_REDIRECT_URI`). It must match the WHOOP app exactly. `_listen_address` refuses anything that is not `http` on `localhost` or `127.0.0.1`. It binds `127.0.0.1`, and for `localhost` also `::1` where the machine has IPv6 loopback, so no other program can catch a browser that tries `::1` first.
- **Listener.** `wait_for_callback` runs a `ThreadingHTTPServer` per address on daemon threads, so a connection that sends nothing can't hold up the redirect. Other paths get a 404, and requests without this sign-in's `state` get an error page and are ignored. The first request with the right `state` ends the wait: an `error` or a missing `code` becomes a `CallbackError`. The handler logs nothing (`log_message`), and the servers shut down after that request or after the timeout.
- **Scopes.** `authorize_url` asks for `DEFAULT_SCOPES`: the six `read:` scopes plus `offline`, which WHOOP requires before it issues a refresh token.
- **Output.** Status messages go to stderr through `_say`. Only `cmd_config` (its snippets), `doctor --json` (its result), `--help` and `--version` print to stdout, and `cmd_serve` and `cmd_demo` write nothing to stdout but MCP messages.

## Sign-in, hosted mode

One deployment serves one WHOOP account. `build_app` in [`hosted.py`](../whoop_mcp/hosted.py) wires these routes:

| Route | Handler | Does |
|---|---|---|
| `GET /`, `GET /auth` | `setup` | Form asking for the connector secret |
| `POST /auth` | `auth_start` | Checks the secret, starts WHOOP OAuth |
| `GET /auth/callback` | `auth_callback` | Checks `state`, exchanges the code |
| `GET /health` | `health` | `{"ok": true}` |
| `/<MCP_SECRET>/mcp` | `Mount` | Default path mode only |
| `/mcp` | `_BearerMCP` | Bearer mode only. Requires an API key on every request |

```mermaid
sequenceDiagram
    actor O as Owner in a browser
    participant H as hosted.py app
    participant WO as WHOOP OAuth
    participant W as WhoopClient and TokenStore
    participant C as MCP client (claude.ai)
    O->>H: GET /auth
    H-->>O: setup form
    O->>H: POST /auth with the connector secret
    alt secret does not match MCP_SECRET
        H-->>O: 403
    else match (secrets.compare_digest)
        H->>H: new state, kept in memory for 10 minutes
        H-->>O: 303 to the WHOOP authorize URL, state also set in a cookie
    end
    O->>WO: consent page, owner approves
    WO-->>O: redirect to PUBLIC_URL/auth/callback with code and state
    O->>H: GET /auth/callback
    H->>H: pop state, 400 if unknown, expired or not the cookie's
    H->>W: exchange_code(code, redirect_uri)
    W->>WO: POST /oauth/oauth2/token
    WO-->>W: tokens
    W->>W: write TOKEN_STORE_PATH with owner-only permissions
    H-->>O: Connected page
    C->>H: POST with connector key, MCP over Streamable HTTP
    H->>W: tool calls, as in the request path
```

- **Settings.** `app_from_env` reads the environment (and a `.env` file through `load_dotenv`). It exits unless `WHOOP_CLIENT_ID`, `WHOOP_CLIENT_SECRET` and `PUBLIC_URL` (an `https://` address, or `http://` only for `localhost`, `127.0.0.1` or `[::1]`) are set and `MCP_SECRET` is at least 24 characters, with no `{` or `}` and at least 8 different characters (`MIN_SECRET_CHARACTERS`). `TOKEN_STORE_PATH` defaults to `./tokens.json`; the Dockerfile and `fly.toml` set `/data/tokens.json` on a volume (the image runs as the user `whoop`, and `docker-entrypoint.sh` gives it `/data` before dropping root), and `_check_token_store` exits at start if a token file can't be written there. `WHOOP_REFRESH_TOKEN` is optional and only used while the token file has no refresh token. `EXTRA_ALLOWED_HOSTS` is optional: host names, separated by commas, that the MCP endpoint accepts besides `PUBLIC_URL`'s. `EXTRA_ALLOWED_ORIGINS` is optional too: origins, separated by commas, accepted in an `Origin` header besides `PUBLIC_URL`'s and `https://claude.ai`. `WHOOP_MCP_LOG` turns on the diagnostic logs (`log.py`). `CLIENT_IP_HEADER` names the header a proxy puts the client's address in (`Fly-Client-IP` by default on Fly.io); the guess limiter counts `POST /auth` submissions and incorrect connector keys per address and answers 429 after too many. `run_hosted` reads `HOST` (default `0.0.0.0`) and `PORT` (default `8080`).
- **Access control.** `MCP_AUTH_MODE` selects either the original secret path (`path`) or `/mcp` with a single `Authorization: Bearer` header (`bearer`). The latter checks the key with `secrets.compare_digest` before each request and strips the header before dispatch to the SDK. Starting OAuth needs the same secret in the form. Both modes share the host and origin checks.
- **OAuth state.** `oauth_states` is a dict inside `build_app`: single use, 10 minutes (`OAUTH_STATE_TTL = 600`), in memory. `auth_start` also sets the state in an HttpOnly cookie (`__Host-whoop_mcp_oauth_state` when `PUBLIC_URL` is https), and the callback needs the same state in that cookie, so the sign-in finishes only in the browser that entered the secret. A restart between `/auth` and the callback, or a second instance, makes the callback fail with 400.
- **Hardening.** Every setup response sends the `SETUP_HEADERS`: `Cache-Control: no-store`, `Referrer-Policy: no-referrer`, `X-Content-Type-Options: nosniff` and `X-Frame-Options: DENY`; the page with the form sends `Referrer-Policy: same-origin` instead, since under `no-referrer` browsers post the form with `Origin: null`. uvicorn runs with `access_log=False` to avoid logging secret paths and OAuth callbacks. `TransportSecuritySettings` turns on the SDK's DNS-rebinding check on the MCP endpoint, allowing only `PUBLIC_URL`'s host and `EXTRA_ALLOWED_HOSTS` (`host_patterns`), so a request for another host gets 421. `_CheckOrigin` answers 403 to a request on any path but `/health` and `/auth/callback` whose `Origin` header isn't `PUBLIC_URL`'s origin, `https://claude.ai` (`CLAUDE_ORIGINS`) or an `EXTRA_ALLOWED_ORIGINS` entry, as the MCP spec's Streamable HTTP transport requires; a request without one passes. `_without_origin` then hides `Origin` from the SDK's own check, so it is checked in one place. The lifespan closes the `WhoopClient` on shutdown.

## Where secrets live

| What | Local mode | Hosted mode |
|---|---|---|
| WHOOP app Client ID and Secret | `WHOOP_CLIENT_ID` and `WHOOP_CLIENT_SECRET` if both are set (blank or an unfilled `${...}` counts as unset, see `_env_setting`), else `credentials.json` in `config_dir()` | Environment only. Never written to disk. |
| Access and refresh tokens | `token_path()`: `TOKEN_STORE_PATH`, else `tokens.json` in `config_dir()` | `TOKEN_STORE_PATH`, default `./tokens.json` |
| Connector secret | none | `MCP_SECRET` in the environment and either the Authorization header or the path |
| Bootstrap refresh token | none | `WHOOP_REFRESH_TOKEN`, optional |
| OAuth `state` | a local variable in `cmd_auth` | `oauth_states` in memory, and a cookie in the owner's browser, 10 minutes |

- **`config_dir()`**: `$WHOOP_MCP_HOME`, else `%APPDATA%\whoop-mcp` on Windows, else `$XDG_CONFIG_HOME/whoop-mcp` or `~/.config/whoop-mcp`.
- **Token file.** `TokenStore` holds `access_token`, `refresh_token`, `expires_at` and `scope` in memory behind an `asyncio.Lock`, re-reads the file when its mtime, size or inode has changed, and rewrites the whole file on each `update`. A file that is not valid JSON is treated as empty, so the next call asks the user to sign in again.
- **Permissions.** Both files go through `write_private_json`: on POSIX it sets a folder it creates, and whoop-mcp's own config folder, to `0700` (another existing folder is left alone), writes a `tempfile` in the same folder (created `0600`, flushed and fsynced) and renames it over the target, so a reader never sees half a file. `tests/test_config_and_cli.py` and `tests/test_server.py` check for `0600`. On Windows, `_create_private_file` creates the temporary file with `CreateFileW`, an access list that lets only the current account and SYSTEM open it and inherits nothing from the folder, and no sharing, so no other handle on it can exist when the secrets go in.
- **Removal.** `whoop-mcp logout` deletes the token file and its lock file; `--all` also deletes `credentials.json`. Neither revokes access at WHOOP.

## What is deliberately not stored

- **No WHOOP records, anywhere.** Tools return WHOOP's JSON or a summary dict straight to the client. There is no cache, and `TokenStore` writes token fields only.
- **No logs of data.** Local mode prints status to stderr and keeps stdout for MCP messages. The diagnostic logs are off unless `WHOOP_MCP_LOG` is `info` or `debug`; then `log.py` writes tool names and arguments, API paths, status codes, record counts and timings to stderr, never WHOOP's records, and `RedactSecrets` blanks out secrets. The local listener's `log_message` is silenced. Hosted mode turns off uvicorn's access log.
- **No server telemetry.** The server's own code has no telemetry. A configured proxy may receive requests, and the MCP client may send results on to a model provider; see [Privacy](privacy.md).
- **No secrets in hosted pages or the repo.** The setup page never contains `MCP_SECRET` (`test_public_pages`), and the hosted Client Secret stays in the environment. `.gitignore` lists `tokens.json`, `credentials.json` and `.env`. `.mcpbignore` packs an allowlist of files, so a local `tokens.json` or `credentials.json` never ends up in a `.mcpb`, and `.github/scripts/check_mcpb.py` checks the packed file list.

## Tests

All tests use synthetic data. None calls the real WHOOP API.

| File | Covers |
|---|---|
| [`tests/test_summary.py`](../tests/test_summary.py) | The `summary.py` functions, called directly with synthetic records |
| [`tests/test_tools_and_stdio.py`](../tests/test_tools_and_stdio.py) | Tools through FastMCP against `FakeWhoop` (an `httpx.MockTransport`) built by `make_server`; the read-only check on every tool; paging and `limit` capping; a real stdio launch of `python -m whoop_mcp` |
| [`tests/test_server.py`](../tests/test_server.py) | The hosted app through Starlette's `TestClient`: public pages, the `/auth` flow, the `0600` token file, MCP over the secret path |
| [`tests/test_local_auth.py`](../tests/test_local_auth.py) | The localhost listener: code, wrong state, denial, non-local redirect, timeout |
| [`tests/test_config_and_cli.py`](../tests/test_config_and_cli.py) | Paths, credential precedence, `logout`, `doctor`, `config`, `--version` |
| [`tests/test_install_bundle.py`](../tests/test_install_bundle.py) | `manifest.json` against the package and the registered tools, `.mcpbignore`, the Cursor and VS Code install links, and a launch of `mcpb/server.py` |

## CI and releases

Four workflows in `.github/workflows/` test, bundle and publish the package:

| Workflow | Runs on | Jobs |
|---|---|---|
| [`tests.yml`](../.github/workflows/tests.yml) | Pull requests, pushes to `main`, and weekly (Monday 06:17 UTC) to catch new dependency releases | `tests`: the unittest suite on Python 3.11 to 3.15, under coverage.py on 3.12. `typecheck`: mypy. `package`: build, `twine check --strict`, `check_readme_links.py`, `check_release_metadata.py`, `smoke_installed_package.py` (installs the wheel and the sdist into new virtual environments and runs the demo server from each), then install the wheel and run `whoop-mcp --version`, `whoop-mcp config` and `mcp-whoop --help`. `server-json`: `mcp-publisher validate`. `docker`: `docker build`. `audit`: `pip-audit -r requirements.txt` |
| [`mcpb.yml`](../.github/workflows/mcpb.yml) | Pull requests, pushes to `main`, and `v*` tags | `bundle`: validate `manifest.json` and pack the `.mcpb` with the pinned MCPB CLI, then `check_mcpb.py` checks the packed files, starts the bundle with the manifest's own `uv` command and compares its tools with the manifest. On a tag it first checks the tag equals the manifest version. `release` (tags only): attaches the `.mcpb` to the tag's GitHub Release |
| [`release.yml`](../.github/workflows/release.yml) | `v*` tags only | `build`: tests, build, `twine check`, `check_readme_links.py`, `check_release_metadata.py --tag`, `smoke_installed_package.py`, `mcp-publisher validate`, and a CycloneDX SBOM of the wheel. `attest`: a signed build provenance attestation for the wheel, the sdist and the SBOM. `pypi` (after `attest`): publishes `mcp-whoop` with Trusted Publishing (no stored token). `mcp-registry`: logs in with GitHub OIDC and publishes `server.json`, retrying up to 5 times while PyPI catches up. `github-release`: attaches the SBOM to the tag's GitHub Release |
| [`docker-publish.yml`](../.github/workflows/docker-publish.yml) | Pull requests and `v*` tags | `build` (pull requests): builds the hosted-mode image for linux/amd64 and linux/arm64 without pushing it. `publish` (tags only): checks the tag with `check_release_metadata.py`, pushes the image to `ghcr.io/workblock100/whoop-mcp` with the version tag (and `latest`, except for a pre-release) and attests it |

The others run further checks and build the documentation site: `lint.yml`, `os-matrix.yml`, `property-tests.yml`, `docs.yml`, `examples.yml`, `measure-context.yml`, `sample-session.yml`, `directory-files.yml`, `codeql.yml` and `scorecard.yml`.

How they fit together:

- A pull request runs every workflow except `release.yml` and `scorecard.yml`. Nothing is published: the `.mcpb` is kept as a workflow artifact, and `docker-publish.yml` only builds the image.
- Pushing a tag such as `v0.2.0` starts `release.yml` (build and checks, then the attestation, then PyPI and the MCP Registry, and the SBOM on the GitHub Release), `mcpb.yml` (bundle, then the GitHub Release) and `docker-publish.yml` (the image on GHCR) side by side. None waits for the others.
- One version number lives in several places, and the checks hold them together. `check_release_metadata.py` compares `pyproject.toml`, `whoop_mcp/__init__.py`, both versions in `server.json` and (in `release.yml` and `docker-publish.yml`) the tag, and checks the README's `mcp-name:` line. `test_install_bundle.py` compares `manifest.json` with `pyproject.toml` and `__version__`, and `mcpb.yml` compares it with the tag.
- `requirements.txt` pins exact versions for CI, Docker and hosted deploys; `pyproject.toml` keeps the looser ranges for installs. Dependabot bumps the pins (never to a new major `mcp`). `tests.yml` and `release.yml` get `mcp-publisher` from the same `setup-mcp-publisher` action, pinned and signature-checked.

## How to add a tool

Work through this list in order. Each item matches what the existing tools do.

- [ ] **Pick the shape.** A single record (`whoop.request`), one page (`window` plus `whoop.page`, with `days`, `limit` and `next_token` arguments) or a summary (`whoop.collect`, or `whoop.collect_all` for several collections at once, plus a pure function in `summary.py`). If the answer spans weeks, make it a summary.
- [ ] **Register it inside `register_tools`** in `whoop_mcp/tools.py` as an `async def`, decorated with `@mcp.tool(annotations=READ_ONLY)`. `test_all_tools_are_read_only` fails without it. A tool that passes WHOOP's JSON through returns `dict[str, Any]`; a summary returns a model from `schemas.py` that matches its `build_*` dict key for key, as `get_trends` returns `TrendsOutput`. Read only through `request`, `page` and `collect`, which send GET requests: the server has no write path and must not gain one.
- [ ] **Reuse a path constant** (`RECOVERY`, `SLEEP`, `WORKOUT`, `CYCLE`) where one fits, or add one next to them for a new collection. If WHOOP needs a scope that is not in `DEFAULT_SCOPES`, adding it means every existing user must tick it in their WHOOP app and run `whoop-mcp auth` again, so raise it in the pull request first.
- [ ] **Write the docstring for the model.** FastMCP sends it as the tool description. Make the first line a complete one-line summary (`manifest.json` repeats it), say what the result contains and that times are UTC, and give each argument's range and default under `Args:`, for example "How many days back, 1 to 90. Default 30."
- [ ] **Check every range argument** at the top of the tool, before any API call, with `_check_range`, which returns the value or raises an error that names the tool, the argument and the range: `days = _check_range("get_trends", "days", days, 1, 90)`, `weeks = _check_range("get_weekly_summary", "weeks", weeks, 1, 26)`. Don't clamp: a value outside the range is an error, so the model can correct the call. Keep the range the same as the docstring's `Args:` line. Size the `collect` cap from the window (`days * 3 + 10`) and return the value used (`window_days`, `weeks`). Page tools check `days` with no upper limit (`_check_range(..., days, 1)`), and `page` clamps `limit` to 1..25.
- [ ] **Keep the computation pure, in `summary.py`.** A function that takes lists of raw record dicts (and any dates it needs, as `week_starts(weeks, today)` does) and returns a dict. No I/O, no httpx, no clock: `tools.py` reads the time and passes it in. Reuse `_scored` (scored records only, oldest first), `_parse_time`, `_number`, `_avg`, `_round`, `_hours_asleep` and `stats`, and expect missing fields and unscored records. Add a `how_to_read` string. When there is too little data, return a `message` instead of numbers, as `build_strain_vs_next_night` does. Describe a relationship as a correlation in the user's own data, never as a cause or medical advice.
- [ ] **Test both halves.** The pure function in `tests/test_summary.py` with synthetic records. The tool in `tests/test_tools_and_stdio.py` with `make_server(tmp, data)`, checking the WHOOP paths it calls (`fake.calls`), its query parameters, its output, both ends of its range, and the error just outside each end. Add its range to `RANGES` in that file and in `tests_property/test_demo_properties.py`.
- [ ] **List it in [`manifest.json`](../manifest.json)** under `tools`, with `description` equal to the docstring's first line. `test_manifest_lists_every_tool` compares names and descriptions, and `check_mcpb.py` compares the names the packed bundle serves.
- [ ] **Add a question to [`example-questions.md`](example-questions.md)** under the right theme, naming the tool.
- [ ] **Update the rest of the surface:** the Tools table in the README, `INSTRUCTIONS` in `tools.py` if clients should know when to pick the tool, and `CHANGELOG.md` under "Unreleased".
- [ ] **Run `python -m unittest discover -s tests -v`.** Never print to stdout from tool or client code, since in stdio mode stdout carries MCP messages only, and never commit tokens, secrets or real health data ([`AGENTS.md`](../AGENTS.md)).
